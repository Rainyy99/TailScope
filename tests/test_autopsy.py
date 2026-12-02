"""Unit 5 tests: autopsy feed derivation + export + site wiring.

Fixture histories over synthetic verdict snapshots (same on-disk shape
as unit 1 writes) and hand-built agent ledgers (same entry shape as
unit 4 writes).  The honesty cases matter as much as the death cases:
rotation is not death, one snapshot is not a collapse, a flag present
from birth is not a drain we witnessed, and a profitable agent exit is
not a death.
"""
import json
import re
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from tailscope.agent import fresh_ledger
from tailscope.api import VerdictStore
from tailscope.autopsy import (autopsy_payload, derive_autopsies,
                               run_autopsy)
from tailscope.export_api import export_api

ROOT = Path(__file__).resolve().parent.parent
T0 = datetime(2026, 12, 3, 0, 0, tzinfo=timezone.utc)
H = timedelta(hours=1)


def make_verdict(pool, score=80.0, label="STRONG", flags=None, at=T0,
                 reserve=100_000.0, name=None, bull=None, bear=None):
    return {
        "pool_address": pool,
        "base_token_address": f"BASE_{pool}",
        "name": name or f"{pool} / SOL",
        "score": score,
        "label": label,
        "sub_scores": {"demand_proof": 50.0, "liquidity": 50.0,
                       "momentum_sanity": 50.0},
        "bull_reasons": bull if bull is not None else ["bull evidence"],
        "bear_points": bear if bear is not None else ["bear warning"],
        "red_flags": flags or [],
        "data_timestamp": at.isoformat(),
        "verdict_at": at.isoformat(),
        "pool_created_at": None,
        "reserve_in_usd": reserve,
        "age_status": "fresh",
    }


def open_entry(pool, price, at, score=90.0):
    return {"seq": 1, "action": "OPEN", "at": at.isoformat(),
            "snapshot": "s1.json", "pool_address": pool,
            "base_token_address": f"BASE_{pool}", "name": f"{pool} / SOL",
            "price": price, "stake_usd": 100.0, "score": score,
            "label": "STRONG", "reason": "strong_clean_verdict"}


def close_entry(pool, price, at, pnl, reason="stop_loss", score=20.0):
    return {"seq": 2, "action": "CLOSE", "at": at.isoformat(),
            "snapshot": "s2.json", "pool_address": pool,
            "base_token_address": f"BASE_{pool}", "name": f"{pool} / SOL",
            "price": price, "stake_usd": 100.0, "pnl_usd": pnl,
            "return_pct": round(pnl, 2), "score": score,
            "label": "AVOID", "reason": reason}


def make_ledger(entries):
    ledger = fresh_ledger()
    ledger["entries"] = entries
    return ledger


class AutopsyCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.data = Path(self.tmp.name) / "data"
        self.verdicts = self.data / "verdicts"

    def tearDown(self):
        self.tmp.cleanup()

    def snap(self, filename, verdicts, run_at):
        self.verdicts.mkdir(parents=True, exist_ok=True)
        payload = {"run_at": run_at.isoformat(), "count": len(verdicts),
                   "verdicts": verdicts}
        (self.verdicts / filename).write_text(json.dumps(payload),
                                              encoding="utf-8")

    def store(self):
        return VerdictStore(self.verdicts)

    def derive(self, ledger=None):
        return derive_autopsies(self.store(), ledger=ledger)


