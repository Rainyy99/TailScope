"""Unit 4 tests: paper-trading agent + public track record.

Fixture-driven scenarios over synthetic verdict snapshots + raw caches.
The join between a verdict and its price is the verdict's
``data_timestamp`` -> raw cache filename stamp -> ``base_token_price_usd``
— exactly the path the live data takes.
"""
import json
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from tailscope import agent as agent_mod
from tailscope.agent import (LedgerError, derive_portfolio, load_ledger,
                             price_for, load_price_index, run_agent,
                             track_record_payload)
from tailscope.api import VerdictStore
from tailscope.export_api import export_api

T0 = datetime(2026, 12, 3, 0, 0, tzinfo=timezone.utc)


def stamp(dt):
    return dt.strftime("%Y%m%dT%H%M%SZ")


def make_verdict(pool, score=80.0, label="STRONG", flags=None, data_ts=T0,
                 name=None):
    return {
        "pool_address": pool,
        "base_token_address": f"BASE_{pool}",
        "name": name or f"{pool} / SOL",
        "score": score,
        "label": label,
        "sub_scores": {"demand_proof": score, "liquidity": score,
                       "momentum_sanity": score},
        "bull_reasons": ["evidence"],
        "bear_points": ["counter"],
        "red_flags": flags or [],
        "data_timestamp": data_ts.isoformat(),
        "verdict_at": data_ts.isoformat(),
        "pool_created_at": None,
        "reserve_in_usd": 100_000.0,
        "age_status": "fresh",
    }


def write_snapshot(verdicts_dir, filename, verdicts, run_at):
    verdicts_dir.mkdir(parents=True, exist_ok=True)
    payload = {"run_at": run_at.isoformat(), "count": len(verdicts),
               "verdicts": verdicts}
    (verdicts_dir / filename).write_text(json.dumps(payload), encoding="utf-8")


def write_raw(raw_dir, fetch_at, endpoint, prices):
    """prices: {pool_address: price-or-None}; written like the real API
    (price as a string, key present but null when unknown)."""
    raw_dir.mkdir(parents=True, exist_ok=True)
    data = []
    for address, price in prices.items():
        data.append({
            "id": f"solana_{address}", "type": "pool",
            "attributes": {
                "address": address, "name": f"{address} / SOL",
                "base_token_price_usd": None if price is None else str(price),
            },
            "relationships": {},
        })
    path = raw_dir / f"{stamp(fetch_at)}-{endpoint}.json"
    path.write_text(json.dumps({"data": data}), encoding="utf-8")
    return path


class AgentCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.data = Path(self.tmp.name) / "data"
        self.verdicts = self.data / "verdicts"
        self.raw = self.data / "raw"
        self.t1 = T0 + timedelta(hours=1)          # second fetch
        self.run1 = T0 + timedelta(minutes=1)      # first snapshot run
        self.run2 = self.t1 + timedelta(minutes=1)  # second snapshot run

    def tearDown(self):
        self.tmp.cleanup()

    def snap1(self, verdicts, prices):
        write_snapshot(self.verdicts, f"{stamp(self.run1)}.json",
                       verdicts, run_at=self.run1)
        write_raw(self.raw, T0, "new_pools", prices)

    def snap2(self, verdicts, prices):
        write_snapshot(self.verdicts, f"{stamp(self.run2)}.json",
                       verdicts, run_at=self.run2)
        write_raw(self.raw, self.t1, "new_pools", prices)

    def go(self):
        return run_agent(self.data)


