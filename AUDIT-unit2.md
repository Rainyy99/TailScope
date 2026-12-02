# AUDIT — Unit 2: Verdict API (JSON serving layer + static export)
Date: 2 Dec 2026. Auditor: ORYN (builder self-audit, per IDEA.md gerbang audit).
Verdict: **PASS** — 47/47 tests green (22 unit-1 + 25 unit-2), one real export
run completed on the live unit-1 data.

## What was built
- `tailscope/api.py` — `VerdictStore` over `data/verdicts/*.json`:
  `list_verdicts` (min-score / label filters), `get_verdict` by pool
  address, `history` across all snapshots, plus envelope payload builders
  (`list_payload` / `verdict_payload` / `history_payload` /
  `not_found_payload`).
- `tailscope/export_api.py` — `python3 -m tailscope.export_api` writes the
  static tree judges consume: `site/api/index.json`,
  `site/api/verdicts/<pool_address>.json`,
  `site/api/history/<pool_address>.json`, `site/api/api.json` metadata and
  `site/api/README.md` (fields, CoinGecko/GeckoTerminal source, free during
  judging, x402 = roadmap only, NOT implemented). No paywall anywhere.

## Failure paths checked

| # | Path | How checked | Verdict |
|---|------|-------------|---------|
| 1 | Missing snapshot directory | Store pointed at nonexistent dir | PASS — explicit empty payload (`ok: true, empty: true, count: 0, snapshot_at: null`), never a crash. |
| 2 | Empty snapshot directory | Store over empty temp dir | PASS — same explicit empty behaviour; lookups return None / not-found payload. |
| 3 | Corrupt snapshot file (invalid JSON) | Hand-written `{not json` file beside a valid snapshot | PASS — file skipped, named in `store.warnings`, valid snapshot still served. |
| 4 | Malformed snapshot (no `verdicts` list) | JSON payload without the key | PASS — skipped with a "malformed" warning; serving continues. |
| 5 | Verdict without `pool_address` inside a snapshot | Fixture with the key deleted | PASS — entry dropped with a counted warning; other verdicts served. |
| 6 | Unknown pool address | Lookup + payload for `POOL_NOPE` | PASS — `get_verdict` → None; payload is explicit `{"ok": false, "error": "verdict_not_found", ...}`. History behaves the same. |
| 7 | Duplicate pool addresses (new + trending in one snapshot) | Fixture with the same address twice at different scores | PASS — one entry served; first occurrence (best-first storage order) wins. Real export: 40 served / 40 unique addresses. |
| 8 | Re-scoring drift | Field-by-field diff of all 40 exported verdicts vs the stored snapshot | PASS — zero diffs on every field except `age_status` (see #9). Scores/labels/reasons/flags are the stored output verbatim; the API never calls the scorer. |
| 9 | Stale data presentation | Verdict issued at T0 served at T0+13h | PASS — `age_status` refreshes fresh→dead via unit 1's own `decay_status` (decay is a clock, not a re-score); every payload carries `data_timestamp`, `verdict_at`, `snapshot_at`, `generated_at`. |
| 10 | History correctness | Two hand-written snapshots 1h apart + real data | PASS — chronological across snapshots, each entry stamped with its `snapshot_at`; on live data the top pool (STONK / SOL) correctly shows 2 history entries from the two unit-1 runs. |
| 11 | Stale exported files | Planted `verdicts/POOL_GONE.json`, re-exported | PASS — export rebuilds per-pool dirs cleanly; files for pools no longer in the latest snapshot are removed and cannot masquerade as current. |
| 12 | Unsafe filename in address | `_SAFE_FILENAME` guard in export | PASS — non-base58-shaped addresses are skipped for per-pool files with a warning (they remain in `index.json`); no path traversal possible. |
| 13 | Empty-store export | Export run against a missing store | PASS — writes a valid tree: explicit empty `index.json`, `api.json` with `empty: true`, README; no verdict/history files. |
| 14 | Real export end-to-end | `python3 -m tailscope.export_api` on live unit-1 data | PASS — 83 files: 40 verdict + 40 history + index + api.json + README. Index count 40, snapshot_at 2026-12-02T17:32:40Z. Sample: `site/api/verdicts/zxTpi4BtaWX3mgdAPoezkMD1hxx8CdeCfrqXMWvSCLX.json` — STONK / SOL, score 96.92, label STRONG. |

## Design decisions (declared)
- **`age_status` is refreshed at serve time; everything else is verbatim.**
  A verdict stored as "fresh" yesterday must not claim "fresh" today —
  freshness is the decay clock doing its job (IDEA.md living-verdict
  doctrine), computed by unit 1's `decay_status`, not a re-score.
- **Snapshots are ordered by the `run_at` recorded inside each file**, not
  by filename, so suffixed filenames from same-second runs cannot invert
  history.
- **No HTTP server in the deliverable.** The static tree IS the API for
  GitHub Pages / Cloudflare Pages hosting (IDEA.md hosting rule); the
  `VerdictStore` class is the dynamic form if a server is ever needed.

## Known limits (declared, not hidden)
- Filters are min-score and label only (per unit scope); no pagination —
  the full Solana snapshot is ~40 verdicts, so index.json stays small.
- History grows one file per pool per export rebuild; fine at this scale,
  and the append-only store remains the source of truth.
