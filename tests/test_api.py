"""Unit-2 tests: Verdict API serving layer + static export.

Fixture-based: snapshot files are written by hand into temp dirs, in the
exact shape unit 1's persist_verdicts produces.
"""

import json
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tailscope.api import VerdictStore
from tailscope.export_api import export_api

T0 = datetime(2026, 12, 2, 12, 0, 0, tzinfo=timezone.utc)


def make_verdict(address, score=50.0, label="WATCH", verdict_at=None,
                 data_timestamp=None, reserve_in_usd=1000.0,
                 base_token_address=None, quote_token_address=None):
    verdict_at = verdict_at or T0
    verdict = {
        "pool_address": address,
        "base_token_address": base_token_address or ("BASE" + address),
        "name": f"TOK{address} / SOL",
        "score": score,
        "label": label,
        "sub_scores": {"demand_proof": score, "liquidity": score,
                       "momentum_sanity": score},
        "bull_reasons": ["broad demand"],
        "bear_points": ["thin history"],
        "red_flags": [],
        "data_timestamp": (data_timestamp or verdict_at).isoformat(),
        "verdict_at": verdict_at.isoformat(),
        "pool_created_at": "2026-12-01T00:00:00+00:00",
        "reserve_in_usd": reserve_in_usd,
        "age_status": "fresh",
    }
    if quote_token_address is not None:
        verdict["quote_token_address"] = quote_token_address
    return verdict


def write_snapshot(directory: Path, name: str, verdicts, run_at=None):
    run_at = run_at or T0
    payload = {"run_at": run_at.isoformat(), "count": len(verdicts),
               "verdicts": verdicts}
    (directory / name).write_text(json.dumps(payload), encoding="utf-8")


class StoreCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()


class TestListAndLookup(StoreCase):
    def setUp(self):
        super().setUp()
        write_snapshot(self.dir, "20261202T120000Z.json", [
            make_verdict("POOL_A", score=90.0, label="STRONG"),
            make_verdict("POOL_B", score=40.0, label="WEAK"),
            make_verdict("POOL_C", score=65.0, label="WATCH"),
        ])
        self.store = VerdictStore(self.dir, now=T0)

    def test_list_all(self):
        verdicts = self.store.list_verdicts()
        self.assertEqual([v["pool_address"] for v in verdicts],
                         ["POOL_A", "POOL_B", "POOL_C"])

    def test_list_min_score_filter(self):
        verdicts = self.store.list_verdicts(min_score=50.0)
        self.assertEqual({v["pool_address"] for v in verdicts},
                         {"POOL_A", "POOL_C"})

    def test_list_label_filter(self):
        verdicts = self.store.list_verdicts(label="WEAK")
        self.assertEqual([v["pool_address"] for v in verdicts], ["POOL_B"])

    def test_list_combined_filters(self):
        verdicts = self.store.list_verdicts(min_score=50.0, label="STRONG")
        self.assertEqual([v["pool_address"] for v in verdicts], ["POOL_A"])

    def test_lookup_found(self):
        verdict = self.store.get_verdict("POOL_B")
        self.assertIsNotNone(verdict)
        self.assertEqual(verdict["score"], 40.0)
        self.assertEqual(verdict["label"], "WEAK")

    def test_lookup_unknown_returns_none(self):
        self.assertIsNone(self.store.get_verdict("POOL_NOPE"))

    def test_not_found_payload_is_explicit(self):
        payload = self.store.verdict_payload("POOL_NOPE")
        self.assertFalse(payload["ok"])
        self.assertEqual(payload["error"], "verdict_not_found")
        self.assertEqual(payload["pool_address"], "POOL_NOPE")

    def test_list_payload_envelope(self):
        payload = self.store.list_payload()
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["kind"], "verdict_list")
        self.assertEqual(payload["count"], 3)
        self.assertEqual(payload["snapshot_at"], T0.isoformat())
        self.assertFalse(payload["empty"])


