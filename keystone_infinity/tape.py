"""Public Coinbase tape. Quotes only — these are not the user's fills."""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from datetime import datetime, timezone
from typing import Any

from .db import utcnow

PRODUCT = "https://api.coinbase.com/api/v3/brokerage/market/products/{product_id}"
FUTURES = (
    "https://api.coinbase.com/api/v3/brokerage/market/products"
    "?product_type=FUTURE&limit=250"
)
USER_AGENT = "keystone-infinity/0.1"


def fetch_json(url: str, timeout: float = 12) -> Any:
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return json.loads(response.read().decode("utf-8"))


def _num(value: Any) -> float | None:
    if value is None or value == "":
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _product(payload: dict[str, Any]) -> dict[str, Any]:
    if "product_id" in payload:
        return payload
    return payload.get("product") or payload


def _stale_intx(product: dict[str, Any], spot_btc: float | None) -> bool:
    if product.get("product_venue") != "INTX" and not str(product.get("product_id", "")).endswith("-INTX"):
        return False
    details = (product.get("future_product_details") or {}).get("perpetual_details") or {}
    funding_time = details.get("funding_time") or ""
    if funding_time:
        try:
            stamp = funding_time.replace("Z", "+00:00")
            seen = datetime.fromisoformat(stamp)
            age = datetime.now(timezone.utc) - seen.astimezone(timezone.utc)
            if age.total_seconds() > 7 * 24 * 3600:
                return True
        except ValueError:
            return True
    price = _num(product.get("price"))
    if spot_btc and price and product.get("product_id", "").startswith("BTC-"):
        if abs(price - spot_btc) / spot_btc > 0.15:
            return True
    return False


def quote_from_product(product: dict[str, Any], market: str, spot_btc: float | None = None) -> dict[str, Any]:
    details = product.get("future_product_details") or {}
    perp = details.get("perpetual_details") or {}
    stale = _stale_intx(product, spot_btc)
    note = ""
    if stale:
        note = "INTX quote looks frozen after the Oct 2026 derivatives cutover. Not treated as a live mark."
    return {
        "symbol": product.get("product_id") or "",
        "venue": "coinbase",
        "market": market,
        "price": _num(product.get("price")) or _num(product.get("mid_market_price")),
        "bid": _num(product.get("best_bid_price")),
        "ask": _num(product.get("best_ask_price")),
        "change_24h": _num(product.get("price_percentage_change_24h")),
        "funding_rate": _num(perp.get("funding_rate") or details.get("funding_rate")),
        "stale": stale,
        "ts": utcnow(),
        "display_name": product.get("display_name") or product.get("product_id") or "",
        "note": note,
    }


def _expiry(product: dict[str, Any]) -> str:
    return (product.get("future_product_details") or {}).get("contract_expiry") or ""


def _year(product: dict[str, Any]) -> int:
    expiry = _expiry(product)
    if len(expiry) >= 4 and expiry[:4].isdigit():
        return int(expiry[:4])
    return 0


def _still_listed(product: dict[str, Any]) -> bool:
    expiry = _expiry(product)
    if not expiry:
        return True
    try:
        stamp = datetime.fromisoformat(expiry.replace("Z", "+00:00"))
    except ValueError:
        return True
    return stamp > datetime.now(timezone.utc)


def select_futures(products: list[dict[str, Any]]) -> list[tuple[dict[str, Any], str]]:
    chosen: list[tuple[dict[str, Any], str]] = []
    perps = [
        product
        for product in products
        if str(product.get("product_id", "")).startswith(("BIP-", "ETP-")) and _year(product) >= 2080
    ]
    for product in perps:
        if product.get("product_id") in {"BIP-20DEC30-CDE", "ETP-20DEC30-CDE"} or len(perps) <= 2:
            chosen.append((product, "perp"))
    dated = [
        product
        for product in products
        if str(product.get("product_id", "")).startswith(("BIT-", "ET-", "SOL-"))
        and (product.get("future_product_details") or {}).get("contract_expiry_type") == "EXPIRING"
        and 2020 < _year(product) < 2080
        and _still_listed(product)
    ]
    dated.sort(key=lambda product: (product.get("future_product_details") or {}).get("contract_expiry") or "")
    seen_roots = set()
    for product in dated:
        root = str(product.get("product_id", "")).split("-", 1)[0]
        if root in seen_roots:
            continue
        seen_roots.add(root)
        chosen.append((product, "futures"))
        if len(seen_roots) >= 2:
            break
    intx = [
        product
        for product in products
        if str(product.get("product_id", "")).endswith("-INTX")
        and str(product.get("product_id", "")).startswith(("BTC-PERP", "ETH-PERP"))
    ]
    for product in intx:
        chosen.append((product, "perp"))
    return chosen


class Tape:
    def __init__(self) -> None:
        self.last_error = ""
        self.last_ok = ""
        self.updated_at = ""

    def poll(self, db) -> None:
        try:
            spots = []
            spot_btc = None
            for symbol in ("BTC-USD", "ETH-USD", "SOL-USD"):
                payload = fetch_json(PRODUCT.format(product_id=symbol))
                product = _product(payload)
                quote = quote_from_product(product, "crypto")
                if symbol == "BTC-USD":
                    spot_btc = quote.get("price")
                spots.append(quote)
            futures_payload = fetch_json(FUTURES)
            products = futures_payload.get("products") or []
            # The expiring list does not include INTX perpetuals. Pull those separately.
            intx_payload = fetch_json(FUTURES.replace("limit=250", "contract_expiry_type=PERPETUAL&limit=250"))
            products.extend(intx_payload.get("products") or [])
            written = 0
            for quote in spots:
                db.upsert_quote(quote)
                written += 1
            for product, market in select_futures(products):
                quote = quote_from_product(product, market, spot_btc)
                if quote["symbol"]:
                    db.upsert_quote(quote)
                    written += 1
            self.last_error = ""
            self.last_ok = f"{written} coinbase products"
            self.updated_at = utcnow()
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError, KeyError, ValueError) as exc:
            self.last_error = str(exc)
            self.last_ok = ""
