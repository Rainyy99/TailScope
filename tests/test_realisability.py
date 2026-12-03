"""Fix round 15 tests: the realisability guard.

A price print is honoured in full only while its pool is liquid
(reserve >= LIQUIDITY_FLOOR_USD).  Below the floor, closes settle —
and open positions are marked — at the last liquid price scaled by
current / last-liquid reserve, sliding to $0 as the pool drains;
with no liquid snapshot in the pool's history the settlement is
$0.  Fixture scenarios pin the settlement shapes; a hand-built
ledger pins the append-only CORRECTION entries for pre-guard
closes; a real-data class asserts over the live ledger that no
closed position's effective P&L exceeds what the guard would have
settled.
"""
import json
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tailscope import agent as agent_mod
from tailscope.agent import (derive_portfolio, load_ledger,
                             load_price_index, price_for,
                             realisable_price, run_agent)
from tailscope.api import VerdictStore

ROOT = Path(__file__).resolve().parents[1]
T0 = datetime(2026, 12, 3, 0, 0, tzinfo=timezone.utc)


def stamp(dt):
    return dt.strftime("%Y%m%dT%H%M%SZ")


def make_verdict(pool, score=80.0, label="STRONG", flags=None, data_ts=T0,
                 reserve=100_000.0):
    return {
        "pool_address": pool,
        "base_token_address": f"BASE_{pool}",
        "name": f"{pool} / SOL",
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
        "reserve_in_usd": reserve,
        "age_status": "fresh",
    }


def write_snapshot(verdicts_dir, filename, verdicts, run_at):
    verdicts_dir.mkdir(parents=True, exist_ok=True)
    payload = {"run_at": run_at.isoformat(), "count": len(verdicts),
               "verdicts": verdicts}
    (verdicts_dir / filename).write_text(json.dumps(payload),
                                         encoding="utf-8")


def write_raw(raw_dir, fetch_at, prices):
    raw_dir.mkdir(parents=True, exist_ok=True)
    data = [{
        "id": f"solana_{address}", "type": "pool",
        "attributes": {
            "address": address, "name": f"{address} / SOL",
            "base_token_price_usd": None if price is None else str(price),
        },
        "relationships": {},
    } for address, price in prices.items()]
    path = raw_dir / f"{stamp(fetch_at)}-new_pools.json"
    path.write_text(json.dumps({"data": data}), encoding="utf-8")
    return path


class GuardCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.data = Path(self.tmp.name) / "data"
        self.verdicts = self.data / "verdicts"
        self.raw = self.data / "raw"
        self.t1 = T0 + timedelta(hours=1)
        self.run1 = T0 + timedelta(minutes=1)
        self.run2 = self.t1 + timedelta(minutes=1)

    def tearDown(self):
        self.tmp.cleanup()

    def snap(self, which, verdicts, prices):
        if which == 1:
            write_snapshot(self.verdicts, f"{stamp(self.run1)}.json",
                           verdicts, run_at=self.run1)
            write_raw(self.raw, T0, prices)
        else:
            write_snapshot(self.verdicts, f"{stamp(self.run2)}.json",
                           verdicts, run_at=self.run2)
            write_raw(self.raw, self.t1, prices)

    def open_a(self, price=2.0, reserve=100_000.0):
        self.snap(1, [make_verdict("POOL_A", reserve=reserve)],
                  {"POOL_A": price})


