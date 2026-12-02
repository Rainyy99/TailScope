# AUDIT — Unit 3: two-sided verdict display (static site UI)
Date: 3 Dec 2026. Auditor: ORYN (builder self-audit, per IDEA.md gerbang audit).
Verdict: **PASS** — 58/58 tests green (47 unit-1/2 + 11 unit-3), live HTTP
smoke over the real exported tree, headless render test in 3 modes.

## What was built
- `site/index.html` — single-page static site, NO build step, NO framework,
  NO external assets (verified: no http(s) references in HTML/CSS). Sections:
  hero with the locked IDEA.md pitch line, screener, "How it works"
  (pipeline → verdict → agent → API), Verdict API section summarising
  `site/api/README.md`.
- `site/assets/style.css` — dark trading-tool theme; per-label colour system
  (STRONG green / WATCH amber / WEAK orange / AVOID red / INSUFFICIENT_DATA
  grey), per-decay colours, bull-green vs bear-red two-sided panels.
- `site/assets/app.js` — vanilla JS, relative paths only. Screener renders
  all 40 verdicts from `api/index.json` (name, Demand Score + bar, label,
  decay status, top red flag + count), sortable (score ↓/↑, name, newest
  pool), filterable by label with counts, and a visible
  "Data as of <snapshot_at>" freshness line. Detail view (hash route
  `#/pool/<address>`) fetches `api/verdicts/<addr>.json` +
  `api/history/<addr>.json` and renders the signature TWO-SIDED panel
  (bull evidence vs bear case, side by side), sub-score bars, full red-flag
  list (humanised text + raw code), a decay track (fresh → aging → stale →
  dead, current stage lit), and the history timeline (score, label, delta vs
  previous verdict, flag counts, newest first).
- Honesty of copy: the agent is described as product design ("by design …
  the agent's public track record arrives with the live demo loop") — unit 4
  is NOT claimed as live. The API section states the static JSON is live and
  free, x402 paid tier roadmap-only and not implemented (same wording as
  the unit-2 README).

## Design decisions (declared)
- **Decay status is recomputed in the browser** from `verdict_at` using
  unit 1's exact thresholds (`DECAY_FRESH_S` 15m / `AGING` 2h / `STALE`
  12h, mirrored as `DECAY_*_MS`). The `age_status` stored in the export is
  a snapshot-time value; trusting it would let a day-old export claim
  "fresh" forever — the living-verdict doctrine forbids that. A snapshot
  older than 12h also turns the freshness line amber with an explicit
  "this snapshot is stale" note.
- **Hash routing** (`#/`, `#/pool/<addr>`) so one static file serves both
  views on GitHub Pages / Cloudflare Pages with no rewrite rules; the
  `#how` / `#api` nav anchors keep working from either view.

## Failure paths checked

