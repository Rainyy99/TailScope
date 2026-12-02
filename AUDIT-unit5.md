# AUDIT — Unit 5: autopsy feed (the living verdict's third moment)
Date: 3 Dec 2026. Auditor: ORYN (builder self-audit, per IDEA.md gerbang audit).
Verdict: **PASS** — 110/110 tests green (82 unit-1/2/3/4 + 28 new), live
derivation run on the real accumulated data, zero manufactured deaths.

## What was built
- `tailscope/autopsy.py` — stdlib-only, PURE derivation: the feed is
  computed only from the append-only verdict snapshots
  (`data/verdicts/`) and the agent ledger. No external calls, no
  re-scoring — stored verdicts are quoted verbatim (born / peak bull+bear
  / final state), exactly the unit-2 faithfulness rule.
- **Death definition (locked in code, exported in the payload as
  `death_rules` + `thresholds`, documented in the API README):** a pool
  is dead when a rule fires on its OWN history —
  `agent_loss` (agent closed a position at a loss) >
  `liquidity_drained` (NO_LIQUIDITY flag *appeared*; reserve $0) >
  `label_collapse` (label fell to AVOID/INSUFFICIENT_DATA after the pool
  had been alive: earlier score ≥ 30 or STRONG/WATCH/WEAK) >
  `score_collapse` (≥ 40 points off peak, ending < 30) >
  `reserve_collapse` (peak ≥ $1,000 → ≤ $100 and ≤ 5% of peak) >
  `sell_pressure_collapse` (SELL_PRESSURE *appeared* as label fell to
  WEAK/AVOID). `died.at` is the FIRST firing moment; every other rule
  that ever fires is listed in `also_triggered` — one record per pool.
- **Agent outcome per record:** closed trades with P&L (from the derived
  portfolio, never stored numbers), still-open position, or
  *never traded — and why*: a STRONG verdict vetoed by red flags that
  later proved right is recorded as a **save**; a qualified-but-untraded
  pool gets an honestly hedged note (price/cash unknown from the record);
  a corrupt/unavailable ledger degrades the outcome to `unknown`, never
  a guess, and never blocks the verdict-derived feed.
- Export: `export_api` now also writes `site/api/autopsy.json`,
  registers `autopsy` in `api.json`'s endpoint map, documents the feed
  (incl. both honesty rules) in the generated README, and reports
  `autopsy_count` in the export summary.
- Site: **Autopsy** nav link + section (lede states the evidence rule),
  API table row, and an app.js renderer that fetches `api/autopsy.json`
  and renders each record via `createElement`/`textContent` only —
  name link, peak → final scores, born/died lines, the peak verdict's
  bull/bear panels (reusing the unit-3 `sidePanel`), and the agent
  outcome line. Empty feed → explicit "No autopsies yet" box carrying
  the payload's own note; fetch failure → unavailable box, rest of the
  site unaffected (same degradation pattern as units 3/4).

## Failure paths checked

