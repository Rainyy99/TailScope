"""Unit 1 tests: fetch parsing, failure paths, scoring, decay.

Fixtures are REAL GeckoTerminal responses captured live on 2026-12-02
(tests/fixtures/).  Run: python3 -m unittest discover -s tests -v
"""

import io
import json
import sys
import unittest
import urllib.error
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tailscope import fetch as fetch_mod
from tailscope.models import PoolSnapshot
from tailscope.scoring import decay_status, refresh_decay, score_pool, score_pools

FIXTURES = Path(__file__).resolve().parent / "fixtures"
NOW = datetime(2026, 12, 2, 18, 0, 0, tzinfo=timezone.utc)


def load_fixture(name):
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


def make_pool(**overrides):
    """A synthetic raw API pool; override any attribute/window field."""
    attrs = {
        "address": "PoolAddr1111111111111111111111111111111111",
        "name": "TEST / SOL",
        "pool_created_at": "2026-12-01T18:00:00Z",
        "reserve_in_usd": "20000.0",
        "fdv_usd": "100000.0",
        "base_token_price_usd": "0.001",
        "price_change_percentage": {"m5": "0.5", "m15": "1", "m30": "2",
                                    "h1": "3", "h6": "8", "h24": "20"},
        "transactions": {},
        "volume_usd": {},
    }
    win = {"buys": 10, "sells": 8, "buyers": 9, "sellers": 7, "unique_traders": 15}
    for w in ("m5", "m15", "m30", "h1", "h6", "h24"):
        attrs["transactions"][w] = dict(win)
        attrs["volume_usd"][w] = "3000.0"
    attrs["transactions"]["h24"] = {"buys": 900, "sells": 700, "buyers": 500,
                                    "sellers": 420, "unique_traders": 800}
    attrs["volume_usd"]["h24"] = "240000.0"
    attrs.update(overrides)
    return {"id": "solana_x", "type": "pool", "attributes": attrs,
            "relationships": {
                "base_token": {"data": {"id": "solana_TokenAddr", "type": "token"}},
                "quote_token": {"data": {"id": "solana_So11111111111111111111111111111111111111112", "type": "token"}},
                "dex": {"data": {"id": "pumpswap", "type": "dex"}}}}


def snap_of(pool, fetched_at=NOW):
    return PoolSnapshot.from_api_pool(pool, fetched_at)


class TestFixtureParsing(unittest.TestCase):
    def test_trending_fixture_parses(self):
        snaps = fetch_mod.pools_from_payload(load_fixture("trending_pools.json"), NOW, "test")
        self.assertEqual(len(snaps), 20)
        for s in snaps:
            self.assertTrue(s.pool_address)
            self.assertIn("h24", s.windows)
            self.assertGreaterEqual(s.windows["h24"].unique_traders, 0)

    def test_new_pools_fixture_parses(self):
        snaps = fetch_mod.pools_from_payload(load_fixture("new_pools.json"), NOW, "test")
        self.assertEqual(len(snaps), 20)

    def test_empty_pool_list_is_valid(self):
        self.assertEqual(fetch_mod.pools_from_payload({"data": []}, NOW, "test"), [])

    def test_missing_data_field_raises(self):
        with self.assertRaises(fetch_mod.FetchError):
            fetch_mod.pools_from_payload({"nope": 1}, NOW, "test")

    def test_garbage_numbers_do_not_crash(self):
        pool = make_pool(reserve_in_usd="not-a-number", fdv_usd=None)
        s = snap_of(pool)
        self.assertIsNone(s.reserve_in_usd)
        v = score_pool(s, now=NOW)
        self.assertIn("UNKNOWN_LIQUIDITY", v.red_flags)


