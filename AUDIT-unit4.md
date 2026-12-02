# AUDIT — Unit 4: paper-trading agent + public track record
Date: 3 Dec 2026. Auditor: ORYN (builder self-audit, per IDEA.md gerbang audit).
Verdict: **PASS** — 82/82 tests green (58 unit-1/2/3 + 24 new), live cycle
run end-to-end on real data, exported track record independently
reconciled to the cent.

## What was built
- `tailscope/agent.py` — stdlib-only, deterministic on recorded data.
  - **Price source (no look-ahead):** verdict dicts carry no price, so the
    agent joins each verdict to its own fetch: verdict `data_timestamp`
    → raw cache file stamp (`data/raw/<stamp>-*.json`) →
    `attributes.base_token_price_usd` (the `PoolSnapshot.base_token_price_usd`
    field of unit 1's model). A decision at snapshot T uses only T's data;
    a verdict whose fetch is not cached has no price and drives no decision.
  - **Rules (locked in code, exported in the payload, printed in the API
    README + site):** $10,000 paper start, fixed $100 stake; OPEN iff
    label STRONG **and** score ≥ 70 **and** zero red flags **and** valid
    price; one position per pool; a pool closed in a snapshot cannot
    re-open in it. CLOSE priority: red flag → verdict decay (WEAK / AVOID
    / INSUFFICIENT_DATA or score < 50) → take-profit +50% → stop-loss −30%.
  - **Ledger:** append-only `data/agent/ledger.json`; portfolio state is
    DERIVED by replaying entries (never stored as truth); writes are
    atomic (tmp + `os.replace`); snapshots are processed at most once
    (idempotent re-runs verified live: second run = 0 new actions).
- Export: `export_api` now also writes `site/api/agent.json`
  (`{summary, open_positions, closed_positions (entry/exit verdicts +
  P&L), entries, rules}`), registers it in `api.json`'s endpoint map and
  documents it in the generated README. Missing ledger → explicit empty
  record; corrupt ledger → explicit `ok:false` payload + warning, never
  a silent reset.
- Site: new **Track Record** section (stat cards: equity / realised /
  unrealised / win rate / cash; open + closed position lists, all
  rendered via `textContent` only), nav link, honest present-tense agent
  copy (the unit-3 "arrives with the live demo loop" wording is gone),
  API table row, and the **Execute on Jupiter** deep-link on the detail
  view (`https://jup.ag/swap/SOL-<base_token_address>`, built in app.js
  only — `index.html` still contains zero `https://` strings, per the
  unit-3 no-external-assets rule) with no-custody copy.

## Failure paths checked

| # | Path | How checked | Verdict |
|---|------|-------------|---------|
| 1 | Accounting math | Fixture full cycle (TP +50.00, SL −50.00, decay +10.00): realised +10.00, cash/equity $10,010.00 exactly; independent re-derivation from raw entries agrees. Live `agent.json` re-derived by a separate script: cash matches to the cent. All money rounded to cents at every step. | PASS |
| 2 | Illegal state transitions | Hand-crafted ledgers: double-OPEN and CLOSE-without-OPEN raise `LedgerError` in `derive_portfolio`; malformed entries rejected at load. | PASS |
| 3 | Missing / None / zero price | STRONG verdict with uncached fetch → no open; raw price `null` → no open; open position whose next price is null → close skipped (never divided by, never exited at an invented price), marked `price_stale`. NaN/∞ prices rejected by `_valid_price`. | PASS |
| 4 | Pool disappears from feed | Fixture: position stays open at last known price, `price_stale: true`, equity unchanged — no fake exit. | PASS |
| 5 | Duplicate snapshot processing | Live + fixture: re-running the agent over the same store appends 0 entries and leaves the ledger file byte-identical. | PASS |
| 6 | Ledger corruption | Garbage file → `LedgerError`, CLI exits 1, corrupt file left byte-for-byte untouched (asserted in test). Export degrades to explicit error payload + warning. | PASS |
| 7 | Look-ahead | Fixture: pool WEAK in snapshot 1, STRONG in snapshot 2 → the single OPEN carries snapshot 2's time and price; `price_for` unit-checked per-snapshot (1.0 vs 9.0 across two fetches). | PASS |
| 8 | Red-flag STRONG | Fixture + live: STRONG with `WASH_SIGNATURE` never opens; live run opened 23 of 25 STRONG — the 2 flagged (Warren, CatBoy: `EXTREME_PRICE_MOVE`) correctly excluded. | PASS |
| 9 | Cash exhaustion | Fixture: 150 qualifying pools, $10k/$100 → exactly 100 opens, cash $0.00, no partial positions. | PASS |
| 10 | Close-reason priority | Flagged AND pumped (+100%) position exits as `red_flags`, not `take_profit` — risk exits outrank profit exits. | PASS |
| 11 | XSS / DOM safety | Unit-3 contract preserved: no new DOM sinks (existing regex test covers the whole file); track-record + Jupiter rendering uses `createElement`/`textContent` only; `jupiterUrl` returns null for non-base58 input (node-tested, incl. `<script>` string); all 3 headless render modes still pass with the agent fetch 404ing in the stub. | PASS |
| 12 | Regression | Full suite: 82 tests OK (58 previous + 22 agent + 2 site). HTTP smoke: `/`, `api/agent.json`, `api/index.json`, `assets/app.js` all 200. | PASS |

## Discovered + fixed: unit-3 test vs unit-2 design (latent)
The fresh live snapshot rotated the pool set, and unit 3's
`test_no_orphan_detail_files` failed on a `history/` file for a rotated-out
pool. Unit 2's audited design exports history for every pool EVER scored
(the living timeline / autopsy substrate — deleting it would destroy unit
5's data). The test's invariant was written when both snapshots held the
same pools, so the conflict was invisible. Fix: the strict no-orphan rule
now applies to `verdicts/` (current verdicts — where staleness would be a
lie), and `history/` files are instead asserted self-consistent
(`ok` envelope, payload address == filename). No export behaviour changed.

## Live cycle (3 Dec 2026, real data)
```
python3 -m tailscope.run      -> 40 pools scored -> data/verdicts/20261202T174206Z.json
python3 -m tailscope.agent    -> 23 OPENs (snapshot 1's flag-free STRONG set),
                                 0 closes across snapshots 2-3 (verdicts held,
                                 moves inside TP/SL bands)
                                 cash $7,700.00 · equity $9,998.81 · unrealised -$1.19
python3 -m tailscope.export_api -> agent.json with 23 ledger entries
python3 -m tailscope.agent    -> 0 new actions (idempotent)
```
Honest read: with only ~10 minutes between the three snapshots, no exits
have triggered yet — the closed-trades record fills as snapshots
accumulate over the coming days of pipeline runs. Nothing was dressed up:
0 trades / win rate `null` is what the site shows until a close happens.

## Known limits (declared)
- Price granularity is one price per snapshot per pool (the fetch that
  produced the verdict). TP/SL therefore trigger on snapshot prices, not
  intra-snapshot ticks — stated in the rules; finer granularity would
  need a price-feed the public API plan does not provide.
- Verdicts re-scored offline (`run.py --no-fetch`) carry the re-score
  time as `data_timestamp`, so they have no cached price and the agent
  skips them — conservative by design (no price, no trade).
- Track-record section renders from `api/agent.json` only; if that file
  is missing the section shows an explicit unavailable note and the rest
  of the site is unaffected.