| # | Path | How checked | Verdict |
|---|------|-------------|---------|
| 1 | XSS via attacker-controlled pool name / reasons | Fixture verdict (`tests/fixtures/xss-verdict.json`) whose name is `<script>alert('xss')</script><img src=x onerror=…>` and whose bull/bear strings carry markup, rendered through the REAL app.js under a DOM stub (`tests/render_test.js xss`): the name and reasons appear as inert text nodes and **no SCRIPT or IMG element is ever created**. Structural guarantee: app.js contains no `.innerHTML` / `.outerHTML` / `insertAdjacentHTML` / `document.write` usage (regex-asserted in tests); every API string reaches the page only via `textContent` / `createTextNode`. `escapeHtml` helper additionally unit-tested on the fixture as defence in depth. | PASS |
| 2 | Malicious / invalid pool address in URL | Render test navigates to `#/pool/<script>alert(1)</script>`: rejected by the base58 shape check (`isValidPoolAddress`, same 32–44 char rule family as unit 2's filename guard) before any fetch; clean "Pool not found" state, no element created. | PASS |
| 3 | Missing verdict file (404) | Live server smoke: `GET /api/verdicts/POOLNOPE.json` → HTTP 404; render test navigates to a well-formed but unknown address → fetch 404 maps to the explicit "Pool not found — no verdict file exists for this pool" state (distinct copy from the invalid-address case). | PASS |
| 4 | Missing history file | Detail fetch treats history as an enhancement: its failure resolves to `null` and the verdict still renders, with a "no history file could be loaded yet" note in the timeline section instead of a broken page. | PASS (code path; verdict render proven in render test) |
| 5 | Empty index / empty store | Render test mode `empty`: explicit empty payload → "No verdicts published yet" status box, empty grid, freshness line reads "No snapshot has been published yet." Filter with zero matches shows its own "No verdicts match this filter" state. | PASS |
| 6 | Malformed JSON (index) | Render test mode `badindex`: `res.json()` rejects → boot catch shows "Could not load verdicts" error box with the serve-over-HTTP hint; page chrome (hero, how-it-works, API sections) still renders — never a blank page. Malformed detail payloads (`ok !== true` / missing `verdict`) map to the not-found state. | PASS |
| 7 | Stale snapshot labelling | Freshness line always shows snapshot time + age; >12h adds amber styling + explicit stale wording; every card/detail decay pill is computed live, so an old export honestly reads `dead`. | PASS |
| 8 | Tree integrity | Smoke tests: all 40 index verdicts have matching `verdicts/<addr>.json` + `history/<addr>.json` (envelope ok, address + score agree with index), no orphan per-pool files, every local href/src in index.html resolves to a real file under `site/`, `node --check` clean on app.js. | PASS |
| 9 | Serving end-to-end | `python3 -m http.server` in `site/`: `/`, assets, `api/index.json`, a verdict + history file, `api/api.json` all HTTP 200 with real bytes; bogus verdict 404. Relative paths only → works on GitHub Pages / Cloudflare Pages project subpaths too. | PASS |
| 10 | Decay math parity with the engine | Node test asserts client `decayStatus` at 1/14/15/119/120/719/720/5000 minutes equals `tailscope/scoring.py` boundaries (fresh <15m, aging <2h, stale <12h, dead ≥12h); null/garbage `verdict_at` → `dead`, never a crash or a false "fresh". | PASS |
| 11 | Null reserve in detail | `fmtUsd(null)` → "unknown" (never "$0" / NaN); fixture verdict carries `reserve_in_usd: null` and renders through the full detail path in the render test. Unknown red-flag codes fall back to a prettified label instead of breaking. | PASS |
| 12 | Regression | Full suite re-run: 47 pre-existing unit-1/2 tests still pass alongside the 11 new unit-3 tests (58 total). | PASS |

## Preview (exact commands)
```
cd ~/workspace/longtail/site && python3 -m http.server 8000
# open http://127.0.0.1:8000/            (screener)
# open http://127.0.0.1:8000/#/pool/zxTpi4BtaWX3mgdAPoezkMD1hxx8CdeCfrqXMWvSCLX   (detail, STONK / SOL)
```
Opening `index.html` via `file://` will fail the fetch (browsers block it);
the error box says so and points here. That is expected, not a bug.

## Known limits (declared, not hidden)
- No headless browser exists on this VM, so the render proof uses a
  minimal DOM stub that executes the real app.js code paths (boot,
  routing, card + detail builders) rather than a screenshot. Visual
  polish (spacing/colour on a real screen) still needs Musa's end-to-end
  click-through before submission, per the IDEA.md quality standard.
- The screener renders the full snapshot (~40 cards) without pagination —
  fine at this scale, same declared limit as unit 2.
- History timeline shows score/label/delta per snapshot; with only 2
  snapshots in the current store most pools show 1–2 entries. It grows
  automatically as the pipeline re-runs.
- The Jupiter "Execute" deep-link button belongs to the agent layer
  (unit 4) and is intentionally absent here.