class TestOpenRules(AgentCase):
    def test_open_on_strong_clean(self):
        self.snap1([make_verdict("POOL_A", score=88.0)], {"POOL_A": 1.5})
        result = self.go()
        entries = result["new_entries"]
        self.assertEqual(len(entries), 1)
        entry = entries[0]
        self.assertEqual(entry["action"], "OPEN")
        self.assertEqual(entry["price"], 1.5)
        self.assertEqual(entry["stake_usd"], agent_mod.STAKE_USD)
        self.assertEqual(entry["score"], 88.0)
        portfolio = result["portfolio"]
        self.assertEqual(portfolio["cash_usd"], 9900.00)
        self.assertEqual(len(portfolio["open_positions"]), 1)
        self.assertEqual(portfolio["equity_usd"], 10000.00)

    def test_no_open_on_red_flag_strong(self):
        self.snap1([make_verdict("POOL_A", score=90.0,
                                 flags=["WASH_SIGNATURE"])],
                   {"POOL_A": 1.5})
        self.assertEqual(self.go()["new_entries"], [])

    def test_no_open_below_strong(self):
        self.snap1([make_verdict("POOL_A", score=60.0, label="WATCH"),
                    make_verdict("POOL_B", score=0.0,
                                 label="INSUFFICIENT_DATA")],
                   {"POOL_A": 1.0, "POOL_B": 1.0})
        self.assertEqual(self.go()["new_entries"], [])

    def test_no_open_without_price(self):
        # Verdict exists but its fetch was never cached -> no price, no trade.
        write_snapshot(self.verdicts, f"{stamp(self.run1)}.json",
                       [make_verdict("POOL_A")], run_at=self.run1)
        self.assertEqual(self.go()["new_entries"], [])

    def test_no_open_on_null_price(self):
        self.snap1([make_verdict("POOL_A")], {"POOL_A": None})
        self.assertEqual(self.go()["new_entries"], [])

    def test_no_lookahead_open_uses_second_snapshot_only(self):
        self.snap1([make_verdict("POOL_A", score=40.0, label="WEAK")],
                   {"POOL_A": 1.0})
        self.snap2([make_verdict("POOL_A", score=85.0, data_ts=self.t1)],
                   {"POOL_A": 1.2})
        entries = self.go()["new_entries"]
        self.assertEqual(len(entries), 1)
        self.assertEqual(entries[0]["at"], self.run2.isoformat())
        self.assertEqual(entries[0]["price"], 1.2)


class TestCloseRules(AgentCase):
    def open_a(self, price=1.0):
        self.snap1([make_verdict("POOL_A", score=90.0)], {"POOL_A": price})

    def test_close_on_verdict_decay(self):
        self.open_a()
        self.snap2([make_verdict("POOL_A", score=35.0, label="WEAK",
                                 data_ts=self.t1)], {"POOL_A": 1.10})
        result = self.go()
        closes = [e for e in result["ledger"]["entries"]
                  if e["action"] == "CLOSE"]
        self.assertEqual(len(closes), 1)
        self.assertEqual(closes[0]["reason"], "verdict_decay")
        self.assertEqual(closes[0]["pnl_usd"], 10.00)
        self.assertEqual(result["portfolio"]["cash_usd"], 10010.00)
        self.assertEqual(result["portfolio"]["realised_pnl_usd"], 10.00)

    def test_close_on_red_flags_beats_decay_and_tp(self):
        self.open_a()
        # Flagged AND pumped: red_flags has priority as the exit reason.
        self.snap2([make_verdict("POOL_A", score=95.0,
                                 flags=["SELL_PRESSURE"], data_ts=self.t1)],
                   {"POOL_A": 2.0})
        entries = self.go()["ledger"]["entries"]
        close = [e for e in entries if e["action"] == "CLOSE"][0]
        self.assertEqual(close["reason"], "red_flags")
        self.assertEqual(close["pnl_usd"], 100.00)

    def test_take_profit(self):
        self.open_a()
        self.snap2([make_verdict("POOL_A", score=95.0, data_ts=self.t1)],
                   {"POOL_A": 1.60})
        close = [e for e in self.go()["ledger"]["entries"]
                 if e["action"] == "CLOSE"][0]
        self.assertEqual(close["reason"], "take_profit")
        self.assertEqual(close["pnl_usd"], 60.00)

    def test_stop_loss(self):
        self.open_a()
        self.snap2([make_verdict("POOL_A", score=80.0, data_ts=self.t1)],
                   {"POOL_A": 0.60})
        close = [e for e in self.go()["ledger"]["entries"]
                 if e["action"] == "CLOSE"][0]
        self.assertEqual(close["reason"], "stop_loss")
        self.assertEqual(close["pnl_usd"], -40.00)

    def test_hold_when_verdict_stays_strong(self):
        self.open_a()
        self.snap2([make_verdict("POOL_A", score=85.0, data_ts=self.t1)],
                   {"POOL_A": 1.20})
        result = self.go()
        self.assertEqual(len(result["portfolio"]["open_positions"]), 1)
        pos = result["portfolio"]["open_positions"][0]
        self.assertEqual(pos["unrealised_pnl_usd"], 20.00)
        self.assertFalse(pos["price_stale"])


