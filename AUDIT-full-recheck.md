# AUDIT — Full Independent Re-Check (pre-push gate)

**Date:** 3 Dec 2026 ±04:05 WIB · **Auditor:** independent re-audit agent (read-only)
**Scope:** the final local tree at `~/workspace/longtail/` after fix round 13, before any push.
**Method:** every claim re-derived from primary evidence (raw caches, stored snapshots,
ledger, exported JSONs, the site's own JS functions evaluated in node). AUDIT-*.md claims
were NOT trusted; the code paths were read and re-executed independently.

---

## 1. Data sanity — CLEAN

- Wire = **38 verdicts** (`index.json` count field 38 = 38 rows = 38 files in
  `site/api/verdicts/`, exact set match both ways). Stored snapshot
  `20261202T205230Z.json` holds 40 pools; `_wire_select` (tailscope/api.py:55) drops 2.
- **Duplicate (base, quote) pairs in wire: none.** The snapshot's only duplicate group —
  MONKEY/SOL ×3 — resolves to exactly one wire entry.
- **MONKEY case:** exactly one `MONKEY / SOL` in the wire: pool
  `FyW3vsudQ3awjW7JkXeALrt48QGtLp6N8JgVMr8hhDEu`, reserve **$12,792.58**, score 81.24 —
  the liquid pool, and the one the agent holds. The two corpses
  (`HVyFcWZ1…` $0.9511, `9KNvzB3S…` $0.00) are excluded; **both keep their history files**,
  as the README promises.
- **Zero-reserve wire entries: none.** The exclusion is explicit code
  (`_wire_select` rule 1: `reserve == 0` excluded before dedupe), not an emergent
  side-effect of dedupe.
- **Placeholder/empty names: none anywhere** — swept the index, all 38 per-pool verdict
  files, **every entry of all 161 history files**, **every verdict in all 9 stored
  snapshots**, and the autopsy feed. No `^\[…\]` names, no empty base sides.
- **The "[invalid]" pool** (raw GeckoTerminal name `"[invalid] / SOL"`, pool
  `3wybEir6Ctk2TeKFYqvmX8jEUbn9TFh867deJ41RtWZX`, base `97QzrnmKoEDu…718rmC`): sanitized
  to **`97Qzrn… / SOL`** (truncated-mint fallback), score unchanged at 52.44, present in
  the wire and in history (2 entries, both sanitized).
- **Position resolution:** all **39 open positions** resolve to a current (wire) or
  archived (history) verdict; 0 closed positions. 161 pools in snapshots = 161 history
  files = `pools_tracked` 161, exact set equality both directions.

## 2. Math re-derivation — CLEAN

- **Scores:** rebuilt all 40 snapshots from the raw caches
  (`20261202T193307Z-new_pools.json` + `20261202T193308Z-trending_pools.json`) via
  `run.load_cached_snapshots` and re-scored through `scoring.score_pools` with `now`
  pinned to the snapshot's own `run_at` (2026-12-02T20:52:30.237609Z). **40/40 pools
  reproduce exactly** — score, label, red flags, all three sub-scores, name, reserve,
  quote mint/symbol. **Diffs: 0** (no clock-effect tolerance was even needed; the
  round-12 INFANT_PUMP expiry effect is already inside the stored snapshot).
- **Agent reconciliation (to the cent):** ledger = 39 entries, all OPEN, 0 CLOSE.
  Cash from ledger = 10,000 − 39 × $100 = **$6,100.00** = agent.json cash. Every open
  position's unrealised P&L recomputed as `stake × (last/entry − 1)` matches the stored
  value to the cent (39/39); Σ unrealised = **−$8.40** = summary. Equity =
  6,100 + 3,900 − 8.40 = **$9,991.60** = summary equity. Ledger ↔ agent.json field-exact
  (price/stake/score/label/at/name, 39/39); ledger `last_prices` = agent `last_price`
  (39/39). Realised $0.00 consistent with zero closes.
- **Autopsy:** re-derived with `tailscope.autopsy.run_autopsy(data/)` → payload
  **identical** to `site/api/autopsy.json` (count 0, pools_tracked 161, death_rules and
  thresholds equal, snapshot_at equal, no warnings). Independent manual scan of all
  exported histories for label-collapse candidates also returns empty — 0 deaths is the
  true state, not a derivation failure.

## 3. Every feature over real data — CLEAN

- Site served locally (`python3 -m http.server` on `site/`): `/`, both assets,
  `index/agent/autopsy.json`, `api/README.md`, a USDC verdict file and an archived
  history file all return **200**.
- **Outbound links, all 38 wire pools, programmatically** (the site's own
  `jupiterUrl`/`isValidPoolAddress` extracted from app.js and evaluated in node):
  every Jupiter URL is exactly `https://jup.ag/swap?sell=<pool's own quote mint>&buy=<base mint>`
  — **0 problems**. Every GeckoTerminal link matches
  `https://www.geckoterminal.com/solana/pools/<base58 pool>` — **0 problems**.
  All 38 verdicts carry `quote_token_address`; the 13 archived non-SOL pools carry
  quote mints in their latest history entries, so archived-detail links sell the right
  side too (e.g. GROKLET/SPCX → SPCX mint).
- **Formatters on real values:** `fmtPrice` never collapses a real price — Bonk/USDC
  entry 2.17025666e-06 prints `$0.00000217`; all 78 position prices (entry+last) render
  non-`$0.00`, non-`unknown`. `fmtMoney(-0.001)` = `$0.00` (no "-$0.00" artefact);
  `fmtUsd(0.9511)` = `$0.95`, `fmtUsd(0)` = `$0.00`, `fmtUsd(479084)` = `$479.1K`;
  no wire reserve > 0 renders as `$0.00`.
- **Diversity set:** top pool STONK/SOL 96.98 STRONG (7 bull / 1 bear / 0 flags, held);
  USDC pair STONK/USDC 96.68 (held, sells EPjFWdd5…); exotic quote SI/NVDAx 92.23 (held,
  sells NVDAx mint Xsc9qvGR…); micro-price Bonk/USDC (wire 87.81, position P&L −$1.22
  recomputed exactly); archived MONKEY corpses resolve via history.
- **Front numbers vs JSONs:** wire 38, open positions 39, deaths 0, pools tracked 161 —
  all agree with the source files; the cycle number derives from 9 distinct snapshot
  timestamps in the top pool's history (9 snapshot files on disk).

## 4. API contract — CLEAN

Every promise in `site/api/README.md` verified against the files on disk:
- Endpoints `api.json` / `index.json` / `verdicts/<pool>.json` / `history/<pool>.json` /
  `agent.json` / `autopsy.json` all exist; `api.json` endpoint map matches the layout.
- All 15 documented verdict fields present on all 38 wire verdicts; `sub_scores` is
  exactly `{demand_proof, liquidity, momentum_sanity}` everywhere; `bull_reasons` and
  `bear_points` non-empty on all 38 (two-sided invariant holds).
- `index.json` is best-first (scores strictly descending-sorted); history files are
  oldest-first with `count` == entry count; single-verdict envelope has **no** `count`,
  as documented; list/history envelopes carry `ok/kind/api_version/generated_at/
  snapshot_at/count`.
- `agent.json` embeds `rules`, `summary` (all documented keys), `open_positions`,
  `closed_positions`, and the full 39-entry `entries` ledger. `autopsy.json` embeds
  `death_rules` + `thresholds` identical to the code constants.
- Counts agree everywhere: index 38 = verdict files 38; autopsy `pools_tracked` 161 =
  history files 161; agent summary `open_positions` 39 = rows 39.

## 5. Suite — CLEAN

- Full suite, run independently: **186 tests, OK** (`python3 -m unittest discover -s tests`).
- Matrix mode, verbatim output:
  ```
  MATRIX pools=38 positions=39 archived=123 findings=0
  render-matrix-ok
  ```
  `/tmp/matrix-findings.json` = `[]`. (archived 123 = 161 tracked − 38 wire, consistent.)

---

## Findings

**None.** Every section re-derived clean from primary evidence.

Process note (not a product finding): an early probe in this audit used a mistyped pool
address for the "[invalid]" pool (`…Eirz6…` vs the true `…Eir6…`, inherited from the
session summary) and momentarily suggested the pool was missing from the store. Traced
to the raw cache, the correct address resolves fully (see §1). No data was ever missing.

**TOTAL findings: 0 — CRITICAL 0 · HIGH 0 · MEDIUM 0 · LOW 0 · COSMETIC 0.**
