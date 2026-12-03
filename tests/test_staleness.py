"""Staleness gate over the REAL exports + verdict store (fix round 14).

The owner caught the Paper Desk frozen: 38 of 57 open positions were
stale and 34 sat exactly at their entry price with
``last_price_at == entry_at`` — some since 2 Dec — because a held
pool that rotated out of the discovery feeds was never re-fetched,
never re-scored and never repriced, so no close trigger could ever
fire.  Round 14 gives every held pool per-cycle coverage and an
INSUFFICIENT_DATA fallback for pools that vanish entirely; these
assertions are the permanent tripwire over the real data:

(a) every open position's pool belongs to the LATEST snapshot's
    scored set — coverage means a held pool is re-scored every
    cycle, so an open pool missing from the newest snapshot is a
    coverage failure, not a market event;
(b) no open position is frozen at entry — ``last_price_at`` equal
    to ``entry_at`` (or never marked at all) — while its entry
    predates the latest snapshot.  A position opened IN the latest
    snapshot is legitimately at entry and is exempt.

Like test_data_sanity.py, this runs over the exports exactly as
published, so the per-cycle audit catches the class forever.
"""

import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tailscope.models import parse_iso8601

ROOT = Path(__file__).resolve().parents[1]
API_DIR = ROOT / "site" / "api"
VERDICTS_DIR = ROOT / "data" / "verdicts"


def _load(path):
    return json.loads(path.read_text(encoding="utf-8"))


def _latest_snapshot():
    """(run_at, payload) of the newest snapshot in the store."""
    best = None
    for path in sorted(VERDICTS_DIR.glob("*.json")):
        payload = _load(path)
        run_at = parse_iso8601(payload.get("run_at"))
        if run_at is None or not isinstance(payload.get("verdicts"), list):
            continue
        if best is None or run_at > best[0]:
            best = (run_at, payload)
    return best


class TestRealExportStaleness(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.agent = _load(API_DIR / "agent.json")
        snap = _latest_snapshot()
        if snap is None:
            raise AssertionError("verdict store has no readable snapshot")
        cls.snap_at, payload = snap
        cls.scored = {v["pool_address"] for v in payload["verdicts"]}

    # (a) ------------------------------------------------------------
    def test_open_positions_in_latest_scored_set(self):
        for pos in self.agent.get("open_positions", []):
            self.assertIn(
                pos["pool_address"], self.scored,
                f"open position {pos.get('name')!r} "
                f"({pos['pool_address']}) is absent from the latest "
                f"snapshot's scored set — held-pool coverage failed")

    # (b) ------------------------------------------------------------
    def test_no_position_frozen_at_entry(self):
        for pos in self.agent.get("open_positions", []):
            entry_at = parse_iso8601(pos.get("entry_at"))
            if entry_at is None or entry_at >= self.snap_at:
                continue  # opened in the latest cycle: at entry is honest
            last_at = parse_iso8601(pos.get("last_price_at"))
            frozen = last_at is None or last_at == entry_at
            self.assertFalse(
                frozen,
                f"open position {pos.get('name')!r} "
                f"({pos['pool_address']}) is frozen at its entry price: "
                f"entry_at={pos.get('entry_at')}, "
                f"last_price_at={pos.get('last_price_at')}, latest "
                f"snapshot run_at={self.snap_at.isoformat()}")


if __name__ == "__main__":
    unittest.main()