class TestDedup(StoreCase):
    def test_duplicate_addresses_collapse(self):
        # Same pool arriving from new_pools AND trending in one snapshot.
        write_snapshot(self.dir, "20261202T120000Z.json", [
            make_verdict("POOL_A", score=90.0, label="STRONG"),
            make_verdict("POOL_A", score=10.0, label="AVOID"),
            make_verdict("POOL_B", score=40.0, label="WEAK"),
        ])
        store = VerdictStore(self.dir, now=T0)
        verdicts = store.list_verdicts()
        self.assertEqual(len(verdicts), 2)
        # First occurrence (best-first storage order) wins.
        self.assertEqual(store.get_verdict("POOL_A")["score"], 90.0)


class TestWireSelection(StoreCase):
    """Fix round 13: the wire is a list of markets, not pool contracts.

    Observed live on the 2026-12-02 wire: MONKEY/SOL traded on three
    pool contracts at once (reserves $12,792 / $0.95 / $0.00) and all
    three were listed.  Selection is serve-time only — stored
    snapshots and history keep every pool.
    """

    WSOL = "So11111111111111111111111111111111111111112"

    def _monkey_wire(self):
        write_snapshot(self.dir, "20261202T120000Z.json", [
            make_verdict("POOL_THIN", score=19.0, label="AVOID",
                         reserve_in_usd=0.9511,
                         base_token_address="MONKEYMINT",
                         quote_token_address=self.WSOL),
            make_verdict("POOL_REAL", score=81.0, label="STRONG",
                         reserve_in_usd=12792.58,
                         base_token_address="MONKEYMINT",
                         quote_token_address=self.WSOL),
            make_verdict("POOL_CORPSE", score=6.0, label="AVOID",
                         reserve_in_usd=0.0,
                         base_token_address="MONKEYMINT",
                         quote_token_address=self.WSOL),
            make_verdict("POOL_OTHER", score=65.0, label="WATCH"),
        ])
        return VerdictStore(self.dir, now=T0)

    def test_pair_appears_once_highest_reserve_wins(self):
        store = self._monkey_wire()
        verdicts = store.list_verdicts()
        self.assertEqual([v["pool_address"] for v in verdicts],
                         ["POOL_REAL", "POOL_OTHER"])
        self.assertEqual(store.pool_addresses(),
                         ["POOL_REAL", "POOL_OTHER"])

    def test_losers_leave_the_wire_but_keep_history(self):
        store = self._monkey_wire()
        self.assertIsNone(store.get_verdict("POOL_THIN"))
        self.assertIsNone(store.get_verdict("POOL_CORPSE"))
        self.assertEqual(len(store.history("POOL_THIN")), 1)
        self.assertEqual(len(store.history("POOL_CORPSE")), 1)

    def test_winner_content_is_byte_faithful(self):
        store = self._monkey_wire()
        winner = store.get_verdict("POOL_REAL")
        self.assertEqual(winner["score"], 81.0)
        self.assertEqual(winner["reserve_in_usd"], 12792.58)
        self.assertEqual(winner["label"], "STRONG")

    def test_zero_reserve_excluded_even_when_sole_copy(self):
        write_snapshot(self.dir, "20261202T120000Z.json", [
            make_verdict("POOL_DEAD", reserve_in_usd=0.0,
                         base_token_address="DEADMINT",
                         quote_token_address=self.WSOL),
            make_verdict("POOL_OK", score=65.0),
        ])
        store = VerdictStore(self.dir, now=T0)
        self.assertEqual([v["pool_address"] for v in store.list_verdicts()],
                         ["POOL_OK"])
        self.assertEqual(len(store.history("POOL_DEAD")), 1)

    def test_unknown_reserve_is_not_zero_and_stays(self):
        write_snapshot(self.dir, "20261202T120000Z.json", [
            make_verdict("POOL_NEW", reserve_in_usd=None,
                         base_token_address="NEWMINT",
                         quote_token_address=self.WSOL),
        ])
        store = VerdictStore(self.dir, now=T0)
        self.assertEqual([v["pool_address"] for v in store.list_verdicts()],
                         ["POOL_NEW"])

    def test_unkeyable_pair_is_never_merged(self):
        # Old stored verdicts may lack the quote mint entirely; two
        # pools sharing a base mint must NOT collapse into one.
        write_snapshot(self.dir, "20261202T120000Z.json", [
            make_verdict("POOL_A", reserve_in_usd=10.0,
                         base_token_address="SHAREDMINT"),
            make_verdict("POOL_B", reserve_in_usd=99999.0,
                         base_token_address="SHAREDMINT"),
        ])
        store = VerdictStore(self.dir, now=T0)
        self.assertEqual(len(store.list_verdicts()), 2)


