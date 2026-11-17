"""Paths and config for the Keystone box. Secrets stay in files, never in the UI."""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from pathlib import Path


def config_path() -> Path:
    raw = os.environ.get(
        "KEYSTONE_CONFIG",
        str(Path.home() / ".config" / "keystone-infinity" / "config.json"),
    )
    return Path(raw).expanduser()


def default_data_dir() -> Path:
    return Path.home() / ".local" / "share" / "keystone-infinity" / "var"


@dataclass
class Config:
    host: str = "127.0.0.1"
    port: int = 4747
    host_name: str = "keystone"
    data_dir: Path = field(default_factory=default_data_dir)
    coinbase_key_file: str = ""
    tape_enabled: bool = True
    tape_interval: float = 20.0
    inbox_interval: float = 8.0

    @property
    def db_path(self) -> Path:
        return self.data_dir / "ledger.sqlite"

    @property
    def inbox(self) -> Path:
        return self.data_dir / "inbox"

    @property
    def robinhood_dir(self) -> Path:
        return config_path().parent / "robinhood"


def _loopback_only(host: str) -> None:
    if host not in {"127.0.0.1", "localhost", "::1"}:
        raise SystemExit(
            f"Refusing to bind {host}. Keystone Infinity stays on localhost. "
            "Use an SSH tunnel if you need to view it from another machine."
        )


def load_config() -> Config:
    path = config_path()
    data: dict = {}
    if path.is_file():
        data = json.loads(path.read_text(encoding="utf-8"))
    cfg = Config(
        host=str(data.get("host", "127.0.0.1")),
        port=int(data.get("port", 4747)),
        host_name=str(data.get("host_name", "keystone")),
        data_dir=Path(data.get("data_dir", str(default_data_dir()))).expanduser(),
        coinbase_key_file=str(data.get("coinbase_key_file", "")),
        tape_enabled=bool(data.get("tape_enabled", True)),
        tape_interval=float(data.get("tape_interval", 20)),
        inbox_interval=float(data.get("inbox_interval", 8)),
    )
    if not cfg.coinbase_key_file:
        candidate = path.parent / "cdp_api_key.json"
        if candidate.is_file():
            cfg.coinbase_key_file = str(candidate)
    _loopback_only(cfg.host)
    return cfg


def write_default_config(path: Path | None = None) -> Path:
    path = path or config_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        return path
    key_hint = path.parent / "cdp_api_key.json"
    body = {
        "host": "127.0.0.1",
        "port": 4747,
        "host_name": "keystone",
        "data_dir": str(default_data_dir()),
        "coinbase_key_file": str(key_hint),
        "tape_enabled": True,
        "tape_interval": 20,
        "inbox_interval": 8,
    }
    path.write_text(json.dumps(body, indent=2) + "\n", encoding="utf-8")
    os.chmod(path, 0o600)
    return path