| # | Path | How checked | Verdict |
|---|------|-------------|---------|
| 1 | Missing history | Empty store → payload `count 0`, `autopsies []`, explicit `note`, `pools_tracked 0`; empty-store export writes the same. | PASS |
| 2 | Single-snapshot pools | Fixture: one verdict, AVOID 3.0, NO_LIQUIDITY + SELL_PRESSURE, reserve $0 → NOT dead. Every verdict rule requires a prior verdict (a collapse needs a "before"). Live data agrees: 40 single-verdict pools, none listed. | PASS |
| 3 | Rotation ≠ death | Fixture: STRONG pool present in snapshot 1, absent in snapshot 2 → not listed. Live: pools that rotated out between the 4 snapshots are absent from the feed. | PASS |
| 4 | Born-dead pools (flag from birth) | Fixture + LIVE: IDOLS / SOL (×2 pools) and ishoespeed / SOL sit at score 6.6 AVOID with NO_LIQUIDITY in *both* their verdicts — the flag never "appeared" and they were never alive, so they are correctly NOT autopsies; the drain predates our records and we do not claim it. | PASS |
| 5 | Corrupt entries | Fixture: score `"not-a-number"`, reserve `"garbage"`, `red_flags` as a bare string → derivation does not raise; label collapse still proves via the label path; `born.score` is honestly `null`. All-garbage scores → no peak, no death, no crash. Corrupt snapshot *files* remain the store's job (skipped + warned, unit 2). | PASS |
| 6 | Duplicate deaths | Derivation is a pure function keyed by pool: two runs over the same store produce byte-equal records (asserted), one record per pool even when several rules fire (extras go to `also_triggered`). A snapshot file containing the same pool twice is deduped to one verdict (store convention) and cannot fake a collapse. | PASS |
| 7 | Division guards in collapse math | There is NO division in the module: the reserve ratio is `final * 20 <= peak` (multiplication), score drop is a subtraction, every score/reserve passes a finite-number guard (`_num` rejects bools, NaN, ±inf, garbage). All-`None` reserves fixture runs clean. | PASS |
| 8 | Agent-outcome honesty | Profit close (+$60 TP) is NOT a death; loss close is, timestamped at the exit. Corrupt ledger file → `run_autopsy` warns, outcomes `unknown`, corrupt file left byte-for-byte untouched (asserted). Inconsistent ledger (double-OPEN) → `derive_portfolio`'s LedgerError is caught, outcomes unavailable, feed still derived. | PASS |
| 9 | XSS / DOM safety | Unit-3 contract preserved: the autopsy renderer uses only `createElement`/`textContent` (the whole-file regex test still passes); pool names/details from the payload are never assigned to a DOM sink; all 3 headless render modes still pass with the autopsy fetch 404ing in the stub. | PASS |
| 10 | Regression | Full suite: 110 tests OK (82 previous + 26 autopsy + 2 site wiring). HTTP smoke: `/`, `api/autopsy.json`, `api/api.json`, `api/agent.json`, `api/index.json`, `assets/app.js` all 200. | PASS |

## Live derivation (3 Dec 2026, real accumulated data)
```
python3 -m tailscope.run        -> 40 pools scored -> data/verdicts/20261202T174723Z.json (4th snapshot)
python3 -m tailscope.agent      -> 1 new OPEN (MAPLE / SOL); 24 open / 0 closed; equity $9,992.36
python3 -m tailscope.export_api -> 40 verdicts, 80 history files, 24 ledger entries, 0 autopsies
python3 -m tailscope.autopsy    -> 0 death(s) derived from 80 tracked pool(s)
```
**Honest read: zero.** The accumulated history spans 4 snapshots over
~16 minutes (17:31–17:47 UTC); verdicts barely moved, no position has
closed, no label collapsed from alive, no liquidity drained in a latest
state. An independent scan (not using autopsy.py) confirms it: the only
pools matching naive "AVOID + NO_LIQUIDITY" criteria are the born-dead
ones in row 4, which the rules deliberately exclude. The feed therefore
ships with its explicit empty state — `count: 0` plus the note that
rotation is not death — and fills as the pipeline accumulates history
over the coming days. Nothing was manufactured to make the demo look
busier; a Solana long-tail pool that was STRONG yesterday and is drained
tomorrow will appear here with its peak bull/bear record attached.

## Known limits (declared)
- Death evidence is bounded by snapshot cadence: a pool that collapses
  AND vanishes between two snapshots leaves no latest state, so it is
  (correctly, per the honesty rules) unknown, not dead. Denser pipeline
  runs shrink this blind spot; the rule itself does not bend.
- `agent_loss` needs a parseable exit timestamp in the ledger; a loss
  close without one cannot be timestamped and does not fire (the trade
  still shows in the record's agent block if another rule fires).
- The autopsy section renders from `api/autopsy.json` only; if that
  file is missing the section shows an explicit unavailable note and
  the rest of the site is unaffected.
