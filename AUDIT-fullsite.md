# TailScope — Full-Site Audit (AUDIT ONLY, no files changed)

Date: 2026-12-03 · Scope: `site/` (index.html, assets/app.js, assets/style.css,
api/ exports), checked against `tailscope/` (agent.py, scoring.py, autopsy.py,
fetch.py, api.py, export_api.py) and the live exported data.
Method: source read of all 1,478 lines of app.js + index.html + style.css;
programmatic probes over the real exports (index/agent/autopsy/api JSON,
all 40 verdict + 161 history files); the app's own exported helpers run in
Node against the real payloads and adversarial inputs.
Baseline: test suite passes 149/149 — none of the findings below are covered
by it.

Severity counts: **CRITICAL 0 · HIGH 0 · MEDIUM 4 · LOW 4 · COSMETIC 2**
(+ 1 observation)

---

> **RESOLVED — fix round 10 (2026-12-03):** all findings F1–F10 below are FIXED and annotated inline; see AUDIT-design2.md, "Fix round 10 — full-audit fixes", for the per-finding mapping. Suite after fixes: 158 tests green, `node --check` clean, local serve smoke all 200.

## Findings

### F1 — MEDIUM — Track-record pool links dead-end for rotated-out pools

**Status: FIXED — fix round 10 (see AUDIT-design2.md).**
19 of the 39 open paper positions are for pools **not in the current
snapshot** (probe: TEST/SOL, TOYS/SOL, MAPLE/SOL, NIO/SOL, IDOLS/SOL, MM/SOL,
…). Verdict files exist only for the 40 current-snapshot pools, so every
`poolLink()` in the Track Record (`#/pool/<addr>`) for those 19 lands on
"Pool not found — No verdict file exists for this pool". The same will apply
to every future Autopsy item (autopsied pools are by definition out of the
snapshot). The position/pool is real and has a full history file — only the
verdict file is missing.
Evidence: `site/assets/app.js` `poolLink()` + `renderDetail()` 404 branch;
probe over `site/api/agent.json` vs `site/api/index.json` (19/39 mismatch).
Fix: on the detail route, fall back to the history file (+ agent position)
when the verdict file 404s, or render non-snapshot pools unlinked with a
"rotated out of the current snapshot" note.

### F2 — MEDIUM — A malformed pool hash aborts the entire app boot

**Status: FIXED — fix round 10 (see AUDIT-design2.md).**
`route()` calls `renderDetail(decodeURIComponent(m[1]))` unguarded
(app.js, route). A hash like `#/pool/%E0%A4%A` makes `decodeURIComponent`
throw `URIError`. `route()` is invoked at boot **before** the `safeInit`
blocks that start the index/agent/autopsy fetches, so the exception aborts
`initApp` entirely: no data ever loads, the screener is stuck on "Loading
the latest snapshot…", the front tape/edition never print. A single mangled
shared link bricks the whole site for that visitor, not just the detail view.
Fix: wrap the decode in try/catch and treat a malformed encoding as an
invalid address (the existing "Pool not found" path).

### F3 — MEDIUM — API docs promise a JSON error body the static API cannot serve

**Status: FIXED — fix round 10 (see AUDIT-design2.md).**
`site/api/README.md` (and the docstring in `tailscope/export_api.py`) state:
"An unknown pool address yields `{"ok": false, "error": "verdict_not_found",
...}`." That body is produced only by the dynamic path in
`tailscope/api.py:244`. The deployed API is the static export: an unknown
`api/verdicts/<addr>.json` returns the static host's HTTP 404 (an HTML error
page on GitHub Pages), not the documented JSON. The Verdict API is a headline
feature ("for other agents"); consumers following the README will be misled.
Fix: correct the README to document HTTP 404 for unknown pools (or ship a
catch-all error file where the host supports it).

### F4 — MEDIUM — Front page carries no staleness signal if the cycle stalls

**Status: FIXED — fix round 10 (see AUDIT-design2.md).**
If no new snapshot is published for a day, the front still prints
"WIRE OPEN · CYCLE NN" (dateline), the tape label "AS PRINTED THIS CYCLE",
and the tagline "printed fresh every cycle", with the old top verdict on the
tape. The only staleness warning in the product is the screener's freshness
line (app view only), and it fires only after 12 h (`DECAY_STALE_MS`).
Decay pills inside the app do age honestly, but a judge landing on the front
sees a "live wire" over arbitrarily old data.
Evidence: `renderFreshness()` is bound to `#freshness-line` in the screener;
no equivalent element/logic exists in `#view-front`.
Fix: add a snapshot-age note to the front (e.g. extend the dateline) driven
by `index.snapshot_at`, or mark the tape/edition stale the same way.

### F5 — LOW — Detail view has a fetch race on rapid pool-to-pool navigation

