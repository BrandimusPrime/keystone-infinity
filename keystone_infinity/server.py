"""Local HTTP server for the Hydro Infinity visualizer and the ledger."""

from __future__ import annotations

import json
import mimetypes
import shutil
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

from .bots import BOTS, bot_for
from .db import utcnow
from .importers import ParseError, manual_action, parse_csv
from .sync import sync_all
from .tape import Tape

MAX_BODY = 8_000_000


def static_dir() -> Path:
    return Path(__file__).resolve().parent.parent / "static"


def _lane_quote(quotes: list[dict[str, Any]], bot: dict[str, Any]) -> dict[str, Any] | None:
    ranked = []
    for quote in quotes:
        if quote.get("stale"):
            continue
        if bot["market"] == "crypto" and quote.get("market") == "crypto" and bot["venue"] == "coinbase":
            ranked.append(quote)
        elif bot["id"] == "drift" and quote.get("market") == "perp" and not quote.get("stale"):
            ranked.append(quote)
        elif bot["id"] == "keel" and quote.get("market") == "futures":
            ranked.append(quote)
    if not ranked:
        return None
    prefer = {"tide": "BTC-USD", "drift": "BIP-20DEC30-CDE", "keel": "BIT-"}
    wanted = prefer.get(bot["id"], "")
    for quote in ranked:
        if quote["symbol"] == wanted or (wanted.endswith("-") and str(quote["symbol"]).startswith(wanted)):
            return quote
    return ranked[0]


def build_state(cfg, db, tape: Tape) -> dict[str, Any]:
    actions = db.recent_actions(60)
    quotes = db.quotes()
    counts: dict[str, int] = {}
    last_by_bot: dict[str, dict[str, Any]] = {}
    for action in actions:
        bot = bot_for(action["venue"], action["market"])
        if not bot:
            continue
        counts[bot["id"]] = counts.get(bot["id"], 0) + 1
        last_by_bot.setdefault(bot["id"], action)
    bots = []
    for bot in BOTS:
        quote = _lane_quote(quotes, bot) if bot["venue"] == "coinbase" else None
        history = db.quote_history(quote["symbol"]) if quote else []
        bots.append(
            {
                **bot,
                "actions": counts.get(bot["id"], 0),
                "last_action": last_by_bot.get(bot["id"]),
                "quote": quote,
                "history": history,
            }
        )
    connectors = {
        "coinbase_tape": {
            "ok": bool(tape.last_ok) and not tape.last_error,
            "detail": tape.last_error or tape.last_ok or "waiting for the first poll",
            "updated_at": tape.updated_at,
        },
        "coinbase_account": _connector(db, "coinbase", "drop a CDP view key at the path in config, or a Coinbase CSV"),
        "robinhood": _connector(db, "robinhood", "drop an activity CSV, or run keystone-infinity robinhood-login"),
    }
    return {
        "program": "Keystone Infinity",
        "swarm": "Hydro Infinity",
        "host_name": cfg.host_name,
        "now": utcnow(),
        "records_only": True,
        "bots": bots,
        "actions": actions,
        "quotes": quotes,
        "positions": db.positions(),
        "balances": db.balances(),
        "connectors": connectors,
        "action_count": db.count_actions(),
    }


def _connector(db, name: str, fallback: str) -> dict[str, Any]:
    for row in db.last_sync():
        if row["connector"] == name:
            return {"ok": bool(row["ok"]), "detail": row["message"], "updated_at": row["ts"]}
    return {"ok": False, "detail": fallback, "updated_at": ""}


