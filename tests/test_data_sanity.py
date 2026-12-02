"""Data-sanity gate over the REAL static exports (fix round 13).

The round-12 matrix verified that the site RENDERS the real exports
correctly; it never asked whether the exported DATA is sane.  The
owner caught what that missed on the live wire: the same pair listed
three times (two of them corpse pools) and a verdict literally named
"[invalid] / SOL" — upstream placeholder metadata passed through
unsanitized.

These assertions run over site/api/ exactly as exported, so the
per-cycle audit (which re-runs the suite after every data refresh)
catches this class forever:

(a) the index carries no duplicate (base_token, quote_token) pair;
(b) no index verdict has reserve_in_usd == 0;
(c) no verdict name — index, per-pool files, or the latest entry of
    any history file — has an empty or bracketed-placeholder base
    side;
(d) every open paper position resolves to a current verdict (index)
    or an archived one (a history file).
"""

import json
import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

API_DIR = Path(__file__).resolve().parents[1] / "site" / "api"

_PLACEHOLDER_NAME = re.compile(r"^\[.*\]\s*/")


def _load(path):
    return json.loads(path.read_text(encoding="utf-8"))


def _base_side(name):
    name = name or ""
    return name.rsplit(" / ", 1)[0] if " / " in name else name


def _assert_name_sane(testcase, name, where):
    testcase.assertFalse(
        _PLACEHOLDER_NAME.match(name or ""),
        f"{where}: placeholder pair name {name!r}")
    testcase.assertTrue(
        _base_side(name).strip()
        and not re.match(r"^\[.*\]$", _base_side(name).strip()),
        f"{where}: empty/placeholder base side in name {name!r}")


class TestRealExportSanity(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.index = _load(API_DIR / "index.json")
        cls.verdicts = cls.index["verdicts"]
        cls.agent = _load(API_DIR / "agent.json")

    # (a) ------------------------------------------------------------
    def test_no_duplicate_pairs_on_the_wire(self):
        seen = {}
        for v in self.verdicts:
            base, quote = v.get("base_token_address"), \
                v.get("quote_token_address")
            if not (base and quote):
                continue  # unkeyable verdicts are never merged
            key = (base, quote)
            self.assertNotIn(
                key, seen,
                f"pair {v.get('name')!r} listed twice: pools "
                f"{seen.get(key)} and {v.get('pool_address')}")
            seen[key] = v.get("pool_address")

    # (b) ------------------------------------------------------------
    def test_no_zero_reserve_on_the_wire(self):
        for v in self.verdicts:
            reserve = v.get("reserve_in_usd")
            self.assertFalse(
                isinstance(reserve, (int, float)) and reserve == 0,
                f"zero-reserve pool on the wire: {v.get('name')!r} "
                f"({v.get('pool_address')})")

    # (c) ------------------------------------------------------------
    def test_no_placeholder_names_anywhere(self):
        for v in self.verdicts:
            _assert_name_sane(self, v.get("name"),
                              f"index pool {v.get('pool_address')}")
        for path in sorted((API_DIR / "verdicts").glob("*.json")):
            payload = _load(path)
            _assert_name_sane(self, payload["verdict"].get("name"),
                              f"verdict file {path.name}")
        for path in sorted((API_DIR / "history").glob("*.json")):
            payload = _load(path)
            entries = payload.get("history") or []
            self.assertTrue(entries, f"empty history file {path.name}")
            _assert_name_sane(self, entries[-1].get("name"),
                              f"latest history entry {path.name}")

    # (d) ------------------------------------------------------------
    def test_open_positions_resolve(self):
        on_wire = {v["pool_address"] for v in self.verdicts}
        archived = {p.stem for p in (API_DIR / "history").glob("*.json")}
        for pos in self.agent.get("open_positions", []):
            address = pos["pool_address"]
            self.assertTrue(
                address in on_wire or address in archived,
                f"open position {pos.get('name')!r} ({address}) "
                "resolves to neither a current nor an archived verdict")


if __name__ == "__main__":
    unittest.main()
