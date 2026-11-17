import json
import tempfile
import unittest
import urllib.request
from pathlib import Path

from keystone_infinity.config import Config
from keystone_infinity.db import Database
from keystone_infinity.importers import parse_csv, parse_number
from keystone_infinity.server import serve
from keystone_infinity.tape import select_futures


ROOT = Path(__file__).resolve().parent


class ImportTests(unittest.TestCase):
    def test_robinhood_activity(self):
        kind, rows = parse_csv((ROOT / "fixtures" / "robinhood_activity.csv").read_text())
        self.assertEqual(kind, "robinhood")
        markets = {(row["symbol"], row["market"], row["side"]) for row in rows}
        self.assertIn(("BTC", "crypto", "buy"), markets)
        self.assertIn(("ETH", "crypto", "sell"), markets)
        self.assertIn(("MARGIN", "margin", "interest"), markets)
        self.assertIn(("BTC Mini", "futures", "buy"), markets)
        self.assertIn(("ETH-PERP", "perp", "buy"), markets)
        self.assertFalse(any(row["note"].startswith("ACH") for row in rows))

    def test_coinbase_history_skips_rewards(self):
        kind, rows = parse_csv((ROOT / "fixtures" / "coinbase_history.csv").read_text())
        self.assertEqual(kind, "coinbase")
        self.assertEqual(len(rows), 3)
        by_id = {row["external_id"]: row for row in rows}
        self.assertEqual(by_id["a1"]["market"], "crypto")
        self.assertEqual(by_id["a2"]["side"], "sell")
        self.assertEqual(by_id["a3"]["market"], "perp")
        self.assertEqual(by_id["a3"]["symbol"], "BIP-20DEC30-CDE")

    def test_money_parse(self):
        self.assertEqual(parse_number("($1.25)"), -1.25)
        self.assertEqual(parse_number("$65,010.00"), 65010.0)

    def test_dedupe(self):
        text = (ROOT / "fixtures" / "coinbase_history.csv").read_text()
        _, rows = parse_csv(text)
        with tempfile.TemporaryDirectory() as tmp:
            db = Database(Path(tmp) / "ledger.sqlite")
            first, skipped = db.insert_actions(rows)
            again, skipped_again = db.insert_actions(rows)
            self.assertEqual(first, 3)
            self.assertEqual(skipped, 0)
            self.assertEqual(again, 0)
            self.assertEqual(skipped_again, 3)
            db.close()


class TapeSelectionTests(unittest.TestCase):
    def test_picks_cde_perp_and_nearest_dated(self):
        products = [
            {"product_id": "BIP-20DEC30-CDE", "future_product_details": {"contract_expiry": "2089-12-30T16:00:00Z", "contract_expiry_type": "EXPIRING"}},
            {"product_id": "BIT-27NOV26-CDE", "future_product_details": {"contract_expiry": "2026-11-27T16:00:00Z", "contract_expiry_type": "EXPIRING"}},
            {"product_id": "BIT-26DEC25-CDE", "future_product_details": {"contract_expiry": "2025-12-26T16:00:00Z", "contract_expiry_type": "EXPIRING"}},
            {"product_id": "BTC-PERP-INTX", "future_product_details": {"contract_expiry": None, "contract_expiry_type": "PERPETUAL"}},
            {"product_id": "DOGE-PERP-INTX", "future_product_details": {"contract_expiry_type": "PERPETUAL"}},
        ]
        chosen = select_futures(products)
        ids = [item[0]["product_id"] for item in chosen]
        self.assertIn("BIP-20DEC30-CDE", ids)
        self.assertIn("BIT-27NOV26-CDE", ids)
        self.assertNotIn("BIT-26DEC25-CDE", ids)
        self.assertIn("BTC-PERP-INTX", ids)
        self.assertNotIn("DOGE-PERP-INTX", ids)


class ServerTests(unittest.TestCase):
    def test_import_roundtrip(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cfg = Config(host="127.0.0.1", port=0, data_dir=root / "var", tape_enabled=False)
            db = Database(cfg.db_path)
            httpd = serve(cfg, db, block=False)
            port = httpd.server_address[1]
            base = f"http://127.0.0.1:{port}"
            try:
                health = json.loads(urllib.request.urlopen(base + "/api/health", timeout=5).read())
                self.assertTrue(health["ok"])
                page = urllib.request.urlopen(base + "/", timeout=5).read().decode()
                self.assertIn("Hydro Infinity", page)
                body = (ROOT / "fixtures" / "robinhood_activity.csv").read_bytes()
                request = urllib.request.Request(base + "/api/import", data=body, method="POST")
                imported = json.loads(urllib.request.urlopen(request, timeout=5).read())
                self.assertEqual(imported["inserted"], 5)
                state = json.loads(urllib.request.urlopen(base + "/api/state", timeout=5).read())
                self.assertEqual(state["action_count"], 5)
                self.assertFalse(state["connectors"]["robinhood"]["ok"])
                self.assertFalse(state["connectors"]["coinbase_account"]["ok"])
                self.assertEqual(len(state["bots"]), 6)
                self.assertEqual(state["host_name"], "keystone")
            finally:
                httpd.shutdown()
                db.close()


if __name__ == "__main__":
    unittest.main()