class TestMissingData(AgentCase):
    def test_missing_price_skips_close_and_marks_stale(self):
        self.snap1([make_verdict("POOL_A", score=90.0)], {"POOL_A": 1.0})
        # Second snapshot: verdict collapsed, but price is null -> no exit
        # at an invented price; position held and marked stale.
        self.snap2([make_verdict("POOL_A", score=10.0, label="AVOID",
                                 data_ts=self.t1)], {"POOL_A": None})
        result = self.go()
        self.assertEqual([e["action"] for e in result["ledger"]["entries"]],
                         ["OPEN"])
        pos = result["portfolio"]["open_positions"][0]
        self.assertTrue(pos["price_stale"])
        self.assertEqual(pos["last_price"], 1.0)
        self.assertEqual(result["portfolio"]["equity_usd"], 10000.00)

    def test_disappeared_pool_stays_open_stale(self):
        self.snap1([make_verdict("POOL_A", score=90.0)], {"POOL_A": 2.0})
        self.snap2([make_verdict("POOL_B", score=20.0, label="AVOID",
                                 data_ts=self.t1)], {"POOL_B": 1.0})
        result = self.go()
        self.assertEqual([e["action"] for e in result["ledger"]["entries"]],
                         ["OPEN"])
        pos = result["portfolio"]["open_positions"][0]
        self.assertEqual(pos["pool_address"], "POOL_A")
        self.assertTrue(pos["price_stale"])


class TestAccounting(AgentCase):
    def test_full_cycle_reconciles_to_the_cent(self):
        t2 = self.t1 + timedelta(hours=1)
        run3 = t2 + timedelta(minutes=1)
        # Snapshot 1: A and B open, C is only WATCH.
        self.snap1([make_verdict("POOL_A", score=90.0),
                    make_verdict("POOL_B", score=80.0),
                    make_verdict("POOL_C", score=60.0, label="WATCH")],
                   {"POOL_A": 2.00, "POOL_B": 4.00, "POOL_C": 1.00})
        # Snapshot 2: A +50% -> take-profit; B -25% holds; C turns STRONG.
        self.snap2([make_verdict("POOL_A", score=95.0, data_ts=self.t1),
                    make_verdict("POOL_B", score=85.0, data_ts=self.t1),
                    make_verdict("POOL_C", score=85.0, data_ts=self.t1)],
                   {"POOL_A": 3.00, "POOL_B": 3.00, "POOL_C": 1.00})
        # Snapshot 3: B -50% from entry -> stop-loss; C decays at +10%.
        write_snapshot(self.verdicts, f"{stamp(run3)}.json",
                       [make_verdict("POOL_B", score=80.0, data_ts=t2),
                        make_verdict("POOL_C", score=30.0, label="WEAK",
                                     data_ts=t2)],
                       run_at=run3)
        write_raw(self.raw, t2, "new_pools", {"POOL_B": 2.00, "POOL_C": 1.10})

        result = self.go()
        portfolio = result["portfolio"]
        self.assertEqual(portfolio["realised_pnl_usd"], 10.00)   # +50 -50 +10
        self.assertEqual(portfolio["cash_usd"], 10010.00)
        self.assertEqual(portfolio["equity_usd"], 10010.00)
        self.assertEqual(portfolio["open_positions"], [])
        closed = {(c["pool_address"], c["exit_reason"])
                  for c in portfolio["closed_positions"]}
        self.assertEqual(closed, {("POOL_A", "take_profit"),
                                  ("POOL_B", "stop_loss"),
                                  ("POOL_C", "verdict_decay")})
        # Independent re-derivation from the raw entries must agree exactly.
        entries = result["ledger"]["entries"]
        opens = sum(e["stake_usd"] for e in entries if e["action"] == "OPEN")
        back = sum(e["stake_usd"] + e["pnl_usd"]
                   for e in entries if e["action"] == "CLOSE")
        self.assertEqual(10000.00 - opens + back, portfolio["cash_usd"])
        # Track record stats: 3 trades, 2 wins, 1 loss.
        payload = track_record_payload(result["ledger"])
        self.assertEqual(payload["summary"]["trades"], 3)
        self.assertEqual(payload["summary"]["wins"], 2)
        self.assertEqual(payload["summary"]["losses"], 1)
        self.assertEqual(payload["summary"]["win_rate_pct"], 66.67)

    def test_idempotent_rerun(self):
        self.snap1([make_verdict("POOL_A", score=90.0)], {"POOL_A": 1.0})
        first = self.go()
        ledger_file = self.data / "agent" / "ledger.json"
        bytes_after_first = ledger_file.read_bytes()
        second = self.go()
        self.assertEqual(second["new_entries"], [])
        self.assertEqual(len(second["ledger"]["entries"]),
                         len(first["ledger"]["entries"]))
        self.assertEqual(ledger_file.read_bytes(), bytes_after_first)

    def test_cash_cap_blocks_opens(self):
        # 150 STRONG pools but only $10,000 / $100 = 100 stakes available.
        verdicts = [make_verdict(f"POOL_{i:03d}", score=90.0)
                    for i in range(150)]
        prices = {f"POOL_{i:03d}": 1.0 for i in range(150)}
        self.snap1(verdicts, prices)
        result = self.go()
        self.assertEqual(len(result["portfolio"]["open_positions"]), 100)
        self.assertEqual(result["portfolio"]["cash_usd"], 0.00)