class TestHistory(StoreCase):
    def setUp(self):
        super().setUp()
        t1 = T0 + timedelta(hours=1)
        write_snapshot(self.dir, "20261202T120000Z.json",
                       [make_verdict("POOL_A", score=30.0, label="WEAK",
                                     verdict_at=T0)],
                       run_at=T0)
        write_snapshot(self.dir, "20261202T130000Z.json",
                       [make_verdict("POOL_A", score=80.0, label="STRONG",
                                     verdict_at=t1),
                        make_verdict("POOL_B", score=55.0, label="WATCH",
                                     verdict_at=t1)],
                       run_at=t1)
        self.store = VerdictStore(self.dir, now=t1)

    def test_history_chronological_across_snapshots(self):
        history = self.store.history("POOL_A")
        self.assertEqual([h["score"] for h in history], [30.0, 80.0])
        self.assertEqual(history[0]["snapshot_at"], T0.isoformat())

    def test_latest_snapshot_wins_for_current_verdict(self):
        self.assertEqual(self.store.get_verdict("POOL_A")["score"], 80.0)

    def test_history_unknown_pool_is_empty(self):
        self.assertEqual(self.store.history("POOL_NOPE"), [])
        payload = self.store.history_payload("POOL_NOPE")
        self.assertFalse(payload["ok"])
        self.assertEqual(payload["error"], "verdict_not_found")

    def test_history_payload_shape(self):
        payload = self.store.history_payload("POOL_A")
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["kind"], "verdict_history")
        self.assertEqual(payload["count"], 2)


class TestEmptyAndCorruptStore(StoreCase):
    def test_missing_directory_is_empty_store(self):
        store = VerdictStore(self.dir / "does-not-exist", now=T0)
        self.assertTrue(store.is_empty)
        payload = store.list_payload()
        self.assertTrue(payload["ok"])
        self.assertTrue(payload["empty"])
        self.assertEqual(payload["count"], 0)
        self.assertEqual(payload["verdicts"], [])
        self.assertIsNone(payload["snapshot_at"])

    def test_empty_directory_is_empty_store(self):
        store = VerdictStore(self.dir, now=T0)
        self.assertTrue(store.is_empty)
        self.assertIsNone(store.get_verdict("POOL_A"))

    def test_corrupt_snapshot_skipped_not_fatal(self):
        (self.dir / "20261202T110000Z.json").write_text("{not json",
                                                        encoding="utf-8")
        write_snapshot(self.dir, "20261202T120000Z.json",
                       [make_verdict("POOL_A")])
        store = VerdictStore(self.dir, now=T0)
        self.assertFalse(store.is_empty)
        self.assertEqual(store.get_verdict("POOL_A")["pool_address"], "POOL_A")
        self.assertTrue(any("corrupt" in w for w in store.warnings))

    def test_malformed_snapshot_skipped(self):
        (self.dir / "20261202T110000Z.json").write_text(
            json.dumps({"run_at": T0.isoformat()}), encoding="utf-8")
        write_snapshot(self.dir, "20261202T120000Z.json",
                       [make_verdict("POOL_A")])
        store = VerdictStore(self.dir, now=T0)
        self.assertEqual(store.get_verdict("POOL_A")["pool_address"], "POOL_A")
        self.assertTrue(any("malformed" in w for w in store.warnings))

    def test_verdict_without_address_dropped(self):
        bad = make_verdict("POOL_A")
        del bad["pool_address"]
        write_snapshot(self.dir, "20261202T120000Z.json",
                       [bad, make_verdict("POOL_B")])
        store = VerdictStore(self.dir, now=T0)
        self.assertEqual([v["pool_address"] for v in store.list_verdicts()],
                         ["POOL_B"])