class TestEdgeCases(unittest.TestCase):
    def test_none_reserve(self):
        pool = make_pool(reserve_in_usd=None)
        v = score_pool(snap_of(pool), now=NOW)
        self.assertEqual(v.sub_scores["liquidity"], 30.0)  # unknown, not zero
        self.assertIn("UNKNOWN_LIQUIDITY", v.red_flags)
        self.assertIsNone(v.reserve_in_usd)

    def test_zero_reserve_flagged(self):
        pool = make_pool(reserve_in_usd="0.0")
        v = score_pool(snap_of(pool), now=NOW)
        self.assertEqual(v.sub_scores["liquidity"], 0.0)
        self.assertIn("NO_LIQUIDITY", v.red_flags)

    def test_zero_unique_traders_no_div_zero(self):
        pool = make_pool()
        pool["attributes"]["transactions"]["h24"] = {
            "buys": 0, "sells": 0, "buyers": 0, "sellers": 0, "unique_traders": 0}
        pool["attributes"]["volume_usd"]["h24"] = "0"
        v = score_pool(snap_of(pool), now=NOW)
        self.assertEqual(v.label, "INSUFFICIENT_DATA")
        self.assertEqual(v.score, 0.0)

    def test_volume_with_zero_traders_no_div_zero(self):
        pool = make_pool()
        pool["attributes"]["transactions"]["h24"] = {
            "buys": 5, "sells": 5, "buyers": 0, "sellers": 0, "unique_traders": 0}
        pool["attributes"]["volume_usd"]["h24"] = "100000"
        v = score_pool(snap_of(pool), now=NOW)  # must not raise
        self.assertTrue(0.0 <= v.score <= 100.0)

    def test_wash_signature_flag(self):
        pool = make_pool()
        pool["attributes"]["transactions"]["h24"] = {
            "buys": 40, "sells": 30, "buyers": 20, "sellers": 15, "unique_traders": 30}
        pool["attributes"]["volume_usd"]["h24"] = "900000"
        v = score_pool(snap_of(pool), now=NOW)
        self.assertIn("WASH_SIGNATURE", v.red_flags)

    def test_sell_pressure_flag(self):
        pool = make_pool()
        pool["attributes"]["transactions"]["h24"] = {
            "buys": 50, "sells": 300, "buyers": 40, "sellers": 120, "unique_traders": 150}
        v = score_pool(snap_of(pool), now=NOW)
        self.assertIn("SELL_PRESSURE", v.red_flags)

    def test_every_verdict_is_two_sided(self):
        for name in ("trending_pools.json", "new_pools.json"):
            snaps = fetch_mod.pools_from_payload(load_fixture(name), NOW, "test")
            for v in score_pools(snaps, now=NOW):
                self.assertTrue(v.bull_reasons, v)
                self.assertTrue(v.bear_points, v)

    def test_missing_transactions_block(self):
        pool = make_pool()
        pool["attributes"]["transactions"] = None
        pool["attributes"]["volume_usd"] = None
        v = score_pool(snap_of(pool), now=NOW)  # must not raise
        self.assertEqual(v.label, "INSUFFICIENT_DATA")


class TestDeterminism(unittest.TestCase):
    def test_fixture_scoring_deterministic(self):
        payload = load_fixture("trending_pools.json")
        snaps = fetch_mod.pools_from_payload(payload, NOW, "test")
        first = [(v.pool_address, v.score, v.label, v.sub_scores)
                 for v in score_pools(snaps, now=NOW)]
        second = [(v.pool_address, v.score, v.label, v.sub_scores)
                  for v in score_pools(snaps, now=NOW)]
        self.assertEqual(first, second)

    def test_scores_within_bounds(self):
        for name in ("trending_pools.json", "new_pools.json"):
            snaps = fetch_mod.pools_from_payload(load_fixture(name), NOW, "test")
            for v in score_pools(snaps, now=NOW):
                self.assertTrue(0.0 <= v.score <= 100.0, v)
                for sub in v.sub_scores.values():
                    self.assertTrue(0.0 <= sub <= 100.0, v)


class TestDecay(unittest.TestCase):
    def test_transitions(self):
        t0 = NOW
        self.assertEqual(decay_status(t0, t0 + timedelta(minutes=5)), "fresh")
        self.assertEqual(decay_status(t0, t0 + timedelta(minutes=15)), "aging")
        self.assertEqual(decay_status(t0, t0 + timedelta(hours=1, minutes=59)), "aging")
        self.assertEqual(decay_status(t0, t0 + timedelta(hours=2)), "stale")
        self.assertEqual(decay_status(t0, t0 + timedelta(hours=11, minutes=59)), "stale")
        self.assertEqual(decay_status(t0, t0 + timedelta(hours=12)), "dead")
        self.assertEqual(decay_status(t0, t0 + timedelta(days=3)), "dead")

    def test_refresh_decay_on_verdict(self):
        v = score_pool(snap_of(make_pool()), now=NOW)
        self.assertEqual(v.age_status, "fresh")
        later = refresh_decay(v, NOW + timedelta(hours=13))
        self.assertEqual(later.age_status, "dead")
        self.assertEqual(v.age_status, "fresh")  # original not mutated


class FakeResponse:
    def __init__(self, body):
        self._body = body.encode()
    def read(self):
        return self._body
    def __enter__(self):
        return self
    def __exit__(self, *a):
        return False


