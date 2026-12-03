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
## Round 13 — data sanity (pair dedupe, zero-reserve, name sanitization)

Date: 2026-12-03 (WIB). Owner's catch, again on the live wire: the
screener listed "MONKEY / SOL" three times and one verdict was
literally named "[invalid] / SOL". Round 12's matrix verified that
the site RENDERS the real exports correctly; it never asked whether
the exported data itself is sane. This round fixes the data layer
and adds the missing gate.

### Findings (verified against index.json + stored snapshots)

- **S1 — same pair, three pool contracts.** MONKEY/SOL (base
  `6K1exfT9…`, quote WSOL) appeared 3× on the 40-verdict wire:
  `FyW3vsud…` (reserve $12,792.58, score 81.24 — the real market;
  the pool the paper agent holds), `HVyFcWZ1…` (meteora-damm-v2,
  reserve $0.9511, score 19.23) and `9KNvzB3S…` (meteora-dbc,
  reserve $0.00, score 6.6). Intake deduped by pool ADDRESS only,
  so parallel pools of one pair across DEXes all listed.
- **S2 — zero-reserve pool on the wire.** The $0.00 MONKEY corpse
  above: a pool with no exit liquidity presented as a current
  verdict.
- **S3 — placeholder name passed through.** Pool `3wybEir6…`
  (pump-fun, reserve $1,618.06, score 52.44) is named
  "[invalid] / SOL" in the GeckoTerminal payload itself — the raw
  cache (`20261202T193307Z-new_pools.json`) carries the literal
  string; the payload has no `included` token table and no symbol
  field. No "invalid" string exists in `tailscope/*.py`: intake
  passed upstream's broken metadata through unsanitized into
  verdicts, history, exports and the tape. It was the ONLY
  placeholder-named pool across all stored snapshots.

### Fixes (pipeline/intake level; scoring + agent rules untouched)

- **Wire selection** (`tailscope/api.py: _wire_select`, applied in
  `VerdictStore._latest_verdicts` — the single serve-time view of
  "current" behind list/get/pool_addresses and therefore the
  export): (1) a verdict with `reserve_in_usd == 0` never enters
  the wire (None = unknown stays — unknown is not zero);
  (2) each (base_token_address, quote_token_address) pair appears
  once, highest reserve wins (unknown reserve ranks below any
  known one); verdicts whose pair cannot be keyed (a mint missing
  from old stored data) are never merged. Selection ONLY: the
  winner's stored content passes through byte-faithful (verified:
  zero field diffs vs the stored snapshot). Stored snapshots are
  never altered by selection, `history()` still returns every
  pool, and the agent — which reads snapshots directly — is
  unaffected.
- **Name sanitization** (`tailscope/models.py:
  sanitize_pair_name`, called from `PoolSnapshot.from_api_pool` —
  the earliest shared point, so verdicts, history and the tape
  inherit it): a name side that is empty or a bracketed placeholder
  (`^\[.*\]$`) is replaced by the token symbol when the payload
  carries one (the `included` token table, now wired through
  `fetch.pools_from_payload`), else the truncated mint
  (first 6 chars + "…"), else the truncated pool address. The
  ex-"[invalid]" pool is now "97Qzrn… / SOL" — identifiable and
  honest; no name is invented. Healthy names pass through
  untouched, including brackets inside a longer name; a broken
  QUOTE side gets the symmetric treatment. The rule is documented
  in the exported API README.
- **Stored-history backfill** (identity-only, same doctrine as
  round 12): the 2 stored verdict entries carrying the placeholder
  name (snapshots 19:33 + 20:52 UTC) were rewritten through the
  same `sanitize_pair_name`; a field-level diff proved only
  `name` changed (quote_symbol "SOL" was already correct).
  Scores, labels, timestamps untouched.
- **Intake proof from caches:** re-scoring the cached payloads
  through the fixed pipeline (dry run, nothing persisted) yields
  40 snapshots / 40 verdicts with zero broken names.

### Regeneration + verification

Exports regenerated with `python3 -m tailscope.export_api` (the
agent was NOT run): wire **40 → 38** verdicts; MONKEY/SOL appears
once — survivor `FyW3vsud…`, score 81.24 and reserve $12,792.58
unchanged. Both losing pools lost their `verdicts/<addr>.json`
(404, as designed) and keep `history/<addr>.json` (200) — the
archived-detail path serves them. `agent.json` is byte-identical
beyond `generated_at`; the ledger is byte-identical; all 39 open
positions resolve (the held MONKEY pool is the survivor; no
position sat on a losing pool). 161 history files exported.

### The permanent gate

