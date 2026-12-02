# AUDIT — Real-Data Matrix (Fix Round 12)

Date: 2026-12-03 (WIB). Auditor pass requested by the owner after the
round-10 full-site audit proved fixture-blind: it verified the site
against synthetic fixtures and missed a defect class that only the
real wire carries — non-SOL quote pairs.

## Method

`tests/render_test.js` gained a `matrix` mode: the DOM-stub harness
boots the real `site/assets/app.js` with a fetch stub that serves the
REAL static exports from `site/api/` off disk. One run renders:

- the front page (tape, dateline, index box) from the real payloads;
- the screener over all **40** verdicts in `index.json`;
- the detail view + self-execute link + agent order slip for every
  one of the 40 current pools;
- the track record over all **39** open paper positions;
- the archived (rotated-out) detail path for all **121** history-only
  pools, including their order slips;
- the autopsy feed (currently an honest empty feed).

Per render it cross-checks, against ground truth read from the same
exports (plus the raw GeckoTerminal caches in `data/raw/`): rendered
text anomalies (`NaN` / `undefined` / `[object …` / `Invalid Date`),
price renders vs the app's own formatter, Jupiter link sell/buy mints
vs the pool's real quote/base mints, order-slip stance + JSON ticket
vs `agentStance`, decay stage vs `decayStatus(verdict_at)`, bull/bear
+ sub-score presence, timeline counts vs the history files, and card
presence/name/score for every screener row.

Pre-fix run: **24 findings — all one defect class** (below). The
matrix is now a permanent strict test (`MATRIX_STRICT=1`, wired into
`tests/test_site.py`): any future finding fails the suite.

## Finding M1 — self-execute links are quote-blind (20 pools)

Every "I'll execute it myself" link sold wrapped SOL, whatever the
pool is actually quoted in. On a USDC-quoted pool that pre-fills the
wrong swap side — the owner caught it on STONK/USDC ("pair USDC ga
kebaca"). Affected pools, confirmed pool-by-pool against the raw
GeckoTerminal caches:

- **On the current wire (7):** STONK/USDC, Bonk/USDC, TRUMP/USDC
  (quote: USDC `EPjFWdd5…TDt1v`), SI/NVDAx (quote: NVDAx
  `Xsc9qvGR…9qEh`), BUFFETT/BRK.Bx, Warren/BRK.Bx (quote: BRK.Bx
  `Xs6B6zaw…45x`), HOLDCO/PUMP (quote: PUMP `pumpCmXq…Dfn`).
- **Rotated out, via the archived detail (13):** master/USDC,
  GROKLET/SPCX, Groklet/SPCX, Sprout/SPCX, Maker/SPCX, Groky/SPCX,
  MAPLE/SPCX ×2 pools, TIT/PUMP, BABY/TRX ×2 pools, RedSling/GROKAMI,
  SHIRT/NVDAx.

Root cause is a pipeline gap, not a link bug: GeckoTerminal DOES
provide the quote mint and `PoolSnapshot` already captures it
(`models.py: quote_token_address`), but the `Verdict` object drops
it, so no export ever carried it and `jupiterUrl()` had nothing to
sell but WSOL. The same gap made the reveal copy lie by omission —
it printed "a SOL → this token swap" for every pool.

**Fix (round 12):** `Verdict` gains `quote_token_address` +
`quote_symbol` (derived from the pair name's quote side);
`score_pool` populates both from the snapshot. Stored history was
backfilled from the raw caches (coverage 161/161 pools — see
AUDIT-design2.md round 12) and the exports regenerated, so current
AND archived details carry the fields. `jupiterUrl(base, quote)`
sells the pool's actual quote mint, falling back to WSOL only when
no quote mint is on file (old data). The reveal copy names the real
quote symbol.

## Checked and CLEAN on real data

- **Prices.** `fmtPrice` is already adaptive (3 significant figures
  below a cent) and is used at every price render site. All 39 open
  positions × entry/last price (78 values), every slip "held" block
  and every track-record row were checked: zero render as `$0.00`,
  zero as `unknown`. Bonk's 2.17e-06 prints `$0.00000217`. The
  owner's "$0.00" class does not reproduce in the current source —
  it is now pinned by the strict matrix so it cannot regress.
- **Text integrity.** No `NaN`, `undefined`, `[object …]` or
  `Invalid Date` in any of the 161 detail renders, 40 screener
  cards, the track record, the front, or the autopsy empty state.
- **Stance & decay.** Every order slip's stamp and JSON ticket match
  `agentStance` on the real agent payload (open / qualifies /
  refused, incl. the CatBoy STRONG-with-red-flag veto); every
  timeline footer's decay stage matches `decayStatus` recomputed
  from `verdict_at`; every timeline count matches its history file.
- **Sections.** Bull case, bear case, sub-scores (all three values),
  red-flag boxes and history timelines render for all 161 pools;
  no missing evidence, no data gaps in `sub_scores`.
- **Screener / track / front / autopsy.** 40/40 cards with correct
  names, scores and links; 39/39 open positions listed with their
  real formatted prices; the tape prints the real top verdict
  (STONK/SOL 96.98); the index box prints the real equity
  ($9,991.60); the empty autopsy feed renders its honest empty
  state.

## Regeneration note (transparency)

Exports were regenerated two ways: stored history was backfilled
from the raw caches (identity fields only — no score, label or
timestamp in any stored snapshot was altered), and the current wire
was re-scored from the cached 19:33 UTC payloads through the fixed
pipeline (`run --no-fetch`), which is what any scheduled cycle does.
That re-score refreshed `verdict_at` on all 40 pools and changed
exactly three scores, each by precisely the 15-point INFANT_PUMP
penalty expiring on schedule: BORK/SOL 45.73 → 60.73, wind/SOL
42.76 → 57.76, MONKEY/SOL 4.23 → 19.23 (all three pools were
created minutes before the 19:33 fetch and had aged past the infant
window by the re-score). No other score or label moved. The paper
agent was NOT run: `agent.json` is byte-identical to the pre-fix
export except `generated_at`, and the ledger is untouched.

## Latent same-class risk, fixed in the same round

`fmtUsd` (the detail header's reserve figure) rounded any sub-cent
value to `$0.00` with `toFixed(2)`. No current pool sits in the
danger band (the smallest non-zero reserve on the wire is $0.9511,
and the one $0.00 reserve is a genuinely empty NO_LIQUIDITY pool,
where the figure is accurate) — but it is exactly the micro-price
defect class, one small pool away from lying. `fmtUsd` now uses the
same significant-figure form as `fmtPrice` for 0 < value < $0.01;
exactly-zero still prints `$0.00`, and ≥ $0.01 rendering is
unchanged.
