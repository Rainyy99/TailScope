"""Fix round 14 tests: held-pool coverage + missing-pool fallback.

Two halves:

- The fetch layer (tailscope.fetch.fetch_pools_by_addresses) must
  return every held pool GeckoTerminal still serves, name the ones
  it does not, fall back from the multi-pool endpoint to per-address
  fetches, and treat a total failure as an outage (FetchError), not
  as "all pools missing".
- The agent (tailscope.agent) must count consecutive snapshots in
  which a held pool was not scored at all and, at 3, close the
  position through the existing verdict_decay path — label
  INSUFFICIENT_DATA, at the last known price.  A scored-but-priceless
  verdict is NOT an absence and resets the streak.
"""
import json
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tailscope import fetch as fetch_mod
from tailscope.agent import run_agent
from tailscope.fetch import FetchError
from tailscope.run import held_pool_addresses

T0 = datetime(2026, 12, 3, 0, 0, tzinfo=timezone.utc)


def stamp(dt):
    return dt.strftime("%Y%m%dT%H%M%SZ")


# ---------------------------------------------------------------------------
# Fetch-layer fixtures
# ---------------------------------------------------------------------------

def pool_dict(address, price="1.25"):
    return {
        "id": f"solana_{address}", "type": "pool",
        "attributes": {
            "address": address, "name": f"{address} / SOL",
            "base_token_price_usd": price, "reserve_in_usd": "5000",
            "transactions": {}, "volume_usd": {},
            "price_change_percentage": {},
        },
        "relationships": {},
    }


class FakeTransport:
    """fetch_json stand-in routing by URL shape."""

    def __init__(self, served, multi_fails=False, single_fails=()):
        self.served = set(served)
        self.multi_fails = multi_fails
        self.single_fails = set(single_fails)

    def __call__(self, url, timeout=30.0):
        if "/multi/" in url:
            if self.multi_fails:
                raise FetchError("multi endpoint down (fixture)")
            chunk = url.rsplit("/multi/", 1)[1].split(",")
            return {"data": [pool_dict(a) for a in chunk
                             if a in self.served]}
        address = url.rsplit("/", 1)[1]
        if address in self.single_fails or address not in self.served:
            raise FetchError(f"pool {address} gone (fixture)")
        return {"data": pool_dict(address)}