`tests/test_data_sanity.py` asserts over the REAL exports:
(a) no duplicate (base, quote) pair in the index; (b) no
zero-reserve verdict in the index; (c) no empty/bracketed-
placeholder base side in any name — index, per-pool files, and
the latest entry of every history file; (d) every open position
resolves in index ∪ history. Pre-fix it failed on exactly the
three live defects; post-fix it is green, and because the
per-cycle audit re-runs the whole suite over each fresh export,
this class is now caught by the cycle, not by the owner.
Suite: 170 → **186 tests, all green** (incl. the strict matrix,
findings=0 over the regenerated exports). `node --check` clean;
smoke 200s on /, assets, API JSONs, README, winner + ex-invalid
verdict files and both loser history files.

## Round 14 — held-pool coverage + missing-pool fallback (staleness gate)

### Findings (the frozen desk)

The round-12 matrix rendered the desk correctly and the round-13
gate kept its data sane, but neither asked whether open positions
were still ALIVE in the data. They were not: at diagnosis (snapshot
2026-12-03T03:33:11Z) 38 of 57 open positions were stale and 34 were
frozen exactly at entry (`last_price_at == entry_at`, oldest from
2 Dec 17:31 UTC). Each cycle scored only the 40 discovery pools, so
a held pool that rotated out of the feeds got no fresh price and no
fresh verdict — and every close trigger needs one or the other.
Before-baseline for the fix run (site/api/agent.json at start,
after the 12:33 cycle): **60 open / 5 closed, realised −$79.80,
unrealised −$56.10, equity $9,864.10, cash $3,920.20**.

### Fixes

Pipeline level; scoring formula and the locked agent rules
untouched. (1) `tailscope/run.py` + `tailscope/fetch.py`: every
cycle re-fetches every held pool by address (multi-pool endpoint,
30-address chunks, single-pool fallback per address, total failure
= FetchError outage) and scores it into the same snapshot; held
verdicts join the wire under the existing selection. (2)
`tailscope/agent.py`: a persistent per-pool `missing_cycles`
streak; at 3 consecutive unscored cycles the position closes via
the existing verdict_decay path as INSUFFICIENT_DATA at its last
known price. Full narrative: AUDIT-design2.md "Fix round 14".

### First run under the new rules (2026-12-03 05:42 UTC)

Coverage: **60 held, 60 fetched, 45 beyond discovery, 0 not
returned**; snapshot 20261203T054245Z scored 85 pools; export
carries 83 wire verdicts, 290 history files, 27 autopsies.

| | before | after |
|---|---|---|
| open / closed | 60 / 5 | 43 / 28 |
| realised P&L | −$79.80 | +$292,785.93 ⚠ |
| unrealised P&L | −$56.10 | −$210.93 |
| equity | $9,864.10 | $302,575.00 ⚠ |
| cash | $3,920.20 | $298,485.93 ⚠ |

23 closes by real triggers on fresh verdicts — 16 `red_flags`,
7 `stop_loss`, 0 `verdict_decay`, 0 missing-pool fallback (no pool
was missing); 37 held positions repriced and still open; 6 new
opens under the locked rules. Ledger: 99 entries, 15 snapshots
processed, `missing_cycles` empty, reconciles to the cent.

⚠ The ⚠ numbers carry the MONKEY artifact documented in
AUDIT-design2.md "Fix round 14": a rugged pool (reserve
$12,792.58 → $0.0069) closed at its printed dust price for
+$293,018.45 of unrealisable paper P&L. Excluding that single
print, this run's realised is −$152.72 (desk realised −$232.52,
equity ≈ $9,556.55). The entry stands — append-only ledger, locked
rules — and the guard decision is the owner's.

### The permanent gate

`tests/test_staleness.py` asserts over the REAL exports + store:
(a) every open position's pool is in the latest snapshot's scored
set; (b) no open position is frozen at entry
(`last_price_at == entry_at`, or never marked) while its entry
predates the latest snapshot — a position opened in the latest
cycle is legitimately at entry. Pre-run it failed on the frozen
desk (both assertions, first offender Eurchest / SOL, frozen since
2026-12-02T21:33:16Z); post-run it passes, and the per-cycle audit
now trips on any recurrence. Fixture coverage for the fallback
chain and the 3-cycle close lives in `tests/test_held_coverage.py`
(11 tests). Suite: 186 → **199 tests, all green** (incl. strict
matrix findings=0 over the new exports); `node --check` clean;
smoke 200s on /, assets, all API JSONs, README, and a held pool's
verdict + history files.

## Round 15 — realisability guard (price-use layer + ledger corrections)

### The decision (owner, verbatim intent)

Combine the last-liquid price with $0: in a rug, liquidity slides
from thin to 0, so the realisable exit slides from the last liquid
price down to $0 with it. Implemented exactly as specified.

### The guard

