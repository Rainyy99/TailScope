# AUDIT — Unit 1: data pipeline + verdict scoring core
Date: 2 Dec 2026. Auditor: ORYN (builder self-audit, per IDEA.md gerbang audit).
Verdict: **PASS** — 22/22 tests green, one live end-to-end run completed.

## Failure paths checked

| # | Path | How checked | Verdict |
|---|------|-------------|---------|
| 1 | `reserve_in_usd = None` (very new pool) | Synthetic pool with None reserve + real fixture data | PASS — scored as *unknown* (liquidity sub-score 30, `UNKNOWN_LIQUIDITY` flag, −5), never as $0 and never as healthy. |
| 2 | `reserve_in_usd = "0.0"` | Synthetic pool | PASS — liquidity 0, `NO_LIQUIDITY` flag (−25). Live run: 3 real pools hit exactly this path. |
| 3 | Division by zero: `unique_traders = 0` | Synthetic pools: (a) zero traders + zero volume, (b) zero traders + $100k volume | PASS — all ratios via `safe_div`; (a) → label `INSUFFICIENT_DATA`, score 0; (b) scores without raising. |
| 4 | Empty pool list | `{"data": []}` payload test | PASS — returns [], no crash. |
| 5 | Missing / malformed payload | Payload without `data`; non-JSON body | PASS — both raise a clear `FetchError`, never a silent empty result. |
| 6 | HTTP 429 rate limit | Mocked urlopen: 429-then-200, and 429-always | PASS — backs off (honours `Retry-After`, exp. 2→16s, cap 60s); succeeds after retry; on exhaustion raises `FetchError` naming the 429. 404 is NOT retried (1 attempt). |
| 7 | Network error / timeout | Mocked `URLError` | PASS — retried within budget, then `FetchError` with the cause. |
| 8 | Missing blocks in payload | `transactions: null`, `volume_usd: null`, garbage numeric strings (`"not-a-number"`) | PASS — normalised to zeros/None; scoring never raises. |
| 9 | Scoring determinism | Fixture scored twice with fixed clock | PASS — identical (address, score, label, sub-scores) tuples. All scores/sub-scores asserted within 0–100 on both fixtures. |
| 10 | Decay math | Boundary tests at 15m / 2h / 12h edges | PASS — fresh <15m, aging <2h, stale <12h, dead ≥12h; `refresh_decay` does not mutate the original verdict. |
| 11 | Two-sided verdict doctrine | Test asserts every fixture verdict has non-empty bull AND bear lists | PASS after fix — see Finding A. |
| 12 | Raw cache collisions | Two fetches in the same second | PASS — `cache_raw` suffixes instead of overwriting; verdict files likewise. |
| 13 | Live run end-to-end | `python3 -m tailscope.run --endpoint all` against the real public API | PASS — 40 unique pools scored (20 new + 20 trending, dedup by address verified: 40 unique addresses), raw payloads cached, verdicts persisted to `data/verdicts/20261202T173240Z.json`. |

## Findings

- **Finding A (fixed during audit):** the #1 live verdict (STONK / SOL, 96.92)
  had an EMPTY bear list — a clean pool produced no counter-argument, which
  breaks the "born two-sided" doctrine. Fix: when no metric argues against a
  pool, the bear case states the honest residual risk (holder concentration /
  dev-wallet behaviour — off-metric in unit 1, enrichment deferred per
  IDEA.md) instead of inventing a metric complaint. Regression test added
  (`test_every_verdict_is_two_sided`); live run repeated on final code.
- **Observation B (not a bug):** label distribution skews high (25 STRONG of
  40). Expected: `trending_pools` is pre-filtered by GeckoTerminal for
  activity, so most of its pools genuinely have broad demand. Discrimination
  shows where it should: brand-new pools with 1 trader and $0 reserve land at
  6.60 AVOID with correct flags. Threshold calibration can be revisited with
  track-record data in later units — not changed on one run's evidence.
- **Observation C:** three bottom pools share identical scores — verified
  they are distinct pool addresses (same token name launched on multiple
  DEXes) with identical 1-trader launch stats. Not a dedupe bug.

## Known limits (declared, not hidden)
- Holder concentration + dev-wallet behaviour (IDEA.md lapis 1) are NOT in
  unit 1 — they need Analyst-plan/RPC enrichment, deferred by the spec itself
  ("bukan penghalang hari pertama"). The verdict schema already carries the
  bear-case slot that will hold them.
- Liquidity *trend* is not computable from a single snapshot; it becomes
  possible once verdict history accumulates (the append-only store built
  here is what enables it).
- Public API rate limit (~30 calls/min/IP) is handled by backoff; a polling
  loop in later units must respect it.
