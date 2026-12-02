# AUDIT — Design2: Ticker Tape redesign + executor flow (3 Dec 2026)

Owner-approved theme #18 "Ticker Tape 1920s" (mockup #18-revisi) and the
binding FLOW SPEC in DESIGN-SHORTLIST.md, implemented on the live site
files. Build + verification done locally; the GitHub push is ORYN's step.

## What changed
- `site/index.html` — restructured into two top-level views:
  - `#view-front` (route `#/`): tape strip, masthead "TailScope Ticker
    Bureau · EST. 2026 · SOLANA LONG TAIL", headline "The tape never
    lies. Plenty of tickers do.", one story paragraph, exactly ONE
    action — the "Explore verdicts →" button → `#/verdicts`. Footer:
    only "Data by CoinGecko API" + repo link. No stats, no verdict
    rows, no filters, no prompt bar (test-enforced, see below).
  - `#view-app` (routes `#/verdicts`, `#/pool/…`, `#how/#track/
    #autopsy/#api`): slim header with the section nav (bands are
    reachable from here, NOT from the front), the screener, the detail
    view, and the four bands with content unchanged in substance.
  - Google Fonts (Fraunces / IBM Plex Mono / Inter) via `<link>` with
    Georgia / system fallbacks — the page works if fonts fail to load.
- `site/assets/style.css` — full rewrite to the theme: cream paper
  `#EFE7D2`, ink `#1D1A12`, accent red `#8C1D18`, muted gold `#8C6A1F`,
  hairlines `#C9BFA4`; black tape strip with a CSS scrolling animation
  (brand lines only — no scores anywhere on the tape); hard offset
  shadows (`4px 4px 0` ink) on panels/cards; dashed "wire" rules;
  ▲/▼ score arrows by label; `prefers-reduced-motion` makes the tape
  static and kills transitions; grid uses `minmax(min(300px,100%),1fr)`
  so 360px phones never scroll horizontally.
- `site/assets/app.js` —
  - Routing: `#/` (and unknown hashes) → front only; `#/verdicts` →
    screener; `#/pool/<addr>` → detail; band hashes → app + scroll.
  - Screener header is now "Today's verdicts" + the freshness line
    reframed as wire copy ("OFF THE WIRE · Data as of … · N verdicts").
    Sort/filter behaviour unchanged.
  - Detail: all prior truthful content kept (big score, label,
    browser-recomputed decay, bull/bear, red flags, sub-scores,
    history timeline). The old standalone Jupiter box was replaced by
    the **WHO EXECUTES?** panel (below).
  - Rendering discipline unchanged: every API string still goes
    through createElement + textContent; no innerHTML anywhere
    (test-enforced).

## WHO EXECUTES? panel — where each answer comes from
- **"I'll execute it myself"** — the verdict JSON has NO jupiter/swap
  field; it carries `base_token_address` (the token mint). The link is
  built by the existing audited helper `jupiterUrl(mint)` →
  `https://jup.ag/swap/SOL-<mint>`, only when the mint is a valid
  base58 address. If the mint were missing/invalid, the panel falls
  back to the pool's GeckoTerminal page
  (`geckoterminal.com/solana/pools/<pool_address>`), labelled honestly
  as the trading venue with no pre-filled link. Copy states the user
  reviews and signs in their own wallet; TailScope never touches keys.