One shared point — `tailscope/agent.py: realisable_price()` — sits
where the agent consumes a pool price for exits and for unrealised
marking. Nothing else about the desk changed: the locked OPEN/CLOSE
triggers still fire on prints, at the same priority, for the same
$100 stake; the scoring formula is untouched. The guard only
decides what a fired trigger settles at and what an open position
is marked at:

- `LIQUIDITY_FLOOR_USD = $1,000` (named constant in agent.py and in
  the exported `rules`).
- Current reserve >= floor (or reserve unknown — illiquidity
  unprovable) -> the print is honoured in full, unchanged.
- Current reserve < floor -> realisable price =
  `last_liquid_price × (current_reserve / last_liquid_reserve)`,
  where `last_liquid` is the pool's most recent snapshot (history
  searched latest-first) with reserve >= floor AND a usable cached
  price. A liquid verdict without a cached price cannot anchor a
  settlement and is skipped — the MONKEY pattern (its re-scored
  20:52 verdict repeated reserve $12,792.58 but its fetch was never
  cached; the anchor is its entry verdict, price $0.0000500293).
- No liquid snapshot in the pool's history -> realisable price $0.

Guarded closes record `guard_applied`, `printed_price`,
`settled_price`, `reserve_usd`, `last_liquid_price`,
`last_liquid_reserve_usd` on the entry; guarded marks store the
settled price plus the print in the ledger's price cache, and the
derived open position shows both. A mark of exactly 0.0 is a real
mark now (the round-14 missing-pool fallback settles at it too,
instead of falling back to the entry price).

### Ledger corrections (append-only)

`audit_close_settlements()` runs inside `run_agent` after snapshot
processing: every pre-guard CLOSE whose pool reserve AT CLOSE TIME
was below the floor gets a CORRECTION entry adjusting realised
P&L / cash by (guard-settled P&L − booked P&L), referencing the
original seq. Originals stand; the derived closed record shows
`pnl_as_booked_usd` beside the corrected `pnl_usd`, and
`printed_exit_price` beside the settled `exit_price`. Idempotent —
a corrected or already-exact close is skipped on later runs.

11 closes had been settled below the floor; 10 needed corrections
(seq 93's booked −$100.00 already equalled its settlement to the
cent). The MONKEY settlement, exactly: last liquid $0.0000500293
(reserve $12,792.58) × ($0.0069 / $12,792.58) = **$2.698e-11**,
settled P&L **−$100.00**, correction **−$293,118.45** against the
booked +$293,018.45. The other corrections: MAPLE −$964.09
(booked +$864.09 at reserve $0.0015), IDOLS −$154.27, NIO −$134.82,
ishoespeed −$102.41 (reserve exactly $0 -> settled $0), Eurchest
−$44.51, Datacat −$0.36, S-CLAUDIA −$0.01, and two small credits
where the dust print was even worse than the slide (LIANG +$0.09,
GEMINI +$0.02). Total adjustment **−$294,518.81**.

### Before / after

| | pre-guard (round-14 end) | after corrections only | after the re-run cycle |
|---|---|---|---|
| open / closed | 43 / 28 | 43 / 28 | 41 / 34 |
| realised P&L | +$292,785.93 ⚠ | −$1,732.88 | −$1,809.11 |
| unrealised P&L | −$210.93 | −$210.93 | −$296.30 |
| equity | $302,575.00 ⚠ | $8,056.19 | $7,894.59 |
| cash | $298,485.93 ⚠ | $3,967.12 | $4,090.89 |

The re-run cycle (snapshot 20261203T055112Z, 65 wire verdicts,
310 history files, 31 autopsies) traded on top of the corrected
desk: 6 closes by real triggers (none needed the guard), 4 opens,
and one open position (USSDC / SOL) now honestly marked at $0.00
under the guard. Ledger: 119 entries (99 + 10 trading + 10
corrections), reconciles to the cent.

### The permanent gate

`tests/test_realisability.py` (10 tests): fixture settlements
(liquid at print; collapsed to $0; mid-thin proportional slide,
reserve $250 -> settled $0.005 on a $2.00 last-liquid; no liquid
history -> $0, incl. ledger reload of a zero-price CLOSE), guarded
unrealised marking, the anchor-skips-unpriced-verdict case,
correction reconciliation to the cent + idempotency, and a
real-data class asserting every close's effective P&L (booked +
corrections) equals its guard settlement — it failed on the
pre-correction ledger (first offender Eurchest / SOL) and passes
now. Suite: 199 -> **209 tests, all green** (incl. strict matrix
findings=0 and the round-14 staleness gate over the new exports);
`node --check` clean; smoke 200s on /, assets, all API JSONs,
README, and the MONKEY history file (its current-verdict file is
correctly gone — the pool left the wire when its position closed;
the archived path serves it).