class TestFaithfulnessAndStaleness(StoreCase):
    def test_scoring_fields_byte_faithful(self):
        stored = make_verdict("POOL_A", score=42.5, label="WATCH")
        write_snapshot(self.dir, "20261202T120000Z.json", [stored])
        store = VerdictStore(self.dir, now=T0)
        served = store.get_verdict("POOL_A")
        for field in ("pool_address", "score", "label", "sub_scores",
                      "bull_reasons", "bear_points", "red_flags",
                      "data_timestamp", "verdict_at", "reserve_in_usd"):
            self.assertEqual(served[field], stored[field], field)

    def test_decay_refreshed_at_serve_time(self):
        # Verdict issued at T0 stored as "fresh"; served 13h later it must
        # read "dead" — freshness is a clock, not part of the score.
        write_snapshot(self.dir, "20261202T120000Z.json",
                       [make_verdict("POOL_A", verdict_at=T0)])
        later = T0 + timedelta(hours=13)
        store = VerdictStore(self.dir, now=later)
        served = store.get_verdict("POOL_A")
        self.assertEqual(served["age_status"], "dead")
        self.assertEqual(served["data_timestamp"], T0.isoformat())

    def test_history_entries_carry_snapshot_time(self):
        write_snapshot(self.dir, "20261202T120000Z.json",
                       [make_verdict("POOL_A")])
        store = VerdictStore(self.dir, now=T0)
        entry = store.history("POOL_A")[0]
        self.assertEqual(entry["snapshot_at"], T0.isoformat())


class TestExport(StoreCase):
    def setUp(self):
        super().setUp()
        self.verdicts_dir = self.dir / "verdicts"
        self.verdicts_dir.mkdir()
        t1 = T0 + timedelta(hours=1)
        write_snapshot(self.verdicts_dir, "20261202T120000Z.json",
                       [make_verdict("POOL_A", score=30.0, verdict_at=T0)],
                       run_at=T0)
        write_snapshot(self.verdicts_dir, "20261202T130000Z.json",
                       [make_verdict("POOL_A", score=80.0, label="STRONG",
                                     verdict_at=t1),
                        make_verdict("POOL_B", score=55.0, verdict_at=t1)],
                       run_at=t1)
        self.out = self.dir / "site" / "api"
        self.store = VerdictStore(self.verdicts_dir, now=t1)

    def test_export_writes_full_tree(self):
        summary = export_api(self.store, self.out, now=T0 + timedelta(hours=1))
        self.assertEqual(summary["verdict_count"], 2)
        self.assertEqual(summary["verdict_files"], 2)
        self.assertEqual(summary["history_files"], 2)
        for rel in ("index.json", "api.json", "README.md",
                    "verdicts/POOL_A.json", "verdicts/POOL_B.json",
                    "history/POOL_A.json", "history/POOL_B.json"):
            self.assertTrue((self.out / rel).is_file(), rel)

    def test_exported_verdict_matches_store(self):
        export_api(self.store, self.out, now=T0 + timedelta(hours=1))
        exported = json.loads(
            (self.out / "verdicts" / "POOL_A.json").read_text())
        self.assertEqual(exported["verdict"]["score"], 80.0)
        self.assertEqual(exported["verdict"]["label"], "STRONG")
        history = json.loads(
            (self.out / "history" / "POOL_A.json").read_text())
        self.assertEqual(history["count"], 2)
        index = json.loads((self.out / "index.json").read_text())
        self.assertEqual(index["count"], 2)

    def test_export_removes_stale_pool_files(self):
        export_api(self.store, self.out, now=T0 + timedelta(hours=1))
        stale = self.out / "verdicts" / "POOL_GONE.json"
        stale.write_text("{}", encoding="utf-8")
        export_api(self.store, self.out, now=T0 + timedelta(hours=2))
        self.assertFalse(stale.exists())

    def test_export_empty_store(self):
        empty_store = VerdictStore(self.dir / "nope", now=T0)
        out = self.dir / "empty-api"
        summary = export_api(empty_store, out, now=T0)
        self.assertTrue(summary["empty"])
        index = json.loads((out / "index.json").read_text())
        self.assertTrue(index["empty"])
        self.assertEqual(index["count"], 0)
        self.assertTrue((out / "README.md").is_file())
        self.assertTrue((out / "api.json").is_file())


if __name__ == "__main__":
    unittest.main()