- **"Let the agent execute"** — reveals `agentStance(verdict,
  agentPayload)`, a pure exported function reading `api/agent.json`
  verbatim. Branches:
  - **open** — an entry in `open_positions` matches the pool address:
    shows that position's real stake, entry price, opened-at
    (entry_at, with its entry verdict score/label) and unrealised P&L
    (plus the stale-price note when `price_stale`). Nothing recomputed,
    nothing invented.
  - **qualifies** — no open position, and the verdict passes the
    locked gates from `tailscope/agent.py`: label STRONG, score ≥ 70
    (`AGENT_OPEN_MIN_SCORE`), zero red flags. Copy says the agent opens
    paper positions on qualifying verdicts when a cycle runs —
    explicitly conditioned on a valid live price being available then,
    because the exported verdict JSON carries no price (prices live in
    the agent's raw fetch cache, not in the site export). It never
    claims a position exists.
  - **refused** — names every failed gate (label, score, each red flag
    humanised via `flagText`).
  - **unknown** — agent.json failed to load or is malformed; the panel
    says so instead of guessing.
  The site is static: no click on this panel executes or records
  anything. Paper execution happens only in the scoring cycle, on the
  public record — the panel says exactly that.

## Data refresh (this build)
Full cycle run from the workdir (`tailscope.run` → `agent` →
`autopsy` → `export_api`):
- New snapshot 2026-12-02T19:03:51Z, 40 verdicts (top: USELESS/SOL
  96.13 STRONG).
- Agent: **4 new paper positions opened** (BUFFETT/SOL, NIO/SOL,
  Datacat/SOL, TAC/SOL — all `strong_clean_verdict`), 0 closed.
  Open 32 → 36, cash $6,800 → $6,400, equity $9,973.84 → $9,988.29,
  realised P&L still $0.00.
- Autopsy: still **0 deaths** (141 pools tracked; nothing has
  collapsed on evidence).

## Tests
- `python3 -m unittest discover -s tests` → **113 tests, OK**
  (110 before + 3 new design2 tests; run before AND after the data
  refresh).
- New tests (`TestDesign2FrontAndExecutor` in tests/test_site.py):
  front template contains no feature markup and exactly one
  explore-btn routing to `#/verdicts`; tape contains no score-shaped
  numbers; executor panel + both button labels wired in app.js; band
  nav lives in the app view; `agentStance` branches (open / qualifies
  / refused / unknown) exercised against the REAL exported
  index.json + agent.json.
- Two legacy assertions updated to the design2 rule (in test_site.py
  and test_autopsy.py): external *assets* (link/script/img) may only
  be Google Fonts; ordinary anchor links (repo) are content, not
  assets. The Jupiter URL itself is still built only in app.js.
- `node --check site/assets/app.js` → clean. Headless render suite
  (xss / badindex / empty) passes unchanged — all element IDs and the
  "Bull case / Bear case / Red flags / Verdict history" strings the
  stub asserts are preserved.
- Local serve smoke test (`http.server` in site/): `/`, both assets,
  index/agent/autopsy/api JSON, api README, and a live verdict +
  history file all return 200.

## Honest limits
- No headless browser on the VM: visual polish (font rendering, tape
  loop seam, 360px layout) is verified by construction + CSS rules,
  not by screenshot. The owner's phone click-through remains the
  visual gate, as before.
- The stance "qualifies" branch cannot check the price gate from
  exported data (no price field in the verdict export); the copy
  discloses this rather than overstating the agent's intent.
- Cycle/opened-at is shown as the position's `entry_at` timestamp —
  agent.json carries no cycle counter, so none is displayed.

---

# Fix round 3 — owner's phone review of the LIVE site (3 Dec 2026)

The owner click-tested the pushed site on his phone (Chrome Android)
and reported three things: (1) the front page's bottom half is an
empty cream void; (2) the "Explore verdicts" button cannot be tapped;
(3) the menu views (screener / how / track / autopsy / api) should get
designed views too, not plain bands. All three fixed locally; the push
is again ORYN's step.

## Bug 2 first (it explains the most): why Explore did nothing

Two independent root causes, either of which alone makes the tap look
dead:

1. **The stuck-:hover tap trap (the visible clue).** The owner's
   screenshot shows the button RED — its `:hover` background — while
   its resting background is `--ink` near-black. The old hover rule
   also applied `transform: translate(-1px,-1px)`. On Chrome Android
   a first tap on such an element applies the hover state and the
   layout-affecting change eats the click: the button turns red and
   nothing navigates.
2. **`[hidden]` lost to `display:flex` (found during this fix).**
   `#view-front { display: flex; … }` is an ID-specificity author rule;
   the UA stylesheet's `[hidden] { display: none }` loses to it. So
   even when `route()` set `front.hidden = true`, the front view
   stayed rendered and the app view opened *below* it, off-screen —
   the screen looked completely unchanged. The CSS contained no
   `[hidden]` rule at all before this round.

Layered fix (all layers applied, so no single point of failure):
- **CSS a11y/tap layer:** `[hidden] { display: none !important; }`
  guard added globally; `.explore-btn:hover` changes colour ONLY
  (transform removed), and the button gains
  `-webkit-tap-highlight-color: transparent` +
  `touch-action: manipulation`. The identical hover-transform trap
  was removed from the other two tap targets on the same path —
  verdict cards (`a.card:hover`) and the executor buttons
  (`.exec-btn:hover`) — replaced with shadow/border feedback.
- **JS routing layer:** in `initApp`, the `hashchange` listener is
  now registered FIRST — before the sort listener and before any
  fetch — `route()` runs immediately at boot, and every non-routing
  init step (sort listener, track-record load, autopsy load, index
  fetch chain) runs inside `safeInit(...)`, so an exception in any of
  them can no longer prevent routing.
- **Explicit click layer:** the Explore anchor now carries
  `id="explore-btn"` (a new id on an element that had none — no
  existing id was renamed) and app.js attaches a click handler that
  calls `preventDefault()`, sets `location.hash = "#/verdicts"` and
  invokes `route()` directly — navigation no longer depends solely
  on default anchor behaviour surviving a stuck hover.
- **Regression test (not hope):** `tests/render_test.js` gained a
  `nav` mode. The stub now seeds every element's initial `hidden`
  flag from the real index.html (the real page starts with the app
  view hidden; the old stub did not model that). The test boots on
  `#/`, asserts front visible / app hidden, navigates by hashchange
  both ways, then fires the Explore anchor's registered click
  handlers and asserts the hash is `#/verdicts` and the views have
  swapped. Wired into `test_headless_render_modes` in test_site.py.

## Bug 1: front fill

`body` is now a flex column with `min-height: 100vh / 100svh`; the
tape takes its natural height, `#view-front` grows into the remaining
space (`flex: 1`), `.front-main` is a centred flex column
(`justify-content: center`) so the masthead / headline / story /
button block sits vertically centred in the available space with
generous spacing, and `.front-footer` is pinned to the bottom by the
column layout. The old `min-height: calc(100vh - 40px)` magic number
is gone. No void at 360×844 or desktop heights.

## Design 3: the menu views as bureau departments

Same palette/type system; content substance, ALL element ids and data
bindings unchanged.

- **Screener → "The Wire Desk."** A red mono kicker ("The Wire Desk ·
  incoming") over the existing "Today's verdicts" masthead. Verdict
  cards are now wire slips: dashed left edge + a perforation column
  of punched holes (radial-gradient dots in the page colour) down the
  left side; label/decay pills were already stamp-like and stay.
- **How → "How the Bureau Works."** The steps are five departments on
  a wire — vertical rows with big Fraunces numerals and hairline
  rules: 1 Intake Desk (was Pipeline, copy kept), 2 Evidence Room
  (the scoring engine weighing demand proof / liquidity / momentum
  sanity — drawn from the old Verdict step's weighing sentence and
  the sub-score fact), 3 The Argument (the two-sided verdict + decay
  sentence, with bull vs bear as two opposing columns across a centre
  rule), 4 Paper Desk (was Agent, copy verbatim), 5 The Morgue (the
  autopsy filing, copy drawn from the autopsy band's own lede). The
  old step 4 (API) was dropped from this band only — its substance
  lives unchanged in the Wire Service band below.
- **Track record → "The Paper Desk — Public Ledger."** The stat grid
  is now a ledger book: 2px ink frame with a 6px double-rule top,
  hairline column rules between accounts, figures in tabular mono,
  negatives still red ink, and the equity account (first card)
  stamped BALANCE in rotated ink-red. Position rows sit on faintly
  ruled ledger lines.
- **Autopsy → "The Morgue — Filed Clippings."** Each death card is a
  filed clipping: dashed cut-line border (keeping the red left
  accent) + a rotated FILED stamp (pure CSS `::after` — decoration,
  not data). The honest empty state is filed too: `renderAutopsy`
  adds a `clipping-empty` class to the status box, which renders the
  same cut-line card with a FILED · EMPTY stamp; the copy
  ("No autopsies yet" + the payload note) is unchanged and truthful,
  and the error state deliberately gets no stamp.
- **API → "Wire Service for Other Bureaus."** Each endpoint row now
  leads with a GET method tag (ink block, mono) before the wire
  address; the table header rule became a double rule. Endpoint
  contents copy unchanged.
- **Header nav** restyled as a bureau directory: small mono uppercase
  entries with hairline separators, red on hover/press.
- **Detail view (light touch):** header closed by a double rule, the
  executor panel (the Paper Desk's desk) gets a red top rule, and the
  Sub-scores / Verdict history headings get hairline under-rules. No
  structural or id changes.

## Tests (fix round 3)
- `python3 -m unittest discover -s tests` → **120 tests, OK**
  (113 + 7 new in `TestDesign3FixesAndMenus`: all design2 ids
  unchanged; front uses 100svh + centred hero; `[hidden]` guard
  present; explore-button tap layers — manipulation/tap-highlight in
  the base rule, no transform in any tap-target hover, anchor id +
  JS handler wired; hashchange registered before sort listener and
  before any fetch, safeInit wrappers present; department identities
  + five step numerals + six method tags + arg columns in the HTML;
  menu style markers in the CSS). The `nav` render mode runs inside
  the existing `test_headless_render_modes`.
- `node --check site/assets/app.js` → clean; xss / badindex / empty
  render modes pass unchanged.
- Local serve smoke test: `/`, both assets, index/agent/autopsy/api
  JSON, api README, and a live verdict + history file all 200.

## Honest limits (unchanged)
- Still no headless browser on the VM: the tap fix is covered by the
  nav regression test + the CSS/JS layers above, and the front fill
  and department styling by construction + CSS rules. The owner's
  phone click-through remains the final visual gate.