**Status: FIXED — fix round 10 (see AUDIT-design2.md).**
`renderDetail()` fires verdict/history/agent fetches with no generation
guard. Clicking pool A then quickly pool B can let A's slower chain resolve
last and overwrite B's detail. The rendered header names the pool from the
payload itself, so the page is self-identifying, but it can show pool A's
verdict under pool B's URL.
Fix: capture a per-call token/address and drop stale resolutions before
`buildDetail()`.

### F6 — LOW — Order-slip instruction overstates exit timing and simplifies the decay exit

**Status: FIXED — fix round 10 (see AUDIT-design2.md).**
The slip's INSTRUCTION says the agent will exit "immediately if a red flag
appears or the verdict decays below 50" (`orderInstruction()`). In
`tailscope/agent.py` exits are evaluated only when a cycle runs (~2 h), from
snapshot data — never immediately — and the decay exit is "label WEAK /
AVOID / INSUFFICIENT_DATA **or** score < 50", not score-only. The slip's own
QUEUED status line is honest about cycle timing; the instruction sentence is
not.
Fix: reword to "at the next cycle, if a red flag has appeared or the verdict
has decayed (WEAK / AVOID / INSUFFICIENT_DATA or score below 50)".

### F7 — LOW — Track-record lede omits two of the agent's four open gates

**Status: FIXED — fix round 10 (see AUDIT-design2.md).**
The `#track` band lede (index.html) says the agent "opens a $100 paper
position when a verdict is STRONG with zero red flags". `agent.py` also
requires score ≥ 70 (implied by STRONG in scoring — `LABEL_STRONG = 70.0` —
but not stated) and a valid price > 0. The README states all four gates
correctly; the site copy does not.
Fix: add "with score ≥ 70 and a valid price" to the lede.

### F8 — LOW — README claims every envelope carries `count`; the verdict envelope doesn't

**Status: FIXED — fix round 10 (see AUDIT-design2.md).**
README: "List / verdict / history responses are envelopes: `ok`, `kind`,
`api_version`, `generated_at`, `snapshot_at` … and `count`." Probed keys:
index has `count`, history has `count`, the verdict envelope does **not**
(keys: api_version, empty, generated_at, kind, ok, snapshot_at, verdict).
Fix: drop "verdict" from that sentence or add `count: 1` to the envelope.

### F9 — COSMETIC — fmtMoney renders negative-zero

**Status: FIXED — fix round 10 (see AUDIT-design2.md).**
`fmtMoney(-0.001)` → `"-$0.00"` (probed). No live value currently triggers
it (P&L values are cent-rounded in the ledger), but a future −$0.004
unrealised P&L would print "-$0.00" in the slip/track record.
Fix: normalise values that round to 0.00 to drop the sign.

### F10 — COSMETIC — "Today's verdicts" heading is static

**Status: FIXED — fix round 10 (see AUDIT-design2.md).**
The screener H1 says "Today's verdicts" regardless of snapshot age; the
current snapshot is dated 2026-12-02 19:33 UTC, so after midnight UTC the
heading mislabels yesterday's snapshot. The freshness line directly beneath
gives the exact timestamp, which limits the harm.
Fix: drop "Today's" or derive it from `snapshot_at`.

### O1 — OBSERVATION (not a defect) — The slip's QUEUED branch has no live specimen today
Verified against real data: STONK/SOL → POSITION_OPEN (correct stake/entry/
P&L shown); WATCH / WEAK / AVOID verdicts → REFUSED with the right reasons;
CatBoy/SOL (STRONG 78.85 with an EXTREME_PRICE_MOVE flag) → REFUSED naming
the flag — the veto works on live data. But **no** current pool exercises
QUALIFIES/QUEUED: every STRONG, ≥ 70, zero-flag pool in the snapshot already
holds a position. That branch is covered only by tests/fixtures, so its
first live appearance will be its first real-world test.

---

## Areas verified clean