class TestDeathRules(AutopsyCase):
    def test_label_collapse(self):
        self.snap("s1.json", [make_verdict("POOL_A", score=85.0)], T0)
        self.snap("s2.json", [make_verdict("POOL_A", score=12.0,
                                           label="AVOID", at=T0 + H)],
                  T0 + H)
        records = self.derive(ledger=fresh_ledger())
        self.assertEqual(len(records), 1)
        rec = records[0]
        self.assertEqual(rec["died"]["trigger"], "label_collapse")
        self.assertIn("score_collapse", rec["died"]["also_triggered"])
        self.assertEqual(rec["peak_score"], 85.0)
        self.assertEqual(rec["final_score"], 12.0)
        self.assertEqual(rec["score_drop"], 73.0)
        self.assertEqual(rec["born"]["label"], "STRONG")
        self.assertEqual(rec["peak"]["bull_reasons"], ["bull evidence"])
        self.assertEqual(rec["peak"]["bear_points"], ["bear warning"])
        self.assertEqual(rec["died"]["at"], (T0 + H).isoformat())

    def test_score_collapse_only(self):
        self.snap("s1.json", [make_verdict("POOL_A", score=68.0,
                                           label="WATCH")], T0)
        self.snap("s2.json", [make_verdict("POOL_A", score=25.0,
                                           label="WEAK", at=T0 + H)],
                  T0 + H)
        records = self.derive()
        self.assertEqual(len(records), 1)
        self.assertEqual(records[0]["died"]["trigger"], "score_collapse")
        self.assertEqual(records[0]["died"]["also_triggered"], [])

    def test_liquidity_drained(self):
        self.snap("s1.json", [make_verdict("POOL_A", score=45.0,
                                           label="WATCH",
                                           reserve=50_000.0)], T0)
        self.snap("s2.json", [make_verdict("POOL_A", score=40.0,
                                           label="WATCH", reserve=0.0,
                                           flags=["NO_LIQUIDITY"],
                                           at=T0 + H)], T0 + H)
        records = self.derive()
        self.assertEqual(len(records), 1)
        self.assertEqual(records[0]["died"]["trigger"], "liquidity_drained")

    def test_reserve_collapse(self):
        self.snap("s1.json", [make_verdict("POOL_A", score=60.0,
                                           label="WATCH",
                                           reserve=200_000.0)], T0)
        self.snap("s2.json", [make_verdict("POOL_A", score=55.0,
                                           label="WATCH", reserve=50.0,
                                           at=T0 + H)], T0 + H)
        records = self.derive()
        self.assertEqual(len(records), 1)
        self.assertEqual(records[0]["died"]["trigger"], "reserve_collapse")

    def test_reserve_above_floor_is_not_death(self):
        self.snap("s1.json", [make_verdict("POOL_A", score=60.0,
                                           label="WATCH",
                                           reserve=200_000.0)], T0)
        self.snap("s2.json", [make_verdict("POOL_A", score=55.0,
                                           label="WATCH", reserve=5_000.0,
                                           at=T0 + H)], T0 + H)
        self.assertEqual(self.derive(), [])

    def test_sell_pressure_collapse(self):
        self.snap("s1.json", [make_verdict("POOL_A", score=55.0,
                                           label="WATCH")], T0)
        self.snap("s2.json", [make_verdict("POOL_A", score=35.0,
                                           label="WEAK",
                                           flags=["SELL_PRESSURE"],
                                           at=T0 + H)], T0 + H)
        records = self.derive()
        self.assertEqual(len(records), 1)
        self.assertEqual(records[0]["died"]["trigger"],
                         "sell_pressure_collapse")

    def test_sell_pressure_from_start_is_not_death(self):
        self.snap("s1.json", [make_verdict("POOL_A", score=55.0,
                                           label="WATCH",
                                           flags=["SELL_PRESSURE"])], T0)
        self.snap("s2.json", [make_verdict("POOL_A", score=35.0,
                                           label="WEAK",
                                           flags=["SELL_PRESSURE"],
                                           at=T0 + H)], T0 + H)
        self.assertEqual(self.derive(), [])

    def test_agent_loss_is_a_death(self):
        # Verdicts stay healthy — the market killed it, not the score.
        self.snap("s1.json", [make_verdict("POOL_A", score=90.0)], T0)
        self.snap("s2.json", [make_verdict("POOL_A", score=88.0,
                                           at=T0 + H)], T0 + H)
        ledger = make_ledger([
            open_entry("POOL_A", 1.0, T0),
            close_entry("POOL_A", 0.6, T0 + 2 * H, pnl=-40.0),
        ])
        records = self.derive(ledger=ledger)
        self.assertEqual(len(records), 1)
        rec = records[0]
        self.assertEqual(rec["died"]["trigger"], "agent_loss")
        self.assertEqual(rec["died"]["at"], (T0 + 2 * H).isoformat())
        self.assertEqual(rec["agent"]["status"], "closed")
        self.assertEqual(rec["agent"]["total_pnl_usd"], -40.0)
        self.assertEqual(rec["agent"]["trades"][0]["exit_reason"],
                         "stop_loss")

    def test_agent_profit_close_is_not_death(self):
        self.snap("s1.json", [make_verdict("POOL_A", score=90.0)], T0)
        self.snap("s2.json", [make_verdict("POOL_A", score=88.0,
                                           at=T0 + H)], T0 + H)
        ledger = make_ledger([
            open_entry("POOL_A", 1.0, T0),
            close_entry("POOL_A", 1.6, T0 + 2 * H, pnl=60.0,
                        reason="take_profit", score=95.0),
        ])
        self.assertEqual(self.derive(ledger=ledger), [])

    def test_agent_still_open_on_dead_pool(self):
        self.snap("s1.json", [make_verdict("POOL_A", score=90.0)], T0)
        self.snap("s2.json", [make_verdict("POOL_A", score=10.0,
                                           label="AVOID", at=T0 + H)],
                  T0 + H)
        ledger = make_ledger([open_entry("POOL_A", 1.0, T0)])
        records = self.derive(ledger=ledger)
        self.assertEqual(len(records), 1)
        self.assertEqual(records[0]["agent"]["status"], "open")
        self.assertEqual(records[0]["agent"]["entry_price"], 1.0)