class TestFetchFailures(unittest.TestCase):
    def test_429_retries_then_succeeds(self):
        err = urllib.error.HTTPError("u", 429, "rate", {"Retry-After": "0"}, None)
        calls = {"n": 0}
        def opener(req, timeout=None):
            calls["n"] += 1
            if calls["n"] == 1:
                raise err
            return FakeResponse('{"data": []}')
        with mock.patch("urllib.request.urlopen", side_effect=opener):
            out = fetch_mod.fetch_json("https://example.invalid/x",
                                       sleep=lambda s: None)
        self.assertEqual(out, {"data": []})
        self.assertEqual(calls["n"], 2)

    def test_429_exhaustion_raises_clear_error(self):
        err = urllib.error.HTTPError("u", 429, "rate", {}, None)
        with mock.patch("urllib.request.urlopen", side_effect=err):
            with self.assertRaises(fetch_mod.FetchError) as ctx:
                fetch_mod.fetch_json("https://example.invalid/x", max_retries=2,
                                     sleep=lambda s: None)
        self.assertIn("429", str(ctx.exception))

    def test_network_error_raises_fetch_error(self):
        with mock.patch("urllib.request.urlopen",
                        side_effect=urllib.error.URLError("boom")):
            with self.assertRaises(fetch_mod.FetchError):
                fetch_mod.fetch_json("https://example.invalid/x", max_retries=1,
                                     sleep=lambda s: None)

    def test_404_not_retried(self):
        err = urllib.error.HTTPError("u", 404, "nf", {}, None)
        calls = {"n": 0}
        def opener(req, timeout=None):
            calls["n"] += 1
            raise err
        with mock.patch("urllib.request.urlopen", side_effect=opener):
            with self.assertRaises(fetch_mod.FetchError):
                fetch_mod.fetch_json("https://example.invalid/x",
                                     sleep=lambda s: None)
        self.assertEqual(calls["n"], 1)

    def test_malformed_json_raises(self):
        with mock.patch("urllib.request.urlopen",
                        return_value=FakeResponse("not json{")):
            with self.assertRaises(fetch_mod.FetchError):
                fetch_mod.fetch_json("https://example.invalid/x",
                                     sleep=lambda s: None)


class TestQuoteCarriage(unittest.TestCase):
    """Fix round 12: the Verdict must carry the pool's quote side
    from the snapshot — GeckoTerminal provides the quote mint and
    PoolSnapshot parses it, but the Verdict used to drop it, leaving
    every export quote-blind (the USDC-pair Jupiter bug)."""

    USDC = "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v"
    WSOL = "So11111111111111111111111111111111111111112"

    def test_usdc_quote_carried(self):
        pool = make_pool(name="TEST / USDC")
        pool["relationships"]["quote_token"] = {
            "data": {"id": f"solana_{self.USDC}", "type": "token"}}
        v = score_pool(snap_of(pool), now=NOW)
        self.assertEqual(v.quote_token_address, self.USDC)
        self.assertEqual(v.quote_symbol, "USDC")
        self.assertEqual(v.to_dict()["quote_token_address"], self.USDC)

    def test_sol_quote_carried(self):
        v = score_pool(snap_of(make_pool()), now=NOW)
        self.assertEqual(v.quote_token_address, self.WSOL)
        self.assertEqual(v.quote_symbol, "SOL")

    def test_unseparated_name_yields_no_symbol(self):
        pool = make_pool(name="NoSeparator")
        v = score_pool(snap_of(pool), now=NOW)
        self.assertIsNone(v.quote_symbol)
        # The mint is carried regardless — only the symbol is derived
        # from the name.
        self.assertEqual(v.quote_token_address, self.WSOL)


class TestNameSanitization(unittest.TestCase):
    """Fix round 13: GeckoTerminal emits "[invalid] / SOL" for tokens
    with broken metadata (observed live, pool 3wybEir6…, 2026-12-02)
    and intake used to pass it through verbatim.  The fallback is the
    payload's symbol when carried, else the truncated mint — never an
    invented label.  make_pool's base mint is "TokenAddr"."""

    def test_placeholder_base_falls_back_to_truncated_mint(self):
        snap = snap_of(make_pool(name="[invalid] / SOL"))
        self.assertEqual(snap.name, "TokenA… / SOL")

    def test_scored_verdict_inherits_sanitized_name(self):
        v = score_pool(snap_of(make_pool(name="[invalid] / SOL")), now=NOW)
        self.assertEqual(v.name, "TokenA… / SOL")
        # The quote side was healthy and survives as the symbol.
        self.assertEqual(v.quote_symbol, "SOL")

    def test_unknown_placeholder_and_empty_name(self):
        self.assertEqual(snap_of(make_pool(name="[unknown]")).name,
                         "TokenA…")
        self.assertEqual(snap_of(make_pool(name="")).name, "TokenA…")
        self.assertEqual(snap_of(make_pool(name="  / SOL")).name,
                         "TokenA… / SOL")

    def test_healthy_names_pass_through_untouched(self):
        self.assertEqual(snap_of(make_pool(name="TEST / SOL")).name,
                         "TEST / SOL")
        # Brackets inside a longer name are not a placeholder.
        self.assertEqual(snap_of(make_pool(name="T[EST] / SOL")).name,
                         "T[EST] / SOL")

    def test_placeholder_quote_side_falls_back_to_quote_mint(self):
        snap = snap_of(make_pool(name="TEST / [invalid]"))
        self.assertEqual(snap.name, "TEST / So1111…")

    def test_payload_symbol_wins_over_truncated_mint(self):
        payload = {
            "data": [make_pool(name="[invalid] / SOL")],
            "included": [{
                "type": "token", "id": "solana_TokenAddr",
                "attributes": {"symbol": "REALTOK", "name": "Real Token"},
            }],
        }
        snaps = fetch_mod.pools_from_payload(payload, NOW, "test")
        self.assertEqual(snaps[0].name, "REALTOK / SOL")


if __name__ == "__main__":
    unittest.main()
