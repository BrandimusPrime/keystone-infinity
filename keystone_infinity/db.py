"""SQLite ledger. Actions are executions and interest, not public quotes."""

from __future__ import annotations

import json
import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


def utcnow() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


SCHEMA = """
CREATE TABLE IF NOT EXISTS actions (
  id INTEGER PRIMARY KEY,
  dedupe_key TEXT NOT NULL UNIQUE,
  ts TEXT NOT NULL,
  venue TEXT NOT NULL,
  market TEXT NOT NULL,
  symbol TEXT NOT NULL,
  side TEXT NOT NULL,
  qty REAL,
  price REAL,
  notional REAL,
  fee REAL,
  status TEXT,
  source TEXT NOT NULL,
  note TEXT,
  external_id TEXT,
  raw_json TEXT,
  recorded_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS quotes (
  symbol TEXT PRIMARY KEY,
  venue TEXT,
  market TEXT,
  price REAL,
  bid REAL,
  ask REAL,
  change_24h REAL,
  funding_rate REAL,
  stale INTEGER NOT NULL DEFAULT 0,
  ts TEXT,
  display_name TEXT,
  note TEXT
);
CREATE TABLE IF NOT EXISTS quote_history (
  id INTEGER PRIMARY KEY,
  symbol TEXT NOT NULL,
  price REAL,
  ts TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS positions (
  venue TEXT NOT NULL,
  market TEXT NOT NULL,
  symbol TEXT NOT NULL,
  qty REAL,
  entry REAL,
  ts TEXT,
  raw_json TEXT,
  PRIMARY KEY (venue, market, symbol)
);
CREATE TABLE IF NOT EXISTS balances (
  venue TEXT NOT NULL,
  kind TEXT NOT NULL,
  amount REAL,
  currency TEXT,
  ts TEXT,
  PRIMARY KEY (venue, kind)
);
CREATE TABLE IF NOT EXISTS sync_log (
  id INTEGER PRIMARY KEY,
  ts TEXT NOT NULL,
  connector TEXT NOT NULL,
  ok INTEGER NOT NULL,
  message TEXT
);
"""


class Database:
    def __init__(self, path: Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._conn = sqlite3.connect(self.path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA journal_mode=WAL")
        self._conn.executescript(SCHEMA)
        self._conn.commit()

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    def insert_actions(self, rows: list[dict[str, Any]]) -> tuple[int, int]:
        inserted = 0
        skipped = 0
        with self._lock:
            for row in rows:
                cur = self._conn.execute(
                    """
                    INSERT OR IGNORE INTO actions (
                      dedupe_key, ts, venue, market, symbol, side, qty, price,
                      notional, fee, status, source, note, external_id, raw_json, recorded_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        row["dedupe_key"],
                        row["ts"],
                        row["venue"],
                        row["market"],
                        row["symbol"],
                        row["side"],
                        row.get("qty"),
                        row.get("price"),
                        row.get("notional"),
                        row.get("fee"),
                        row.get("status") or "",
                        row["source"],
                        row.get("note") or "",
                        row.get("external_id") or "",
                        json.dumps(row.get("raw") or {}, default=str),
                        utcnow(),
                    ),
                )
                if cur.rowcount:
                    inserted += 1
                else:
                    skipped += 1
            self._conn.commit()
        return inserted, skipped

    def recent_actions(self, limit: int = 80) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT id, ts, venue, market, symbol, side, qty, price, notional,
                       fee, status, source, note, external_id, recorded_at
                FROM actions
                ORDER BY ts DESC, id DESC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()
        return [dict(row) for row in rows]

    def count_actions(self) -> int:
        with self._lock:
            return int(self._conn.execute("SELECT COUNT(*) FROM actions").fetchone()[0])

    def upsert_quote(self, quote: dict[str, Any]) -> None:
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO quotes (
                  symbol, venue, market, price, bid, ask, change_24h, funding_rate,
                  stale, ts, display_name, note
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(symbol) DO UPDATE SET
                  venue=excluded.venue,
                  market=excluded.market,
                  price=excluded.price,
                  bid=excluded.bid,
                  ask=excluded.ask,
                  change_24h=excluded.change_24h,
                  funding_rate=excluded.funding_rate,
                  stale=excluded.stale,
                  ts=excluded.ts,
                  display_name=excluded.display_name,
                  note=excluded.note
                """,
                (
                    quote["symbol"],
                    quote.get("venue") or "coinbase",
                    quote.get("market") or "crypto",
                    quote.get("price"),
                    quote.get("bid"),
                    quote.get("ask"),
                    quote.get("change_24h"),
                    quote.get("funding_rate"),
                    1 if quote.get("stale") else 0,
                    quote.get("ts") or utcnow(),
                    quote.get("display_name") or quote["symbol"],
                    quote.get("note") or "",
                ),
            )
            if quote.get("price") is not None:
                self._conn.execute(
                    "INSERT INTO quote_history (symbol, price, ts) VALUES (?, ?, ?)",
                    (quote["symbol"], quote["price"], quote.get("ts") or utcnow()),
                )
                self._conn.execute(
                    """
                    DELETE FROM quote_history
                    WHERE symbol = ? AND id NOT IN (
                      SELECT id FROM quote_history WHERE symbol = ?
                      ORDER BY id DESC LIMIT 40
                    )
                    """,
                    (quote["symbol"], quote["symbol"]),
                )
            self._conn.commit()

    def quotes(self) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM quotes ORDER BY market, symbol"
            ).fetchall()
        return [dict(row) for row in rows]

    def quote_history(self, symbol: str) -> list[float]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT price FROM quote_history WHERE symbol = ? ORDER BY id ASC",
                (symbol,),
            ).fetchall()
        return [float(row[0]) for row in rows if row[0] is not None]

    def upsert_position(self, row: dict[str, Any]) -> None:
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO positions (venue, market, symbol, qty, entry, ts, raw_json)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(venue, market, symbol) DO UPDATE SET
                  qty=excluded.qty,
                  entry=excluded.entry,
                  ts=excluded.ts,
                  raw_json=excluded.raw_json
                """,
                (
                    row["venue"],
                    row["market"],
                    row["symbol"],
                    row.get("qty"),
                    row.get("entry"),
                    row.get("ts") or utcnow(),
                    json.dumps(row.get("raw") or {}, default=str),
                ),
            )
            self._conn.commit()

    def positions(self) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT venue, market, symbol, qty, entry, ts FROM positions ORDER BY venue, symbol"
            ).fetchall()
        return [dict(row) for row in rows]

    def upsert_balance(self, venue: str, kind: str, amount: float, currency: str = "USD") -> None:
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO balances (venue, kind, amount, currency, ts)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(venue, kind) DO UPDATE SET
                  amount=excluded.amount,
                  currency=excluded.currency,
                  ts=excluded.ts
                """,
                (venue, kind, amount, currency, utcnow()),
            )
            self._conn.commit()

    def balances(self) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT venue, kind, amount, currency, ts FROM balances ORDER BY venue, kind"
            ).fetchall()
        return [dict(row) for row in rows]

    def log_sync(self, connector: str, ok: bool, message: str) -> None:
        with self._lock:
            self._conn.execute(
                "INSERT INTO sync_log (ts, connector, ok, message) VALUES (?, ?, ?, ?)",
                (utcnow(), connector, 1 if ok else 0, message[:500]),
            )
            self._conn.commit()

    def last_sync(self) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT connector, ts, ok, message FROM sync_log
                WHERE id IN (SELECT MAX(id) FROM sync_log GROUP BY connector)
                ORDER BY connector
                """
            ).fetchall()
        return [dict(row) for row in rows]