class TestHonestyRules(AutopsyCase):
    def test_rotation_is_not_death(self):
        self.snap("s1.json", [make_verdict("POOL_A", score=90.0)], T0)
        self.snap("s2.json", [make_verdict("POOL_B", score=90.0,
                                           at=T0 + H)], T0 + H)
        self.assertEqual(self.derive(), [])

    def test_single_snapshot_never_dead(self):
        self.snap("s1.json", [make_verdict(
            "POOL_A", score=3.0, label="AVOID", reserve=0.0,
            flags=["NO_LIQUIDITY", "SELL_PRESSURE"])], T0)
        self.assertEqual(self.derive(), [])

    def test_flag_from_birth_is_not_a_death(self):
        self.snap("s1.json", [make_verdict(
            "POOL_A", score=5.0, label="AVOID", reserve=0.0,
            flags=["NO_LIQUIDITY"])], T0)
        self.snap("s2.json", [make_verdict(
            "POOL_A", score=4.0, label="AVOID", reserve=0.0,
            flags=["NO_LIQUIDITY"], at=T0 + H)], T0 + H)
        self.assertEqual(self.derive(), [])

    def test_save_case_blocked_by_red_flags(self):
        self.snap("s1.json", [make_verdict(
            "POOL_A", score=92.0, flags=["WASH_SIGNATURE"],
            bull=["huge volume"], bear=["RED FLAG: WASH_SIGNATURE"])], T0)
        self.snap("s2.json", [make_verdict(
            "POOL_A", score=10.0, label="AVOID",
            flags=["WASH_SIGNATURE"], at=T0 + H)], T0 + H)
        records = self.derive(ledger=fresh_ledger())
        self.assertEqual(len(records), 1)
        agent = records[0]["agent"]
        self.assertEqual(agent["status"], "never_traded")
        self.assertTrue(agent["save"])
        self.assertIn("save", agent["note"])

    def test_never_qualified(self):
        self.snap("s1.json", [make_verdict("POOL_A", score=55.0,
                                           label="WATCH")], T0)
        self.snap("s2.json", [make_verdict("POOL_A", score=20.0,
                                           label="AVOID", at=T0 + H)],
                  T0 + H)
        records = self.derive(ledger=fresh_ledger())
        self.assertEqual(len(records), 1)
        self.assertEqual(records[0]["agent"]["status"], "never_traded")
        self.assertFalse(records[0]["agent"]["save"])

    def test_empty_history_payload(self):
        payload = autopsy_payload(self.store())
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["kind"], "autopsy_feed")
        self.assertEqual(payload["count"], 0)
        self.assertEqual(payload["autopsies"], [])
        self.assertEqual(payload["pools_tracked"], 0)
        self.assertIn("note", payload)
        self.assertFalse(payload["agent_outcomes_available"])

    def test_missing_ledger_agent_unknown(self):
        self.snap("s1.json", [make_verdict("POOL_A", score=85.0)], T0)
        self.snap("s2.json", [make_verdict("POOL_A", score=12.0,
                                           label="AVOID", at=T0 + H)],
                  T0 + H)
        payload = autopsy_payload(self.store(), ledger=None)
        self.assertEqual(payload["count"], 1)
        self.assertFalse(payload["agent_outcomes_available"])
        self.assertEqual(payload["autopsies"][0]["agent"]["status"],
                         "unknown")

    def test_inconsistent_ledger_degrades_not_crashes(self):
        self.snap("s1.json", [make_verdict("POOL_A", score=85.0)], T0)
        self.snap("s2.json", [make_verdict("POOL_A", score=12.0,
                                           label="AVOID", at=T0 + H)],
                  T0 + H)
        bad = make_ledger([open_entry("POOL_A", 1.0, T0),
                           open_entry("POOL_A", 1.0, T0)])  # double OPEN
        payload = autopsy_payload(self.store(), ledger=bad)
        self.assertEqual(payload["count"], 1)
        self.assertFalse(payload["agent_outcomes_available"])
        self.assertEqual(payload["autopsies"][0]["agent"]["status"],
                         "unknown")