**1. Data integrity — CLEAN.** Index ↔ verdict files ↔ history files match
exactly for the current snapshot (40/40/40, zero orphans in either
direction; index entries byte-match verdict files on score/label/verdict_at/
mint/name; every history file's last entry equals the current verdict;
histories are chronological; index is sorted best-first as documented).
The 121 extra history files are rotated-out pools — expected, and
`autopsy.json`'s `pools_tracked: 161` equals the history-file count.
Agent arithmetic reconciles **to the cent**: cash $6,100 + stakes
39 × $100 + unrealised −$8.40 = equity $9,991.60 = summary; every open
position's `unrealised_pnl_usd` recomputes exactly from stake ×
(last/entry − 1); summary counts (39 open / 0 trades / win_rate null) all
match the position arrays; every position's pool has a history file; all
entry prices > 0. Derived cycle number verified beyond the top pool:
STONK history = 8 entries / 8 distinct snapshots = "CYCLE 08" and equals
the 8 snapshot files on disk; single-entry pools derive cycle 1.
Tape line and edition facts printed by the front were reproduced from the
helpers against the real payloads and match the JSON values exactly
("STONK / SOL 96.98 ▲ STRONG ···· 40 POOLS ON THE WIRE ···· 39 PAPER
POSITIONS OPEN ···· 0 DEATHS FILED"; paper text "39 open · equity
$9,991.60 · ledger public").

**2. app.js logic — CLEAN except F2/F5/F6/O1.** Decay mirrors
`scoring.decay_status` exactly, including boundary semantics (exactly
15 min → aging, 2 h → stale, 12 h → dead) and future timestamps → "fresh"
in both implementations; missing/malformed `verdict_at` → "dead".
Sort/filter handle NaN scores, missing names and empty results without
throwing. `agentStance` degrades to "unknown" (and the slip is withheld)
when agent.json is missing/not-ok; history failure still renders the
verdict with an honest timeline note; agent/autopsy failures show local
status boxes and never break the screener. Unknown/garbage hashes fall
back to the front view; unknown-but-valid pool addresses get a truthful
"Pool not found". Number formatting is safe on 0 / negative / huge /
NaN / missing inputs (except F9's negative-zero).

**3. Links — CLEAN.** `jupiterUrl()` was verified for **all 40 pools**:
exact current format `https://jup.ag/swap?sell=So111…11112&buy=<mint>`
with the mint matching the verdict file in every case; invalid/missing
mint → `null` → the GeckoTerminal fallback (pool URL built from the pool
address) renders instead. Both outbound links carry
`target="_blank" rel="noopener noreferrer"`. Repo link in the front
footer points at the project's GitHub repo.

**4. HTML/CSS — CLEAN.** No duplicate ids; every `getElementById` target
in app.js exists in index.html (all 22 checked, plus the band anchors
how/track/autopsy/api). `<html lang="en">`, charset, viewport meta and
title/description all present. The `[hidden] { display: none !important; }`
guard (style.css:37) covers all view containers. XSS surface: **no
`innerHTML`/`outerHTML`/`document.write` anywhere in app.js** (the only
match is the security-contract comment); all API strings render via
createElement + textContent, including the tape chunks and the slip's
`<pre>` (textContent of a stringified ticket). Overflow at 360 px:
pool addresses use `word-break: break-all` (card foot, detail sub),
names `break-word`, the slip JSON scrolls (`white-space: pre;
overflow-x: auto`); layout widths are fluid caps (840/920/1040 px) —
the 768/1100 breakpoints only widen caps and type, no fixed-width
overflow found. Reduced motion: the `prefers-reduced-motion` block
disables every keyframe animation in the sheet (wire-blink, big-tape-feed,
front-in choreography, stamp-slam), the interactive transitions, and
smooth scrolling, and force-reveals the stamp. Short-viewport (landscape
phone) front: body is a min-height flex column and content simply grows
— no overlap/clipping mechanism found.

**5. Copy-vs-code truth — CLEAN except F6/F7/F8.** Stake $100, TP +50 %,
SL −30 %, decay floor 50, open score gate 70 all match `agent.py`
constants **and** the exported `rules` block in agent.json (which the slip
reads live for stake/TP/SL). All six endpoints in the API band's table
exist as real files; `api.json`'s endpoint map matches. README's autopsy
death rules and thresholds match `autopsy.py` (score collapse ≥ 40 to
below 30; reserve peak ≥ $1,000 → ≤ $100 and ≤ 5 %; "death needs a
before"; rotation ≠ death) and the record shape (`born`/`peak`/`died`/
`final`) matches the generator. How-it-works intake copy matches
`fetch.py` (GeckoTerminal `new_pools` + `trending_pools`). House rules
1–5 are all behaviours the code actually implements.

**6. Freshness honesty — MIXED (see F4).** Inside the app view it is
honest: decay is recomputed live in the browser from `verdict_at` (the
stored `age_status` is explicitly not trusted), and the freshness line
prints the snapshot timestamp + age and flags staleness after 12 h. The
gap is only the front view (F4).

---

## Summary

| Severity | Count | Findings |
|----------|-------|----------|
| CRITICAL | 0 | — |
| HIGH | 0 | — |
| MEDIUM | 4 | F1 rotated-out pool links 404 · F2 malformed hash bricks boot · F3 README promises unservable JSON error · F4 front has no staleness signal |
| LOW | 4 | F5 detail fetch race · F6 slip exit wording · F7 track lede omits gates · F8 README `count` claim |
| COSMETIC | 2 | F9 "-$0.00" · F10 "Today's verdicts" heading |

The data layer and the money math are exact; everything found is in
linking, edge-case robustness, and copy precision.