class TestGuardSettlements(GuardCase):
    def test_liquid_pool_settles_at_print(self):
        self.open_a(price=2.0)
        self.snap(2, [make_verdict("POOL_A", flags=["WASH_SIGNATURE"],
                                   data_ts=self.t1, reserve=50_000.0)],
                  {"POOL_A": 3.0})
        result = run_agent(self.data)
        closes = [e for e in result["new_entries"]
                  if e["action"] == "CLOSE"]
        self.assertEqual(len(closes), 1)
        self.assertEqual(closes[0]["price"], 3.0)
        self.assertEqual(closes[0]["pnl_usd"], 50.00)
        self.assertNotIn("guard_applied", closes[0])

    def test_collapsed_pool_settles_to_zero(self):
        self.open_a(price=2.0)
        self.snap(2, [make_verdict("POOL_A", flags=["THIN_LIQUIDITY_CHURN"],
                                   data_ts=self.t1, reserve=0.0)],
                  {"POOL_A": 50.0})
        result = run_agent(self.data)
        closes = [e for e in result["new_entries"]
                  if e["action"] == "CLOSE"]
        self.assertEqual(len(closes), 1)
        entry = closes[0]
        self.assertEqual(entry["price"], 0.0)
        self.assertEqual(entry["pnl_usd"], -100.00)
        self.assertTrue(entry["guard_applied"])
        self.assertEqual(entry["printed_price"], 50.0)
        self.assertEqual(entry["settled_price"], 0.0)
        self.assertEqual(entry["last_liquid_price"], 2.0)
        self.assertEqual(entry["last_liquid_reserve_usd"], 100_000.0)

    def test_mid_thin_pool_settles_proportionally(self):
        self.open_a(price=2.0)
        self.snap(2, [make_verdict("POOL_A", flags=["THIN_LIQUIDITY_CHURN"],
                                   data_ts=self.t1, reserve=250.0)],
                  {"POOL_A": 50.0})
        result = run_agent(self.data)
        closes = [e for e in result["new_entries"]
                  if e["action"] == "CLOSE"]
        self.assertEqual(len(closes), 1)
        # last liquid 2.0 @ reserve 100_000; now 250 -> 2.0 * 0.0025
        self.assertEqual(closes[0]["price"], 0.005)
        self.assertEqual(closes[0]["pnl_usd"], -99.75)

    def test_no_liquid_history_settles_zero(self):
        # Opened while already below the floor (opens do not gate on
        # reserve); no snapshot of this pool was ever liquid.
        self.open_a(price=1.0, reserve=500.0)
        self.snap(2, [make_verdict("POOL_A", flags=["WASH_SIGNATURE"],
                                   data_ts=self.t1, reserve=400.0)],
                  {"POOL_A": 5.0})
        result = run_agent(self.data)
        closes = [e for e in result["new_entries"]
                  if e["action"] == "CLOSE"]
        self.assertEqual(len(closes), 1)
        self.assertEqual(closes[0]["price"], 0.0)
        self.assertEqual(closes[0]["pnl_usd"], -100.00)
        self.assertIsNone(closes[0]["last_liquid_price"])
        # The zero-price CLOSE must survive a ledger reload (a second
        # run validates every entry) and change nothing.
        again = run_agent(self.data)
        self.assertEqual(again["new_entries"], [])
        self.assertEqual(again["corrections"], [])

    def test_unrealised_marking_uses_guard(self):
        self.open_a(price=2.0)
        # No close trigger: STRONG, clean, print +10% — but the
        # reserve has collapsed, so the MARK slides with it.
        self.snap(2, [make_verdict("POOL_A", score=85.0,
                                   data_ts=self.t1, reserve=250.0)],
                  {"POOL_A": 2.2})
        result = run_agent(self.data)
        portfolio = result["portfolio"]
        self.assertEqual(len(portfolio["open_positions"]), 1)
        pos = portfolio["open_positions"][0]
        self.assertEqual(pos["last_price"], 0.005)
        self.assertEqual(pos["printed_price"], 2.2)
        self.assertTrue(pos["guard_applied"])
        self.assertEqual(pos["unrealised_pnl_usd"], -99.75)
        self.assertEqual(portfolio["unrealised_pnl_usd"], -99.75)