class TestLedgerSafety(AgentCase):
    def test_corrupt_ledger_raises_and_is_not_overwritten(self):
        ledger_path = self.data / "agent" / "ledger.json"
        ledger_path.parent.mkdir(parents=True)
        ledger_path.write_text("{not json", encoding="utf-8")
        self.snap1([make_verdict("POOL_A")], {"POOL_A": 1.0})
        with self.assertRaises(LedgerError):
            self.go()
        self.assertEqual(ledger_path.read_text(encoding="utf-8"), "{not json")

    def test_malformed_entry_raises(self):
        ledger_path = self.data / "agent" / "ledger.json"
        ledger_path.parent.mkdir(parents=True)
        doc = {"version": 1, "processed_snapshots": [],
               "entries": [{"action": "OPEN", "pool_address": "POOL_A"}]}
        ledger_path.write_text(json.dumps(doc), encoding="utf-8")
        with self.assertRaises(LedgerError):
            load_ledger(ledger_path)

    def test_double_open_in_ledger_raises(self):
        entry = {"action": "OPEN", "pool_address": "POOL_A", "price": 1.0,
                 "stake_usd": 100.0, "at": T0.isoformat(), "name": "A"}
        ledger = {"starting_balance_usd": 10000.0,
                  "entries": [entry, dict(entry)], "last_prices": {}}
        with self.assertRaises(LedgerError):
            derive_portfolio(ledger)

    def test_price_for_uses_own_snapshot_only(self):
        write_raw(self.raw, T0, "new_pools", {"POOL_A": 1.0})
        write_raw(self.raw, self.t1, "new_pools", {"POOL_A": 9.0})
        index = load_price_index(self.raw)
        v1 = make_verdict("POOL_A", data_ts=T0)
        v2 = make_verdict("POOL_A", data_ts=self.t1)
        self.assertEqual(price_for(index, v1), 1.0)
        self.assertEqual(price_for(index, v2), 9.0)
        v_bad = make_verdict("POOL_A", data_ts=T0)
        v_bad["data_timestamp"] = "not-a-date"
        self.assertIsNone(price_for(index, v_bad))


class TestExportIntegration(AgentCase):
    def test_agent_json_written_by_export(self):
        self.snap1([make_verdict("POOL_A", score=90.0)], {"POOL_A": 1.0})
        self.go()
        store = VerdictStore(self.verdicts)
        out = Path(self.tmp.name) / "site" / "api"
        summary = export_api(store, out)
        self.assertEqual(summary["agent_entries"], 1)
        payload = json.loads((out / "agent.json").read_text())
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["kind"], "agent_track_record")
        self.assertEqual(payload["summary"]["open_positions"], 1)
        self.assertEqual(len(payload["open_positions"]), 1)
        meta = json.loads((out / "api.json").read_text())
        self.assertEqual(meta["endpoints"]["agent"], "agent.json")
        readme = (out / "README.md").read_text()
        self.assertIn("agent.json", readme)

    def test_export_without_ledger_is_explicit_empty(self):
        self.snap1([make_verdict("POOL_A", score=90.0)], {"POOL_A": 1.0})
        store = VerdictStore(self.verdicts)
        out = Path(self.tmp.name) / "site" / "api"
        export_api(store, out)
        payload = json.loads((out / "agent.json").read_text())
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["summary"]["trades"], 0)
        self.assertEqual(payload["entries"], [])


if __name__ == "__main__":
    unittest.main()