class TestHeldFetch(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.raw = Path(self.tmp.name) / "raw"
        self._real = fetch_mod.fetch_json

    def tearDown(self):
        fetch_mod.fetch_json = self._real
        self.tmp.cleanup()

    def fetch(self, addresses, transport):
        fetch_mod.fetch_json = transport
        return fetch_mod.fetch_pools_by_addresses(addresses,
                                                  raw_dir=self.raw)

    def test_multi_returns_all_served(self):
        snaps, missing = self.fetch(
            ["A", "B", "C"], FakeTransport(["A", "B", "C"]))
        self.assertEqual({s.pool_address for s in snaps}, {"A", "B", "C"})
        self.assertEqual(missing, [])

    def test_unserved_pool_is_named_missing(self):
        snaps, missing = self.fetch(
            ["A", "B", "C"], FakeTransport(["A", "C"]))
        self.assertEqual({s.pool_address for s in snaps}, {"A", "C"})
        self.assertEqual(missing, ["B"])

    def test_chunk_failure_falls_back_to_singles(self):
        snaps, missing = self.fetch(
            ["A", "B"], FakeTransport(["A", "B"], multi_fails=True))
        self.assertEqual({s.pool_address for s in snaps}, {"A", "B"})
        self.assertEqual(missing, [])

    def test_single_failure_after_fallback_is_missing(self):
        snaps, missing = self.fetch(
            ["A", "B"], FakeTransport(["A", "B"], multi_fails=True,
                                      single_fails={"B"}))
        self.assertEqual({s.pool_address for s in snaps}, {"A"})
        self.assertEqual(missing, ["B"])

    def test_total_failure_is_an_outage_not_missing(self):
        with self.assertRaises(FetchError):
            self.fetch(["A", "B"], FakeTransport([], multi_fails=True))

    def test_cache_is_price_index_compatible(self):
        snaps, _ = self.fetch(["A"], FakeTransport(["A"]))
        files = sorted(self.raw.glob("*-held_pools*.json"))
        self.assertEqual(len(files), 1)
        # The agent's price index keys on the filename stamp; the held
        # verdict's data_timestamp is the batch fetch time — they must
        # agree or held positions could never be repriced.
        self.assertTrue(
            files[0].name.startswith(stamp(snaps[0].fetched_at)))


class TestHeldPoolAddresses(unittest.TestCase):
    def test_no_ledger_no_held_pools(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(held_pool_addresses(Path(tmp)), [])

    def test_open_positions_define_the_held_set(self):
        from tailscope import agent as agent_mod
        with tempfile.TemporaryDirectory() as tmp:
            data = Path(tmp)
            ledger = agent_mod.fresh_ledger()
            ledger["entries"] = [{
                "seq": 1, "action": "OPEN", "at": T0.isoformat(),
                "snapshot": "s1.json", "pool_address": "POOL_A",
                "base_token_address": "BASE", "name": "A / SOL",
                "price": 1.0, "stake_usd": 100.0, "score": 90.0,
                "label": "STRONG", "reason": "strong_clean_verdict",
            }]
            path = data / "agent" / "ledger.json"
            agent_mod.save_ledger(path, ledger)
            self.assertEqual(held_pool_addresses(data), ["POOL_A"])


# ---------------------------------------------------------------------------
# Agent fallback fixtures
# ---------------------------------------------------------------------------

def make_verdict(pool, score=80.0, label="STRONG", flags=None, data_ts=T0):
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
        "reserve_in_usd": 100_000.0,
        "age_status": "fresh",
    }


class FallbackCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.data = Path(self.tmp.name) / "data"
        self.verdicts = self.data / "verdicts"
        self.raw = self.data / "raw"
        self.verdicts.mkdir(parents=True)
        self.raw.mkdir(parents=True)
        self.hour = 0

    def tearDown(self):
        self.tmp.cleanup()

    def snap(self, verdicts, prices=None):
        """Append one snapshot one hour after the previous one.

        Each verdict's data_timestamp is set to this snapshot's fetch
        time — the invariant the real pipeline maintains (a verdict's
        price lives in the raw cache of its own fetch)."""
        fetch_at = T0 + timedelta(hours=self.hour)
        run_at = fetch_at + timedelta(minutes=1)
        self.hour += 1
        for v in verdicts:
            v["data_timestamp"] = fetch_at.isoformat()
            v["verdict_at"] = fetch_at.isoformat()
        payload = {"run_at": run_at.isoformat(),
                   "count": len(verdicts), "verdicts": verdicts}
        (self.verdicts / f"{stamp(run_at)}.json").write_text(
            json.dumps(payload), encoding="utf-8")
        if prices is not None:
            data = [{
                "id": f"solana_{a}", "type": "pool",
                "attributes": {"address": a, "name": f"{a} / SOL",
                               "base_token_price_usd":
                                   None if p is None else str(p)},
                "relationships": {},
            } for a, p in prices.items()]
            (self.raw / f"{stamp(fetch_at)}-new_pools.json").write_text(
                json.dumps({"data": data}), encoding="utf-8")
        return fetch_at

    def go(self):
        return run_agent(self.data)


class TestMissingFallback(FallbackCase):
    def test_third_consecutive_absence_closes_insufficient_data(self):
        self.snap([make_verdict("POOL_A", score=90.0)], {"POOL_A": 2.0})
        # Repriced once (+20%, holds): last known price becomes 2.4.
        self.snap([make_verdict("POOL_A", score=85.0)], {"POOL_A": 2.4})
        self.snap([])                       # absence 1
        result = self.go()
        self.assertEqual(len(result["portfolio"]["open_positions"]), 1)
        self.assertEqual(result["ledger"]["missing_cycles"],
                         {"POOL_A": 1})
        self.snap([])                       # absence 2
        result = self.go()
        self.assertEqual(len(result["portfolio"]["open_positions"]), 1)
        self.assertEqual(result["ledger"]["missing_cycles"],
                         {"POOL_A": 2})
        self.snap([])                       # absence 3 -> fallback close
        result = self.go()
        portfolio = result["portfolio"]
        self.assertEqual(portfolio["open_positions"], [])
        self.assertEqual(len(portfolio["closed_positions"]), 1)
        closed = portfolio["closed_positions"][0]
        self.assertEqual(closed["exit_reason"], "verdict_decay")
        self.assertEqual(closed["exit_label"], "INSUFFICIENT_DATA")
        self.assertEqual(closed["exit_price"], 2.4)
        self.assertEqual(closed["pnl_usd"], 20.00)
        self.assertEqual(portfolio["cash_usd"], 10020.00)
        self.assertEqual(portfolio["realised_pnl_usd"], 20.00)
        self.assertEqual(result["ledger"]["missing_cycles"], {})

    def test_reappearance_resets_the_streak(self):
        self.snap([make_verdict("POOL_A", score=90.0)], {"POOL_A": 1.0})
        self.snap([])                       # absence 1
        self.snap([])                       # absence 2
        self.snap([make_verdict("POOL_A", score=80.0)],
                  {"POOL_A": 1.0})          # scored again: streak broken
        self.snap([])                       # absence 1 (new streak)
        self.snap([])                       # absence 2
        result = self.go()
        self.assertEqual(len(result["portfolio"]["open_positions"]), 1)
        self.assertEqual(result["ledger"]["missing_cycles"],
                         {"POOL_A": 2})
        self.snap([])                       # absence 3 -> close at entry
        result = self.go()
        closed = result["portfolio"]["closed_positions"]
        self.assertEqual(len(closed), 1)
        self.assertEqual(closed[0]["exit_label"], "INSUFFICIENT_DATA")
        self.assertEqual(closed[0]["pnl_usd"], 0.00)

    def test_scored_but_priceless_is_not_an_absence(self):
        self.snap([make_verdict("POOL_A", score=90.0)], {"POOL_A": 1.0})
        self.snap([])                       # absence 1
        self.snap([])                       # absence 2
        # Verdict present (even a collapsed one) but price null: the
        # pool WAS scored — no close at an invented price, and the
        # absence streak resets.
        self.snap([make_verdict("POOL_A", score=10.0, label="AVOID")],
                  {"POOL_A": None})
        self.snap([])                       # absence 1 (new streak)
        self.snap([])                       # absence 2
        result = self.go()
        self.assertEqual([e["action"] for e in result["ledger"]["entries"]],
                         ["OPEN"])
        pos = result["portfolio"]["open_positions"][0]
        self.assertTrue(pos["price_stale"])
        self.assertEqual(result["ledger"]["missing_cycles"],
                         {"POOL_A": 2})


if __name__ == "__main__":
    unittest.main()