class KeystoneHandler(BaseHTTPRequestHandler):
    cfg = None
    db = None
    tape = None

    def log_message(self, fmt: str, *args: Any) -> None:
        return

    def _send(self, status: int, body: bytes, content_type: str) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _json(self, status: int, payload: dict[str, Any]) -> None:
        self._send(status, json.dumps(payload).encode("utf-8"), "application/json; charset=utf-8")

    def _read_body(self) -> bytes:
        length = int(self.headers.get("Content-Length", "0") or 0)
        if length > MAX_BODY:
            raise ParseError("upload is too large")
        return self.rfile.read(length) if length else b""

    def do_GET(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        if parsed.path in {"/", "/index.html"}:
            page = (static_dir() / "index.html").read_bytes()
            self._send(200, page, "text/html; charset=utf-8")
            return
        if parsed.path.startswith("/static/"):
            rel = parsed.path[len("/static/") :]
            target = (static_dir() / rel).resolve()
            root = static_dir().resolve()
            if not str(target).startswith(str(root)) or not target.is_file():
                self._json(404, {"error": "not found"})
                return
            mime = mimetypes.guess_type(target.name)[0] or "application/octet-stream"
            self._send(200, target.read_bytes(), mime)
            return
        if parsed.path == "/api/health":
            self._json(200, {"ok": True, "program": "Keystone Infinity", "now": utcnow()})
            return
        if parsed.path == "/api/state":
            self._json(200, build_state(self.cfg, self.db, self.tape))
            return
        if parsed.path == "/api/actions":
            limit = int((parse_qs(parsed.query).get("limit") or ["80"])[0])
            self._json(200, {"actions": self.db.recent_actions(max(1, min(limit, 500)))})
            return
        self._json(404, {"error": "not found"})

    def do_POST(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        try:
            raw = self._read_body()
            if parsed.path == "/api/actions":
                payload = json.loads(raw.decode("utf-8") or "{}")
                inserted, skipped = self.db.insert_actions([manual_action(payload)])
                self._json(200, {"inserted": inserted, "skipped": skipped})
                return
            if parsed.path == "/api/import":
                text = raw.decode("utf-8")
                kind, rows = parse_csv(text)
                inserted, skipped = self.db.insert_actions(rows)
                self.db.log_sync("csv", True, f"{kind}: imported {inserted}, skipped {skipped}")
                self._json(200, {"format": kind, "inserted": inserted, "skipped": skipped, "parsed": len(rows)})
                return
            if parsed.path == "/api/sync":
                self._json(200, sync_all(self.cfg, self.db))
                return
        except ParseError as exc:
            self._json(400, {"error": str(exc)})
            return
        except json.JSONDecodeError:
            self._json(400, {"error": "body was not json"})
            return
        self._json(404, {"error": "not found"})


def ingest_inbox(cfg, db) -> int:
    inbox = cfg.inbox
    inbox.mkdir(parents=True, exist_ok=True)
    done = inbox / "done"
    done.mkdir(exist_ok=True)
    taken = 0
    for path in sorted(inbox.iterdir()):
        if path.suffix.lower() not in {".csv", ".txt"} or not path.is_file():
            continue
        try:
            kind, rows = parse_csv(path.read_text(encoding="utf-8"))
        except (ParseError, UnicodeError) as exc:
            db.log_sync("inbox", False, f"{path.name}: {exc}")
            continue
        inserted, skipped = db.insert_actions(rows)
        db.log_sync("inbox", True, f"{path.name} ({kind}) inserted {inserted} skipped {skipped}")
        shutil.move(str(path), str(done / f"{utcnow().replace(':', '')}-{path.name}"))
        taken += 1
    return taken


def _loop(interval: float, fn) -> None:
    while True:
        try:
            fn()
        except Exception as exc:  # noqa: BLE001 — background loop must stay up
            print(f"keystone-infinity background error: {type(exc).__name__}: {exc}", flush=True)
        threading.Event().wait(interval)


def serve(cfg, db, block: bool = True) -> ThreadingHTTPServer:
    cfg.data_dir.mkdir(parents=True, exist_ok=True)
    cfg.inbox.mkdir(parents=True, exist_ok=True)
    tape = Tape()
    if cfg.tape_enabled:
        tape.poll(db)
        threading.Thread(target=_loop, args=(cfg.tape_interval, lambda: tape.poll(db)), daemon=True).start()
    threading.Thread(target=_loop, args=(cfg.inbox_interval, lambda: ingest_inbox(cfg, db)), daemon=True).start()
    KeystoneHandler.cfg = cfg
    KeystoneHandler.db = db
    KeystoneHandler.tape = tape
    httpd = ThreadingHTTPServer((cfg.host, cfg.port), KeystoneHandler)
    httpd.tape = tape
    if not block:
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        return httpd
    print(f"Keystone Infinity on http://{cfg.host}:{httpd.server_address[1]}", flush=True)
    httpd.serve_forever()
    return httpd
