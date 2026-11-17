"""CSV and manual action parsers. No network. No order placement."""

from __future__ import annotations

import csv
import hashlib
import io
import re
from datetime import datetime, timezone
from typing import Any


class ParseError(ValueError):
    pass


_NUM = re.compile(r"[-+]?\d[\d,]*\.?\d*")


def parse_number(value: Any) -> float | None:
    if value is None:
        return None
    if isinstance(value, (int, float)):
        return float(value)
    text = str(value).strip()
    if not text or text in {"-", "—", "n/a", "N/A"}:
        return None
    negative = text.startswith("(") and text.endswith(")")
    match = _NUM.search(text.replace(" ", ""))
    if not match:
        return None
    number = float(match.group(0).replace(",", ""))
    if negative or text.startswith("-"):
        number = -abs(number)
    return number


def parse_ts(value: Any) -> str:
    text = str(value or "").strip()
    if not text:
        raise ParseError("missing timestamp")
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(text)
    except ValueError:
        dt = None
        for fmt in ("%m/%d/%Y", "%m/%d/%Y %H:%M:%S", "%Y-%m-%d", "%Y-%m-%d %H:%M:%S"):
            try:
                dt = datetime.strptime(str(value).strip(), fmt)
                break
            except ValueError:
                continue
        if dt is None:
            raise ParseError(f"unrecognized time: {value}")
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def classify_market(symbol: str, description: str = "", trans_code: str = "") -> str:
    blob = f"{symbol} {description} {trans_code}".upper()
    if any(word in blob for word in ("MARGIN INTEREST", "MINT", "MARGIN CALL", "MARGIN BALANCE")):
        return "margin"
    if "PERP" in blob or "PERPETUAL" in blob:
        return "perp"
    if any(word in blob for word in ("FUTURE", "FUT ", "/MES", "/MNQ", "MICRO BITCOIN", "NANO BITCOIN", "-CDE")):
        if blob.startswith("BIP-") or blob.startswith("ETP-") or " PERP" in blob:
            return "perp"
        return "futures"
    upper_symbol = (symbol or "").upper()
    if upper_symbol.startswith(("BIP-", "ETP-")):
        return "perp"
    if upper_symbol.endswith("-CDE") or upper_symbol.startswith("/"):
        return "futures"
    return "crypto"


def classify_side(trans_code: str, description: str, amount: float | None) -> str:
    blob = f"{trans_code} {description}".upper()
    if "MARGIN INTEREST" in blob or trans_code.upper() in {"MINT", "INT"}:
        return "interest"
    if "FUNDING" in blob:
        return "funding"
    if any(word in blob for word in ("SELL", "STC", "SOLD")):
        return "sell"
    if any(word in blob for word in ("BUY", "BTO", "BOUGHT")):
        return "buy"
    if amount is not None and amount < 0 and "INTEREST" in blob:
        return "interest"
    return "buy" if (amount or 0) <= 0 else "sell"


def _headers(fieldnames: list[str] | None) -> dict[str, str]:
    out = {}
    for name in fieldnames or []:
        key = re.sub(r"\s+", " ", name.strip().lower())
        out[key] = name
    return out


def _get(row: dict[str, str], headers: dict[str, str], *names: str) -> str:
    for name in names:
        original = headers.get(name)
        if original and row.get(original) not in (None, ""):
            return row[original].strip()
    return ""


def dedupe_key(venue: str, source: str, external_id: str, parts: list[Any]) -> str:
    if external_id:
        return f"{venue}:{source}:{external_id}"
    blob = "|".join("" if part is None else str(part) for part in parts)
    digest = hashlib.sha256(blob.encode("utf-8")).hexdigest()
    return f"{venue}:{source}:{digest}"


def _action(**kwargs: Any) -> dict[str, Any]:
    qty = kwargs.get("qty")
    price = kwargs.get("price")
    notional = kwargs.get("notional")
    if notional is None and qty is not None and price is not None:
        notional = abs(qty * price)
    external_id = kwargs.get("external_id") or ""
    row = {
        "ts": kwargs["ts"],
        "venue": kwargs["venue"],
        "market": kwargs["market"],
        "symbol": kwargs["symbol"] or kwargs["market"].upper(),
        "side": kwargs["side"],
        "qty": qty,
        "price": price,
        "notional": notional,
        "fee": kwargs.get("fee"),
        "status": kwargs.get("status") or "filled",
        "source": kwargs["source"],
        "note": kwargs.get("note") or "",
        "external_id": external_id,
        "raw": kwargs.get("raw") or {},
    }
    row["dedupe_key"] = dedupe_key(
        row["venue"],
        row["source"],
        external_id,
        [row["ts"], row["market"], row["symbol"], row["side"], row["qty"], row["price"], row["note"]],
    )
    return row


def parse_robinhood(text: str) -> list[dict[str, Any]]:
    reader = csv.DictReader(io.StringIO(text))
    headers = _headers(reader.fieldnames)
    if "activity date" not in headers or "trans code" not in headers:
        raise ParseError("not a Robinhood activity CSV")
    actions = []
    for raw in reader:
        if not any((value or "").strip() for value in raw.values()):
            continue
        trans = _get(raw, headers, "trans code")
        instrument = _get(raw, headers, "instrument")
        description = _get(raw, headers, "description")
        market = classify_market(instrument, description, trans)
        if market == "crypto" and not instrument and "MARGIN" not in description.upper():
            # ACH, GOLD, dividends, and other non-market rows stay out of the ledger.
            if trans.upper() not in {"BUY", "SELL"}:
                continue
        if trans.upper() in {"ACH", "GOLD", "CDIV", "MDIV", "SPLIT"} and market == "crypto":
            continue
        amount = parse_number(_get(raw, headers, "amount"))
        qty = parse_number(_get(raw, headers, "quantity"))
        price = parse_number(_get(raw, headers, "price"))
        symbol = instrument or _symbol_from_text(description) or market.upper()
        actions.append(
            _action(
                ts=parse_ts(_get(raw, headers, "activity date")),
                venue="robinhood",
                market=market,
                symbol=symbol,
                side=classify_side(trans, description, amount),
                qty=abs(qty) if qty is not None else (abs(amount) if market == "margin" and amount is not None else None),
                price=abs(price) if price is not None else None,
                notional=abs(amount) if amount is not None else None,
                source="csv",
                note=description,
                external_id="",
                raw=raw,
            )
        )
    return actions