class TestGuardFunction(unittest.TestCase):
    def test_unknown_reserve_honours_print(self):
        verdict = make_verdict("POOL_A", reserve=None)
        settled, info = realisable_price({}, [verdict], verdict, 3.0)
        self.assertEqual(settled, 3.0)
        self.assertIsNone(info)

    def test_last_liquid_anchor_skips_unpriced_verdict(self):
        # The MONKEY pattern: a later liquid verdict whose fetch was
        # never cached (price None) cannot anchor — the search must
        # continue to the older liquid verdict that carries a price.
        t1 = T0 + timedelta(hours=1)
        t2 = T0 + timedelta(hours=2)
        v1 = make_verdict("POOL_A", data_ts=T0, reserve=5_000.0)
        v2 = make_verdict("POOL_A", data_ts=t1, reserve=8_000.0)
        v3 = make_verdict("POOL_A", data_ts=t2, reserve=100.0)
        index = {(stamp(T0), "POOL_A"): 2.0, (stamp(t2), "POOL_A"): 9.0}
        settled, info = realisable_price(index, [v1, v2, v3], v3, 9.0)
        self.assertAlmostEqual(settled, 2.0 * 100.0 / 5_000.0)
        self.assertEqual(info["last_liquid_price"], 2.0)
        self.assertEqual(info["last_liquid_reserve_usd"], 5_000.0)


class TestCorrectionEntries(GuardCase):
    def _write_pre_guard_ledger(self):
        """A ledger whose round-14-style close booked a moon print
        from a pool that had already drained below the floor."""
        self.open_a(price=2.0)
        self.snap(2, [make_verdict("POOL_A", flags=["THIN_LIQUIDITY_CHURN"],
                                   data_ts=self.t1, reserve=250.0)],
                  {"POOL_A": 50.0})
        ledger = {
            "version": 1, "kind": "tailscope_agent_ledger",
            "starting_balance_usd": 10_000.0, "stake_usd": 100.0,
            "processed_snapshots": [f"{stamp(self.run1)}.json",
                                    f"{stamp(self.run2)}.json"],
            "last_prices": {}, "missing_cycles": {},
            "entries": [
                {"seq": 1, "action": "OPEN", "at": self.run1.isoformat(),
                 "snapshot": f"{stamp(self.run1)}.json",
                 "pool_address": "POOL_A",
                 "base_token_address": "BASE_POOL_A",
                 "name": "POOL_A / SOL", "price": 2.0,
                 "stake_usd": 100.0, "score": 80.0, "label": "STRONG",
                 "reason": "strong_clean_verdict"},
                {"seq": 2, "action": "CLOSE", "at": self.run2.isoformat(),
                 "snapshot": f"{stamp(self.run2)}.json",
                 "pool_address": "POOL_A",
                 "base_token_address": "BASE_POOL_A",
                 "name": "POOL_A / SOL", "price": 50.0,
                 "stake_usd": 100.0, "pnl_usd": 2400.00,
                 "return_pct": 2400.0, "score": 30.0, "label": "AVOID",
                 "reason": "red_flags"},
            ],
        }
        path = self.data / "agent" / "ledger.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(ledger), encoding="utf-8")
        return path

    def test_correction_reconciles_to_the_cent(self):
        path = self._write_pre_guard_ledger()
        result = run_agent(self.data)
        self.assertEqual(result["new_entries"], [])
        corrections = result["corrections"]
        self.assertEqual(len(corrections), 1)
        fix = corrections[0]
        self.assertEqual(fix["action"], "CORRECTION")
        self.assertEqual(fix["corrects_seq"], 2)
        self.assertEqual(fix["booked_pnl_usd"], 2400.00)
        self.assertEqual(fix["settled_pnl_usd"], -99.75)
        self.assertEqual(fix["pnl_usd"], -2499.75)
        self.assertEqual(fix["price"], 0.005)
        portfolio = result["portfolio"]
        self.assertEqual(portfolio["realised_pnl_usd"], -99.75)
        self.assertEqual(portfolio["cash_usd"], 9900.25)
        self.assertEqual(portfolio["equity_usd"], 9900.25)
        closed = portfolio["closed_positions"]
        self.assertEqual(len(closed), 1)
        self.assertEqual(closed[0]["pnl_usd"], -99.75)
        self.assertEqual(closed[0]["pnl_as_booked_usd"], 2400.00)
        self.assertEqual(closed[0]["exit_price"], 0.005)
        self.assertEqual(closed[0]["printed_exit_price"], 50.0)
        self.assertTrue(closed[0]["guard_applied"])
        # The original entries stand untouched (append-only).
        stored = load_ledger(path)
        self.assertEqual(len(stored["entries"]), 3)
        self.assertEqual(stored["entries"][1]["pnl_usd"], 2400.00)
        # Idempotent: a second run appends nothing.
        again = run_agent(self.data)
        self.assertEqual(again["corrections"], [])
        self.assertEqual(again["portfolio"]["realised_pnl_usd"], -99.75)