class TestRobustness(AutopsyCase):
    def test_corrupt_verdict_fields(self):
        bad = make_verdict("POOL_A", at=T0)
        bad["score"] = "not-a-number"
        bad["reserve_in_usd"] = "garbage"
        bad["red_flags"] = "NO_LIQUIDITY"  # not a list
        bad["label"] = "STRONG"
        self.snap("s1.json", [bad], T0)
        self.snap("s2.json", [make_verdict("POOL_A", score=10.0,
                                           label="AVOID", at=T0 + H)],
                  T0 + H)
        records = self.derive()
        self.assertEqual(len(records), 1)
        self.assertEqual(records[0]["died"]["trigger"], "label_collapse")
        self.assertIsNone(records[0]["born"]["score"])

    def test_all_garbage_scores_no_crash_no_death(self):
        v1 = make_verdict("POOL_A", at=T0)
        v1["score"] = None
        v2 = make_verdict("POOL_A", at=T0 + H)
        v2["score"] = "x"
        self.snap("s1.json", [v1], T0)
        self.snap("s2.json", [v2], T0 + H)
        self.assertEqual(self.derive(), [])

    def test_none_reserves_no_division_no_crash(self):
        self.snap("s1.json", [make_verdict("POOL_A", score=80.0,
                                           reserve=None)], T0)
        self.snap("s2.json", [make_verdict("POOL_A", score=15.0,
                                           label="AVOID", reserve=None,
                                           at=T0 + H)], T0 + H)
        records = self.derive()
        self.assertEqual(len(records), 1)
        self.assertEqual(records[0]["died"]["trigger"], "label_collapse")
        self.assertIsNone(records[0]["final"]["reserve_in_usd"])

    def test_duplicate_verdict_in_one_snapshot_deduped(self):
        # Two verdicts for one pool inside a SINGLE snapshot file: the
        # pool has one snapshot of history, so it cannot have collapsed.
        self.snap("s1.json", [make_verdict("POOL_A", score=90.0),
                              make_verdict("POOL_A", score=5.0,
                                           label="AVOID")], T0)
        self.assertEqual(self.derive(), [])

    def test_deterministic_and_one_record_per_pool(self):
        for pool in ("POOL_A", "POOL_B"):
            self.snap(f"s1-{pool}.json",
                      [make_verdict(pool, score=85.0)], T0)
        self.snap("s2.json", [make_verdict("POOL_A", score=10.0,
                                           label="AVOID", at=T0 + H),
                              make_verdict("POOL_B", score=8.0,
                                           label="AVOID", at=T0 + H)],
                  T0 + H)
        first = self.derive(ledger=fresh_ledger())
        second = self.derive(ledger=fresh_ledger())
        self.assertEqual(first, second)
        self.assertEqual(len(first), 2)
        self.assertEqual({r["pool_address"] for r in first},
                         {"POOL_A", "POOL_B"})

    def test_run_autopsy_with_corrupt_ledger_file(self):
        self.snap("s1.json", [make_verdict("POOL_A", score=85.0)], T0)
        self.snap("s2.json", [make_verdict("POOL_A", score=12.0,
                                           label="AVOID", at=T0 + H)],
                  T0 + H)
        ledger_path = self.data / "agent" / "ledger.json"
        ledger_path.parent.mkdir(parents=True)
        ledger_path.write_text("{corrupt", encoding="utf-8")
        result = run_autopsy(self.data)
        self.assertEqual(result["payload"]["count"], 1)
        self.assertTrue(any("ledger" in w for w in result["warnings"]))
        self.assertEqual(
            result["payload"]["autopsies"][0]["agent"]["status"],
            "unknown")
        # The corrupt ledger is never overwritten by the autopsy path.
        self.assertEqual(ledger_path.read_text(encoding="utf-8"),
                         "{corrupt")