def parse_coinbase(text: str) -> list[dict[str, Any]]:
    reader = csv.DictReader(io.StringIO(text))
    headers = _headers(reader.fieldnames)
    if "transaction type" not in headers or "asset" not in headers:
        raise ParseError("not a Coinbase history CSV")
    actions = []
    for raw in reader:
        if not any((value or "").strip() for value in raw.values()):
            continue
        kind = _get(raw, headers, "transaction type")
        upper = kind.upper()
        if not any(word in upper for word in ("BUY", "SELL", "ADVANCED TRADE", "FUTURE", "PERP")):
            continue
        asset = _get(raw, headers, "asset")
        notes = _get(raw, headers, "notes")
        symbol = notes if _looks_like_product(notes) else asset
        market = classify_market(symbol, notes, kind)
        qty = parse_number(_get(raw, headers, "quantity transacted"))
        price = parse_number(_get(raw, headers, "price at transaction"))
        fee = parse_number(_get(raw, headers, "fees and/or spread", "fees"))
        total = parse_number(_get(raw, headers, "subtotal", "total (inclusive of fees and/or spread)"))
        actions.append(
            _action(
                ts=parse_ts(_get(raw, headers, "timestamp")),
                venue="coinbase",
                market=market,
                symbol=symbol or asset,
                side="sell" if "SELL" in upper else "buy",
                qty=qty,
                price=price,
                notional=abs(total) if total is not None else None,
                fee=abs(fee) if fee is not None else None,
                source="csv",
                note=kind,
                external_id=_get(raw, headers, "id"),
                raw=raw,
            )
        )
    return actions


def parse_generic(text: str) -> list[dict[str, Any]]:
    reader = csv.DictReader(io.StringIO(text))
    headers = _headers(reader.fieldnames)
    needed = {"ts", "venue", "market", "symbol", "side"}
    if not needed.issubset(headers):
        raise ParseError("not a Keystone CSV (need ts,venue,market,symbol,side)")
    actions = []
    for raw in reader:
        venue = _get(raw, headers, "venue").lower()
        market = _get(raw, headers, "market").lower()
        if venue not in {"coinbase", "robinhood"}:
            raise ParseError(f"venue must be coinbase or robinhood, got {venue}")
        if market not in {"crypto", "perp", "futures", "margin"}:
            raise ParseError(f"market must be crypto, perp, futures, or margin, got {market}")
        actions.append(
            _action(
                ts=parse_ts(_get(raw, headers, "ts")),
                venue=venue,
                market=market,
                symbol=_get(raw, headers, "symbol"),
                side=_get(raw, headers, "side").lower(),
                qty=parse_number(_get(raw, headers, "qty")),
                price=parse_number(_get(raw, headers, "price")),
                fee=parse_number(_get(raw, headers, "fee")),
                source="csv",
                note=_get(raw, headers, "note"),
                external_id=_get(raw, headers, "id"),
                raw=raw,
            )
        )
    return actions


def parse_csv(text: str) -> tuple[str, list[dict[str, Any]]]:
    text = text.lstrip("\ufeff")
    errors = []
    for name, parser in (
        ("robinhood", parse_robinhood),
        ("coinbase", parse_coinbase),
        ("keystone", parse_generic),
    ):
        try:
            return name, parser(text)
        except ParseError as exc:
            errors.append(f"{name}: {exc}")
    raise ParseError("; ".join(errors))


def manual_action(payload: dict[str, Any]) -> dict[str, Any]:
    venue = str(payload.get("venue", "")).lower()
    market = str(payload.get("market", "")).lower()
    side = str(payload.get("side", "")).lower()
    symbol = str(payload.get("symbol", "")).strip()
    if venue not in {"coinbase", "robinhood"}:
        raise ParseError("venue must be coinbase or robinhood")
    if market not in {"crypto", "perp", "futures", "margin"}:
        raise ParseError("market must be crypto, perp, futures, or margin")
    if side not in {"buy", "sell", "long", "short", "interest", "funding"}:
        raise ParseError("side must be buy, sell, long, short, interest, or funding")
    if not symbol:
        raise ParseError("symbol is required")
    return _action(
        ts=parse_ts(payload.get("ts") or datetime.now(timezone.utc).isoformat()),
        venue=venue,
        market=market,
        symbol=symbol,
        side=side,
        qty=parse_number(payload.get("qty")),
        price=parse_number(payload.get("price")),
        fee=parse_number(payload.get("fee")),
        source="manual",
        note=str(payload.get("note") or ""),
        external_id=str(payload.get("id") or ""),
        status=str(payload.get("status") or "filled"),
        raw=payload,
    )


def _looks_like_product(text: str) -> bool:
    upper = text.upper()
    return bool(re.search(r"^[A-Z0-9]+-[A-Z0-9-]+$", upper)) and any(
        token in upper for token in ("-USD", "-USDC", "-PERP", "-CDE", "-INTX")
    )


def _symbol_from_text(text: str) -> str:
    match = re.search(r"\b([A-Z]{2,6}(?:-USD)?)\b", text.upper())
    return match.group(1) if match else ""