class TestRealDataGuard(unittest.TestCase):
    """Over the REAL store + ledger: every close's effective P&L
    (booked + its corrections) equals — and so never exceeds — what
    the guard would have settled at close time."""

    @classmethod
    def setUpClass(cls):
        data = ROOT / "data"
        if not (data / "agent" / "ledger.json").is_file():
            raise unittest.SkipTest("real data dir not present")
        cls.store = VerdictStore(data / "verdicts")
        cls.price_index = load_price_index(data / "raw")
        cls.ledger = load_ledger(data / "agent" / "ledger.json")
        cls.snap_position = {s["path"].name: i
                             for i, s in enumerate(cls.store._snapshots)}
        cls.history = {}
        for position, snap in enumerate(cls.store._snapshots):
            for verdict in snap["verdicts"]:
                cls.history.setdefault(
                    verdict["pool_address"], []).append((position, verdict))

    def test_no_close_exceeds_guard_settlement(self):
        corrections = {}
        for entry in self.ledger["entries"]:
            if entry.get("action") == "CORRECTION":
                corrections[entry["corrects_seq"]] = \
                    corrections.get(entry["corrects_seq"], 0.0) \
                    + entry["pnl_usd"]
        opens = {}
        checked = 0
        for entry in self.ledger["entries"]:
            if entry.get("action") == "OPEN":
                opens[entry["pool_address"]] = entry
                continue
            if entry.get("action") != "CLOSE":
                continue
            position = self.snap_position.get(entry.get("snapshot"))
            self.assertIsNotNone(
                position,
                f"close seq {entry.get('seq')} names a snapshot "
                f"missing from the store — cannot verify")
            address = entry["pool_address"]
            verdict = next(
                (v for v in self.store._snapshots[position]["verdicts"]
                 if v["pool_address"] == address), None)
            self.assertIsNotNone(verdict)
            history = [v for j, v in self.history.get(address, [])
                       if j <= position]
            settled, _info = realisable_price(
                self.price_index, history, verdict, entry["price"])
            entry_price = opens[address]["price"]
            settled_pnl = round(
                entry["stake_usd"] * (settled - entry_price)
                / entry_price, 2)
            if entry.get("guard_applied"):
                effective = entry["pnl_usd"]
            else:
                effective = round(
                    entry["pnl_usd"] + corrections.get(entry["seq"], 0.0),
                    2)
            self.assertLessEqual(
                effective, settled_pnl + 0.005,
                f"close seq {entry.get('seq')} ({entry.get('name')}) "
                f"keeps P&L {effective} above its guard settlement "
                f"{settled_pnl}")
            self.assertGreaterEqual(
                effective, settled_pnl - 0.005,
                f"close seq {entry.get('seq')} ({entry.get('name')}) "
                f"P&L {effective} diverges from its guard settlement "
                f"{settled_pnl}")
            checked += 1
        self.assertGreater(checked, 0)

    def test_real_ledger_reconciles_to_the_cent(self):
        portfolio = derive_portfolio(self.ledger)
        stakes = round(sum(p["stake_usd"]
                           for p in portfolio["open_positions"]), 2)
        self.assertEqual(
            portfolio["equity_usd"],
            round(portfolio["cash_usd"] + stakes
                  + portfolio["unrealised_pnl_usd"], 2))


if __name__ == "__main__":
    unittest.main()
