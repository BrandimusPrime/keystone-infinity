"""keystone-infinity CLI. Records. Does not trade."""

from __future__ import annotations

import argparse
import getpass
import json
import sys
from pathlib import Path

from .config import load_config, write_default_config
from .db import Database
from .importers import ParseError, parse_csv
from .server import serve
from .sync import sync_all


def _db(cfg) -> Database:
    return Database(cfg.db_path)


def cmd_import(cfg, path: Path) -> int:
    try:
        kind, rows = parse_csv(path.read_text(encoding="utf-8"))
    except (ParseError, UnicodeError) as exc:
        print(f"import failed: {exc}", file=sys.stderr)
        return 1
    inserted, skipped = _db(cfg).insert_actions(rows)
    print(f"{kind}: inserted {inserted}, already recorded {skipped}, parsed {len(rows)}")
    return 0


def cmd_robinhood_login(cfg) -> int:
    try:
        import robin_stocks.robinhood as rh
    except ImportError:
        print("robin_stocks is not installed. pip install robin_stocks, or drop the activity CSV in the inbox.", file=sys.stderr)
        return 1
    username = input("Robinhood username: ").strip()
    password = getpass.getpass("Robinhood password (not stored in config): ")
    mfa = input("MFA code if you have one, otherwise enter: ").strip() or None
    cfg.robinhood_dir.mkdir(parents=True, exist_ok=True)
    cfg.robinhood_dir.chmod(0o700)
    rh.login(
        username=username,
        password=password,
        store_session=True,
        mfa_code=mfa,
        pickle_path=str(cfg.robinhood_dir),
    )
    print(f"Session stored in {cfg.robinhood_dir}. The service will read crypto fills and margin interest only.")
    print("Robinhood futures are not available from this library. Export the activity CSV for those.")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="keystone-infinity", description="Record Coinbase and Robinhood market actions on Keystone.")
    parser.add_argument("command", nargs="?", default="serve", choices=["serve", "import", "sync", "status", "robinhood-login"])
    parser.add_argument("path", nargs="?")
    parser.add_argument("--no-tape", action="store_true")
    args = parser.parse_args(argv)
    write_default_config()
    cfg = load_config()
    if args.no_tape:
        cfg.tape_enabled = False
    if args.command == "import":
        if not args.path:
            print("usage: keystone-infinity import FILE.csv", file=sys.stderr)
            return 2
        return cmd_import(cfg, Path(args.path))
    if args.command == "robinhood-login":
        return cmd_robinhood_login(cfg)
    if args.command == "sync":
        print(json.dumps(sync_all(cfg, _db(cfg)), indent=2))
        return 0
    if args.command == "status":
        db = _db(cfg)
        print(json.dumps({"actions": db.count_actions(), "quotes": len(db.quotes()), "sync": db.last_sync()}, indent=2))
        return 0
    serve(cfg, _db(cfg), block=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
