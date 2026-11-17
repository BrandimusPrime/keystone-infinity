"""Read-only account sync. Never places, cancels, or moves funds."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from .db import utcnow
from .importers import ParseError, _action, classify_market, parse_ts


def to_plain(obj: Any) -> Any:
    if obj is None or isinstance(obj, (str, int, float, bool)):
        return obj
    if isinstance(obj, dict):
        return {str(key): to_plain(value) for key, value in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [to_plain(value) for value in obj]
    if hasattr(obj, "to_dict"):
        return to_plain(obj.to_dict())
    if hasattr(obj, "__dict__"):
        return to_plain(vars(obj))
    return str(obj)


def _items(payload: Any, *names: str) -> list[dict[str, Any]]:
    plain = to_plain(payload)
    if isinstance(plain, list):
        return [item for item in plain if isinstance(item, dict)]
    if isinstance(plain, dict):
        for name in names:
            value = plain.get(name)
            if isinstance(value, list):
                return [item for item in value if isinstance(item, dict)]
        for value in plain.values():
            if isinstance(value, list) and value and isinstance(value[0], dict):
                return value
    return []


def _num(value: Any) -> float | None:
    if value is None or value == "":
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def sync_coinbase(cfg, db) -> dict[str, Any]:
    key_file = Path(cfg.coinbase_key_file).expanduser() if cfg.coinbase_key_file else None
    if not key_file or not key_file.is_file():
        return {"ok": False, "detail": "no Coinbase CDP key file yet"}
    try:
        from coinbase.rest import RESTClient
    except ImportError:
        return {
            "ok": False,
            "detail": "coinbase-advanced-py is not installed. CSV import still works. pip install -r requirements.txt",
        }
    try:
        client = RESTClient(key_file=str(key_file), timeout=20)
        fills = _items(client.get_fills(limit=100), "fills")
    except Exception as exc:  # noqa: BLE001 — do not leak key material from the SDK
        detail = f"coinbase read failed ({type(exc).__name__})"
        db.log_sync("coinbase", False, detail)
        return {"ok": False, "detail": detail}
    actions = []
    for fill in fills:
        symbol = str(fill.get("product_id") or "")
        side = str(fill.get("side") or "").lower()
        if side not in {"buy", "sell"}:
            side = "buy"
        actions.append(
            _action(
                ts=parse_ts(fill.get("trade_time") or fill.get("sequence_timestamp") or utcnow()),
                venue="coinbase",
                market=classify_market(symbol),
                symbol=symbol,
                side=side,
                qty=_num(fill.get("size")),
                price=_num(fill.get("price")),
                fee=_num(fill.get("commission")),
                source="coinbase_api",
                note="fill",
                external_id=str(fill.get("trade_id") or fill.get("entry_id") or ""),
                status="filled",
                raw=fill,
            )
        )
    inserted, skipped = db.insert_actions(actions)
    positions = 0
    try:
        for row in _items(client.list_futures_positions(), "positions"):
            symbol = str(row.get("product_id") or row.get("symbol") or "")
            if not symbol:
                continue
            db.upsert_position(
                {
                    "venue": "coinbase",
                    "market": classify_market(symbol),
                    "symbol": symbol,
                    "qty": _num(row.get("number_of_contracts") or row.get("size") or row.get("current_position")),
                    "entry": _num(row.get("avg_entry_price") or row.get("entry_price")),
                    "raw": row,
                }
            )
            positions += 1
    except Exception as exc:  # noqa: BLE001 — read call can fail independently of fills
        db.log_sync("coinbase_futures", False, type(exc).__name__)
    detail = f"{inserted} new fills, {skipped} already recorded, {positions} futures positions"
    db.log_sync("coinbase", True, detail)
    return {"ok": True, "detail": detail}


def _rh_symbol(order: dict[str, Any]) -> str:
    currency = order.get("currency_code") or order.get("symbol")
    if currency:
        return str(currency)
    pair = order.get("currency_pair_id") or ""
    return str(pair).split("-")[0] if pair else "CRYPTO"


def sync_robinhood(cfg, db) -> dict[str, Any]:
    """Read an existing local session. Does not prompt, and does not send orders."""
    session = cfg.robinhood_dir / "robinhood.pickle"
    if not session.is_file():
        return {
            "ok": False,
            "detail": "no Robinhood session. Run keystone-infinity robinhood-login, or drop an activity CSV in the inbox.",
        }
    try:
        import robin_stocks.robinhood as rh
    except ImportError:
        return {
            "ok": False,
            "detail": "robin_stocks is not installed. Drop the Robinhood activity CSV in the inbox instead.",
        }
    try:
        rh.login(
            store_session=True,
            pickle_path=str(cfg.robinhood_dir),
            pickle_name="",
        )
        orders = rh.get_all_crypto_orders() or []
    except Exception as exc:  # noqa: BLE001
        detail = f"robinhood read failed ({type(exc).__name__}). CSV inbox still works."
        db.log_sync("robinhood", False, detail)
        return {"ok": False, "detail": detail}
    actions = []
    if isinstance(orders, dict):
        orders = [orders]
    for order in orders:
        if not isinstance(order, dict):
            continue
        state = str(order.get("state") or "").lower()
        if state in {"canceled", "cancelled", "rejected", "failed", "voided"}:
            continue
        qty = _num(order.get("cumulative_quantity") or order.get("quantity"))
        if not qty:
            continue
        actions.append(
            _action(
                ts=parse_ts(order.get("last_transaction_at") or order.get("created_at") or utcnow()),
                venue="robinhood",
                market="crypto",
                symbol=_rh_symbol(order),
                side=str(order.get("side") or "buy").lower(),
                qty=qty,
                price=_num(order.get("average_price") or order.get("price")),
                source="robinhood_api",
                note=str(order.get("type") or "crypto"),
                external_id=str(order.get("id") or ""),
                status=state or "filled",
                raw=order,
            )
        )
    inserted, skipped = db.insert_actions(actions)
    positions = 0
    for row in rh.get_crypto_positions() or []:
        if not isinstance(row, dict):
            continue
        currency = row.get("currency") if isinstance(row.get("currency"), dict) else {}
        symbol = str(currency.get("code") or row.get("currency_code") or row.get("symbol") or "")
        qty = _num(row.get("quantity") or row.get("quantity_available"))
        if not symbol or not qty:
            continue
        db.upsert_position(
            {"venue": "robinhood", "market": "crypto", "symbol": symbol, "qty": qty, "raw": row}
        )
        positions += 1
    interest_rows = 0
    try:
        for row in rh.get_margin_interest() or []:
            if not isinstance(row, dict):
                continue
            amount = None
            for key, value in row.items():
                if "amount" in key.lower() or key.lower() in {"interest", "charged_amount"}:
                    amount = _num(value)
                    if amount is not None:
                        break
            stamp = ""
            for key, value in row.items():
                if "date" in key.lower() or key.endswith("_at"):
                    try:
                        stamp = parse_ts(value)
                        break
                    except ParseError:
                        continue
            if amount is None or not stamp:
                continue
            db.insert_actions(
                [
                    _action(
                        ts=stamp,
                        venue="robinhood",
                        market="margin",
                        symbol="MARGIN",
                        side="interest",
                        qty=abs(amount),
                        price=None,
                        notional=abs(amount),
                        source="robinhood_api",
                        note="margin interest",
                        external_id=str(row.get("id") or ""),
                        raw=row,
                    )
                ]
            )
            interest_rows += 1
    except Exception as exc:  # noqa: BLE001
        db.log_sync("robinhood_margin", False, type(exc).__name__)
    try:
        phoenix = rh.load_phoenix_account()
        _store_margin_numbers(db, phoenix)
    except Exception as exc:  # noqa: BLE001
        db.log_sync("robinhood_account", False, type(exc).__name__)
    detail = (
        f"{inserted} new crypto fills, {skipped} already recorded, "
        f"{positions} crypto positions, {interest_rows} margin charges. "
        "Robinhood futures have no read API here — drop the activity CSV for those."
    )
    db.log_sync("robinhood", True, detail)
    return {"ok": True, "detail": detail}


def _store_margin_numbers(db, payload: Any) -> None:
    plain = to_plain(payload)

    def walk(node: Any, prefix: str = "") -> None:
        if isinstance(node, dict):
            for key, value in node.items():
                path = f"{prefix}.{key}" if prefix else str(key)
                if isinstance(value, (int, float)) or (isinstance(value, str) and _num(value) is not None and any(c.isdigit() for c in value)):
                    lowered = path.lower()
                    if any(word in lowered for word in ("margin", "buying_power", "cash", "equity")):
                        amount = _num(value)
                        if amount is not None:
                            db.upsert_balance("robinhood", path[-80:], amount)
                elif isinstance(value, (dict, list)):
                    walk(value, path)
        elif isinstance(node, list):
            for index, value in enumerate(node[:30]):
                walk(value, f"{prefix}[{index}]")

    walk(plain)


def sync_all(cfg, db) -> dict[str, Any]:
    coinbase = sync_coinbase(cfg, db)
    robinhood = sync_robinhood(cfg, db)
    db.log_sync("coinbase", coinbase["ok"], coinbase["detail"]) if not coinbase["ok"] else None
    if not robinhood["ok"]:
        db.log_sync("robinhood", False, robinhood["detail"])
    return {"coinbase": coinbase, "robinhood": robinhood}