class TestExportIntegration(AutopsyCase):
    def test_export_writes_autopsy_json(self):
        self.snap("s1.json", [make_verdict("POOL_A", score=85.0)], T0)
        self.snap("s2.json", [make_verdict("POOL_A", score=12.0,
                                           label="AVOID", at=T0 + H)],
                  T0 + H)
        ledger_path = self.data / "agent" / "ledger.json"
        ledger_path.parent.mkdir(parents=True)
        ledger_path.write_text(json.dumps(fresh_ledger()),
                               encoding="utf-8")
        out = Path(self.tmp.name) / "site" / "api"
        summary = export_api(self.store(), out)
        self.assertEqual(summary["autopsy_count"], 1)
        payload = json.loads((out / "autopsy.json").read_text())
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["kind"], "autopsy_feed")
        self.assertEqual(payload["count"], 1)
        self.assertTrue(payload["agent_outcomes_available"])
        self.assertEqual(payload["autopsies"][0]["agent"]["status"],
                         "never_traded")
        meta = json.loads((out / "api.json").read_text())
        self.assertEqual(meta["endpoints"]["autopsy"], "autopsy.json")
        readme = (out / "README.md").read_text()
        self.assertIn("autopsy.json", readme)
        self.assertIn("Rotation is not death", readme)

    def test_export_empty_store(self):
        out = Path(self.tmp.name) / "site" / "api"
        summary = export_api(self.store(), out)
        self.assertEqual(summary["autopsy_count"], 0)
        payload = json.loads((out / "autopsy.json").read_text())
        self.assertEqual(payload["count"], 0)
        self.assertIn("note", payload)


class TestSiteWiring(unittest.TestCase):
    def test_exported_autopsy_feed_present(self):
        api = ROOT / "site" / "api"
        payload = json.loads((api / "autopsy.json").read_text())
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["kind"], "autopsy_feed")
        self.assertIsInstance(payload["autopsies"], list)
        self.assertEqual(payload["count"], len(payload["autopsies"]))
        meta = json.loads((api / "api.json").read_text())
        self.assertEqual(meta["endpoints"]["autopsy"], "autopsy.json")

    def test_site_references_autopsy(self):
        html = (ROOT / "site" / "index.html").read_text(encoding="utf-8")
        self.assertIn('id="autopsy"', html)
        self.assertIn("api/autopsy.json", html)
        # Design2 (Ticker Tape): Google Fonts + ordinary anchor links are
        # allowed in index.html; external ASSETS (link/script/img) may
        # only ever be Google Fonts — no CDN code, no trackers.
        for tag in re.findall(r"<(?:link|script|img)\b[^>]*>", html):
            m = re.search(r'(?:href|src)="([^"]+)"', tag)
            if m and m.group(1).startswith(("http://", "https://")):
                self.assertTrue(
                    "fonts.googleapis.com" in m.group(1)
                    or "fonts.gstatic.com" in m.group(1),
                    f"external asset not from Google Fonts: {tag}")
        js = (ROOT / "site" / "assets" / "app.js").read_text(
            encoding="utf-8")
        self.assertIn("api/autopsy.json", js)
        self.assertIn("autopsy-body", js)


if __name__ == "__main__":
    unittest.main()
