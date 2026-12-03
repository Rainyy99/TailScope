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

---

# Fix round 4 — front revision, approved mockup (3 Dec 2026)

The owner approved the revised front mockup ("Ok gas"): a real
newspaper front for `#view-front` — nameplate, dateline, left-aligned
editorial hero, slam stamp, ticket button, one specimen slip, and a
load choreography. ONLY the front view changed; the app view, all
element ids, and every round-3 protection are untouched. Not pushed
(ORYN's step).

## What the front looks like now
- **Nameplate:** thick double rules (5px + 1.5px pairs) above and
  below a large Fraunces masthead "TailScope Ticker Bureau" (Scope in
  red), a mono-caps tagline, then a **dateline strip**: blinking red
  wire dot + `WIRE OPEN · CYCLE NN` | `SOLANA CITY EDITION` |
  `PRICE: FREE`.
- **Hero (left-aligned, nothing centred):** headline in two lines —
  "The tape never lies." / italic red "Plenty of tickers do." — at
  `clamp(2.35rem, 9vw, 3.4rem)`; the story paragraph carries a CSS
  drop cap and a narrower (31em) measure.
- **LATE EDITION stamp:** rotated (−9°) red bordered stamp in the
  hero's top-right corner, `pointer-events: none`, slammed in on load.
- **Ticket button:** Explore is now the red ticket from the mockup —
  dashed perforation inset down its left edge (`::before`), hard ink
  shadow, press-down on `:active` only. `id="explore-btn"`, the
  `href="#/verdicts"`, colour-only `:hover`, tap-highlight /
  touch-action hygiene, the explicit JS click handler, hashchange-
  first boot and `safeInit` are all exactly as round 3 left them.
- **Directory footer:** a 4px double-rule strip — THE WIRE DESK /
  THE PAPER DESK — PUBLIC LEDGER / THE MORGUE / DATA BY COINGECKO
  API (text furniture, not links) — above the unchanged credit line
  ("Data by CoinGecko API" + repo link).

## Specimen slip — data path
The slip under the ticket is rendered by `renderSpecimen()` in
app.js from the ALREADY-FETCHED `api/index.json` payload (no extra
index fetch): `topVerdict()` picks the verdict with the highest
numeric score (the export is documented best-first; picking by score
keeps it correct whatever the order). It shows the pool name, score,
▲/▼ arrow + label (coloured by the existing `scoreColor`), and the
decay state RECOMPUTED in the browser from `verdict_at` — the same
decay contract as everywhere else. All strings go through
createElement + textContent. The anchor's href is set to
`#/pool/<address>` before it is unhidden, so tapping it opens that
pool's detail view via plain hash navigation (no JS handler, no
hover transform — the round-3 tap rules). The static template
contains only an empty `hidden` anchor: if the index is missing,
malformed or empty, the slip stays hidden — never a placeholder,
never a hard-coded verdict (test-enforced: no score-shaped number
exists anywhere in the front template).

## Cycle number — what it derives from
The export provides NO cycle counter: neither `api/index.json` nor
`api/api.json` has such a field, and inventing one was forbidden.
The dateline number is therefore DERIVED by `cycleCount()` from the
top verdict's own history file (`api/history/<pool_address>.json`,
fetched once after the slip renders): the number of DISTINCT
snapshot timestamps in that pool's stored history — i.e. the number
of wire cycles in which the current #1 verdict has been issued. On
the present data that is **7**, which also equals the total number
of snapshots the bureau has run (the top pool, USELESS/SOL, has
appeared in every one; 19 pools share the maximum history length of
7). If the history fetch fails or is malformed, the dateline keeps
its static "WIRE OPEN" with NO number — omission over invention.
The static HTML likewise contains no cycle number.

## Animation list + reduced-motion handling
One orchestrated, one-shot entrance (CSS only, `both` fill):
`front-in` (fade + 14px rise) staggered across nameplate top rule
(0s) → masthead (.08s) → tagline (.16s) → bottom rule (.2s) →
dateline (.26s) → headline line 1 (.36s) → line 2 (.48s) → story
(.56s) → ticket (.64s) → specimen (.8s) → footer (.9s); the stamp
runs `stamp-slam` at .72s (scale 2.4 → .92 → 1 with the rotation
settling at −9°, slight overshoot easing); the dateline's wire dot
blinks (`wire-blink`, steps) and the tape keeps scrolling, as
before. Under `prefers-reduced-motion: reduce`, ALL of it is off —
every choreographed element gets `animation: none` in the existing
reduced-motion block, the stamp is forced to `opacity: 1` at its
resting −9° rotation, and the content stands fully visible with no
animation-dependent state.

## Tests (fix round 4)
- `python3 -m unittest discover -s tests` → **128 tests, OK**
  (120 + 8 new: 7 in `TestDesign4FrontRevision` + the new `front`
  render mode inside `test_headless_render_modes`).
- New coverage: nameplate/dateline markup with NO baked-in cycle
  number; double-rule geometry in CSS; specimen static shell (empty
  + hidden + no score-shaped number anywhere on the front) and front
  cleanliness still strict (only the slip + dateline text allowed);
  directory footer + surviving exact-case CoinGecko credit; ticket
  styles (red rest, perforation, :active press, colour-only :hover,
  round-3 tap hygiene intact); choreography keyframes + the stamp's
  .72s slam + reduced-motion disabling everything; node-level
  `topVerdict` / `cycleCount` behaviour on junk inputs.
- New render mode `front` (tests/render_test.js): the specimen
  renders the real top verdict picked BY SCORE (the fixture index
  deliberately lists a weaker verdict first), shows the recomputed
  "decay: fresh", links to `#/pool/<addr>`, the dateline derives
  "CYCLE 03" from 4 history entries spanning 3 distinct snapshots,
  and the slip tap-through renders the pool's detail view. The
  `empty` and `badindex` modes now also assert the specimen stays
  hidden and no cycle number is ever invented without data.
- One round-3 assertion updated for the restructure:
  `test_front_fills_viewport` now checks the vertical centring on
  `.hero` (the nameplate sits at the top of `.front-main`; the hero
  is the flex:1 block centred in the remaining space). The 100svh
  assertion is unchanged.
- `node --check site/assets/app.js` → clean; xss / badindex / empty
  / nav render modes pass unchanged.
- Local serve smoke test: `/`, both assets, index/agent/autopsy/api
  JSON, api README, and the top verdict's verdict + history files
  all return 200; the served front carries the new markup.

## Honest limits (unchanged)
- Still no headless browser on the VM: the choreography timing, the
  stamp slam and the drop-cap rendering are verified by construction
  + CSS rules + the test suite, not by screenshot. The owner's phone
  click-through remains the final visual gate.

---

# Fix round 6 — big tape centrepiece, approved mockup (3 Dec 2026)

The owner approved the big-tape mockup ("Gas"): the front's
centrepiece is the tape itself, printed large and physical. The
round-5 detour (a ticker-machine illustration) was cancelled by the
owner before it landed and never reached the site; this round
replaces its slot. ONLY the front view changed. Not pushed (ORYN's
step).

## Removed — the specimen slip and the thin top tape
- **Specimen slip (round 4) removed entirely**: the `#specimen-slip`
  anchor is out of index.html, `renderSpecimen()` is out of app.js
  (its dateline half survives as `deriveDateline()`), the
  `.specimen*` styles are out of style.css, and its tests were
  replaced by the tape tests below (test-enforced absence: the word
  appears nowhere in site/). The big tape takes over its role —
  printing the top verdict — and does it better: the whole edition,
  not one pool.
- **Thin top tape removed**: the black `.tape` strip above the front
  (element, `.tape-track`/`.tape-chunk` styles, `tape-scroll`
  keyframes) is gone; the big band replaces it.

## Added — the big physical tape band
Between the headline block and the story, inside the hero:
- Label above the band: "THE TAPE — AS PRINTED THIS CYCLE" (mono,
  letterspaced, muted gold `--gold`).
- The band: cream paper (`--paper-raise`, #FBF7EA), hairline top/
  bottom rules, a hard little shadow (`0 3px 0` ink at 15%), and
  **sprocket-hole rows** along both edges — radial-gradient dots in
  the page colour, punched through `::before`/`::after`.
- The track holds exactly two identical chunks and feeds slowly
  (`big-tape-feed`, 46s, translateX −50% loop); the feed stops under
  `prefers-reduced-motion`.

## Tape data path
Printed by `renderTape()` from the pure helper `tapeLine(state.index,
state.agent, state.autopsy)` — built ONLY from payloads the app
already fetches (no new requests): the top verdict by score from
`api/index.json` ("STONK / SOL 96.98 ▲ STRONG" on current data),
then the edition numbers that exist — index `count` ("40 POOLS ON
THE WIRE"), agent `summary.open_positions` ("39 PAPER POSITIONS
OPEN"), autopsy `count` ("0 DEATHS FILED") — closing with "EVERY
VERDICT ARGUED FROM BOTH SIDES". `loadTrackRecord`/`loadAutopsy` now
stash their payloads in state and re-print the tape as each lands,
so the print completes progressively. All content goes through
createElement + textContent. Degradation is omission, never
invention: a missing/malformed payload drops its piece; with
nothing usable the tape prints the brand-only line (the same brand
chunks the static template carries, so even a total JS/data failure
leaves a correct front). The static template contains NO score and
NO edition counts (test-enforced, as before).

## Responsive stability (owner requirement)
- **No viewport-height centring anywhere on the front**: the round-4
  `.hero { justify-content: center }` is gone. Content flows
  naturally under the dateline with fixed rem spacing (headline →
  tape → story → ticket); leftover space collects in ONE place —
  above the footer, which stays pinned by the 100svh flex body.
  (The round-3/4 centring assertions were updated to assert its
  absence.)
- **No vw font sizing anywhere**: the two `clamp(…, vw, …)` sizes
  (masthead, headline) became fixed rem steps — 1.85rem / 2.35rem
  base, stepping up at `@media (min-width: 768px)` (2.3 / 2.9rem)
  and `@media (min-width: 1100px)` (2.9 / 3.4rem) — and the measure
  widens with them (front column 840 → 920 → 1040px). Single column
  at every width (the two-column idea died with the illustration).
  A phone in desktop mode reports a ~980px viewport and lands on
  the tablet step — the same stable page as a real tablet; Windows
  laptop/PC widths land on the desktop step. No horizontal scroll
  at 360 / 768 / 980 / 1280 / 1920 by construction (fixed steps,
  fluid column capped by max-width, tape band clips its own track).
- The LATE EDITION stamp stays anchored inside the hero wrapper
  (`position: relative` context, top-right, `pointer-events: none`),
  and the headline now carries `padding-right: 7rem` so the stamp
  can never cover headline text at any width; it cannot reach the
  dateline row.

## Kept intact
Nameplate + double rules, dateline with the derived cycle number
(`deriveDateline()` — same history-distinct-snapshots derivation as
round 4), drop-cap story, red ticket Explore button with ALL round-3
layers (id + explicit click handler, colour-only hover, tap hygiene,
`[hidden]` guard, hashchange-first + safeInit boot), directory
footer + CoinGecko credit, and the load choreography (re-sequenced:
tape block enters at 0.56s between headline and story; reduced
motion disables everything including the tape feed).

## Tests (fix round 6)
- `python3 -m unittest discover -s tests` → **135 tests, OK**
  (128 + 8 new in `TestDesign6BigTape` + 1 dateline-wiring test,
  − 2 superseded specimen tests).
- New coverage: thin tape + specimen absence enforced across
  HTML/JS/CSS; big-tape markup (label, band position between
  headline and story, static print brand-only — no baked score or
  counts, front cleanliness + single Explore button unchanged);
  band styles (cream, hard shadow, sprocket radial-gradients, gold
  mono label, 46s feed + reduced-motion stop); responsive rules
  (768/1100 breakpoints present, NO vw in any font-size declaration,
  desktop step carries 3.4rem, no two-column front grid); no
  `justify-content: center` / `align-items: center` on any front
  container; stamp context = hero wrapper + headline right padding;
  tape wiring in app.js; node-level `tapeLine` — exact print string
  on fixture payloads, brand fallback on empty/malformed, partial
  data omits (never invents) counts.
- Render suite: the `front` mode now asserts the tape prints the
  fixture cycle (top verdict by score + "2 POOLS ON THE WIRE" +
  "39 PAPER POSITIONS OPEN" + "0 DEATHS FILED") in two identical
  chunks, the dateline still derives CYCLE 03, and the template
  carries neither the thin tape nor the specimen; `badindex` asserts
  the brand-only tape fallback; `empty` asserts no verdict/counts
  are printed from an empty store. xss / nav modes pass unchanged.
- `node --check site/assets/app.js` → clean. Local serve smoke
  test: `/`, both assets, index/agent/autopsy/api JSON, api README,
  and the top verdict's verdict + history files all 200; the served
  front carries the big-tape markup. Verified against the REAL
  exports in node: the current print is "STONK / SOL 96.98 ▲ STRONG
  ···· 40 POOLS ON THE WIRE ···· 39 PAPER POSITIONS OPEN ···· 0
  DEATHS FILED ···· EVERY VERDICT ARGUED FROM BOTH SIDES ····".

## Honest limits (unchanged)
- Still no headless browser on the VM: the tape feed seam, sprocket
  rendering, breakpoint steps and 360px layout are verified by
  construction + CSS rules + the test suite, not by screenshot. The
  owner's phone click-through remains the final visual gate.

# Fix round 7 — lower fold: index box + house rules, approved mockup D (3 Dec 2026)

The owner picked mockup D (combination) for the front's empty lower
half: "Yg d". ONLY the front view changed — a `.lower-fold` block
inside `.front-main`, below the hero (below the Explore ticket).
Not pushed (ORYN's step).

## Added — "Inside this edition" index box (slim)
- **Double-rule top border**: the nameplate's 5px + 1.5px pair via
  `.edition-box::before`; header row ruled below with "Inside this
  edition" (Fraunces) on the left and the cycle label on the right.
- **The cycle label is the dateline's number, shared**: the header
  prints `state.cycle` through the new pure helper `cycleLabel(n)`
  (zero-padded, one formatter for both places). `deriveDateline()`
  still derives it from the top pool's history (distinct snapshots),
  now stores it in state, and re-renders the box; with no history,
  both labels stay numberless — omission over invention, as before.
- **Four dotted-leader rows** (desk · dotted leader · contents ·
  DESK ref in red mono): THE WIRE DESK — "NN verdicts, argued from
  both sides" — DESK 1; THE PAPER DESK — "NN open · equity
  $X,XXX.XX · ledger public" — DESK 2; THE MORGUE — "No deaths
  filed — yet" (or "1 death filed" / "N deaths filed") — DESK 3;
  WIRE SERVICE — "Verdicts for other bureaus — free" (static) —
  DESK 4.
- **Data path**: `renderEdition()` prints from the pure helper
  `editionFacts(state.index, state.agent, state.autopsy)` over the
  SAME already-fetched payloads as the tape — index `count`, agent
  `summary.open_positions` + `summary.equity_usd` (formatted by the
  existing `fmtMoney`: thousands separator, two decimals), autopsy
  `count`. It is called wherever `renderTape()` is called (index /
  agent / autopsy arrivals), so the box completes as data lands.
  All textContent-only. Degradation is omission: a missing or
  malformed payload nulls its fact and the row prints its numberless
  text ("verdicts, argued from both sides" / "ledger public" /
  "Filed with what the signals said at the time") — the same
  numberless texts the static template carries, so even a total
  JS/data failure leaves a correct front. No number is baked into
  the template (test-enforced).
- **Rows are plain text** — no links, no buttons, no form controls
  anywhere in the fold (test-enforced); the only ids inside it are
  the four print slots. The Explore ticket stays the front's only
  action.

## Added — "House Rules" (compact)
Static brand text in the HTML: a centred Fraunces header flanked by
4px double rules, then the bureau's five standing orders with big
red Fraunces numerals, one line each — 1 "Both sides, always" —
bull case and strongest bear case, printed together. 2 "Verdicts
decay" — an old STRONG is a rumour; verdicts are re-earned from
fresh tape. 3 "We trade our own verdicts" — on paper, in public, in
the open ledger. 4 "Deaths get an autopsy" — filed with what the
signals said at the time. 5 "Your keys stay yours" — the bureau
never takes custody. (Verbatim, test-enforced.)

## Kept intact
Everything from rounds 3–6: big-tape centrepiece, nameplate +
dateline, stamp anchoring in the hero, ticket button + all
navigation layers, `[hidden]` guard, hashchange-first + safeInit
boot, responsive breakpoints (no vw, no viewport centring, single
column), directory footer. The fold flows naturally under the hero
and absorbs most of the leftover space on tall screens; what
remains still collects above the pinned footer. Choreography: the
edition box enters at 0.80s and the house rules at 0.87s, between
the ticket (0.72s) and the footer (0.90s); both are in the
prefers-reduced-motion kill list. Front cleanliness is updated to
allow exactly {big tape, index box, house rules} as the front's
dynamic/furniture additions — the feature-marker ban is unchanged.

## Tests (fix round 7)
- `python3 -m unittest discover -s tests` → **144 tests, OK**
  (135 + 9 new in `TestDesign7LowerFold`).
- New coverage: lower-fold markup + order (below the ticket, box
  before rules); four index rows in desk order with DESK 1–4 refs
  and the three dynamic print slots; NO baked numbers in the box
  (no `$`, no "CYCLE", no count-shaped text — static fallbacks are
  the numberless texts); rows plain text (no `<a`/`<button`/
  `<input`/`<select`/`<form` in the fold; the fold's only ids are
  the four print slots); front furniture is exactly the three
  additions with the feature ban intact; house rules verbatim
  (5 rules, numerals, titles, bodies); styles (double-rule box top,
  dotted leaders, double-rule header flanks, Fraunces red numerals,
  choreography + reduced-motion entries); wiring (four
  getElementById slots, renderEdition + shared state.cycle in
  app.js); node-level helpers — `editionFacts` extraction on
  fixture payloads, exact row texts ("40 verdicts, argued from both
  sides" / "39 open · equity $9,991.60 · ledger public" / "No deaths
  filed — yet"), deaths > 0 wording ("1 death filed", "3 deaths
  filed"), partial data omits (never invents), malformed payloads
  yield null facts, `cycleLabel` padding + junk refusal.
- Render suite: `front` mode now also asserts the index box prints
  the fixture edition ("2 verdicts, argued from both sides" /
  "39 open · equity $9,991.60 · ledger public" / "No deaths filed —
  yet") and its header carries the same derived "CYCLE 03" as the
  dateline; `empty` asserts the paper/morgue rows degrade to their
  numberless texts with no cycle; `badindex` asserts no equity
  figure, count or cycle is invented. xss / nav modes unchanged.
- `node --check site/assets/app.js` → clean. Local serve smoke
  test: `/`, both assets, index/agent/autopsy/api JSON, api README,
  and the top verdict's verdict + history files all 200; the served
  front carries the lower-fold markup. Verified against the REAL
  exports in node: the box prints "40 verdicts, argued from both
  sides · 39 open · equity $9,991.60 · ledger public · No deaths
  filed — yet" and `cycleLabel(8)` = "CYCLE 08", matching the
  dateline on the owner's live screenshot.

## Honest limits (unchanged)
- Still no headless browser on the VM: the fold's fill of tall
  phone screens, leader-dot alignment and breakpoint behaviour are
  verified by construction + CSS rules + the test suite, not by
  screenshot. The owner's phone click-through remains the final
  visual gate.

## Fix round 8 — Jupiter deep-link format

Owner-reported and screenshot-verified: tapping "I'll execute it myself" on a token detail page opened jup.ag with Sell SOL / Buy USDC instead of SOL → the token. The mint in our data was always correct; the fault was the URL format — `jupiterUrl()` built the legacy path form `https://jup.ag/swap/SOL-<mint>`, which Jupiter's current app no longer parses, so it ignored the pair and fell back to its default SOL→USDC (rewriting the URL to `?buy=EPjFWdd5…`). The helper now builds Jupiter's current query format, `https://jup.ag/swap?sell=So11111111111111111111111111111111111111112&buy=<base_token_address>` (sell = wrapped SOL mint constant, buy = the verdict's `base_token_address`); the invalid-mint fallback to the pool's GeckoTerminal page is unchanged. A new regression test pins the exact URL for the STONK fixture mint (sell mint exact, buy mint exact, no `SOL-` path segment), the pre-existing helper test was updated to the new format, and the full suite passes 145/145 with `node --check` clean and a local smoke test returning 200 on the front, both assets, and the index/agent/autopsy/api/verdict/history JSON.

## Fix round 9 — agent order slip

Owner feedback on the round-2 executor panel: the "Let the agent
execute" side read as a mere status label, not a prompt — "you're an
agent, you should know what prompt an agent can read and what it has
to do." Approved via mockup (two-layer slip), then built. The agent
side of the detail view's executor panel is now an **order slip**:

- **Header** — "ORDER TO THE PAPER DESK — THE INSTRUCTION THE AGENT
  READS" (mono kicker, CSS-uppercased), with the desk's stance
  stamped on the slip: POSITION OPEN (green) / QUEUED (gold) /
  ORDER REFUSED (red), rotated stamp like the morgue's FILED stamp.
- **INSTRUCTION block** (dark ink block, mono) — the natural-language
  order, templated from the token's real pair and the desk's real
  rules by `orderInstruction()`: "Open a $100 paper position in
  <PAIR> if and only if the current verdict is STRONG with score
  ≥ 70 and zero red flags. Exit at +50%, at −30%, or immediately if
  a red flag appears or the verdict decays below 50. One position
  per pool. Paper only — no real funds."
- **JSON ticket block** — the same order structured, built by
  `orderTicket()` and rendered as a `<pre>` whose textContent is
  `JSON.stringify(ticket, null, 2)` (text, never markup):
  `{order: "PAPER_BUY", pool, mint, stake_usd, entry: {label,
  min_score, red_flags}, exit: {tp_pct, sl_pct, on_red_flag,
  on_decay_below}, status}`. entry{} states the REQUIREMENTS (the
  gates); status is the real stance from `agentStance`
  (POSITION_OPEN / QUALIFIES / REFUSED / UNKNOWN).
- **Checklist** — `orderChecks()` evaluates every entry condition
  against the CURRENT verdict: label (names the actual label on
  failure), score (names the actual score), red flags (names them,
  humanised), and the price gate reported honestly as CYCLE TIME —
  the verdict export carries no price, so the desk verifies a valid
  price when the cycle runs, exactly as `agentStance` has always
  treated it. No fake PASS.
- **Status line per branch** — open: a HELD BY THE DESK block read
  verbatim from api/agent.json (stake, entry price, opened-at,
  entry verdict, unrealised P&L at last price, stale marker) plus
  the track-record note; qualifies: "QUEUED — the desk opens this
  at the next cycle (~2h) if the verdict still qualifies. Nothing
  was ordered by this tap…"; refused: the failed conditions named
  (stance reasons) + the rules-don't-bend note. Unknown stance (no
  track record) prints NO slip — the previous honest message stays.

**Rule numbers — provenance, nothing invented.** The slip's numbers
are the paper agent's REAL locked rules from `tailscope/agent.py`.
`agentRules()` reads `stake_usd` / `take_profit_pct` /
`stop_loss_pct` live from api/agent.json's exported `rules` when
they are numbers (today: 100 / 50 / −30); the score gates exist in
the export only as prose, so they remain constants mirroring
agent.py (OPEN_MIN_SCORE 70, CLOSE_SCORE_FLOOR 50, with
STAKE_USD 100 / TP +50 / SL −30 as fallbacks). A test pins the
app.js constants to the agent.py source text and to the exported
agent.json values, so the slip cannot drift from the desk.

Kept intact: both execute buttons; the self-execute side and its
round-8 Jupiter query-format link + GeckoTerminal fallback; all
element ids (the slip adds none — it renders inside the existing
exec-reveal); textContent-only rendering (the JSON block included);
reduced-motion (the stamp is a static rotation, no animation);
responsive (JSON scrolls horizontally inside its block; the kicker
reserves room for the stamp).

## Tests (fix round 9)
- `python3 -m unittest discover -s tests` → **149 tests, OK**
  (145 + 4 new in `TestDesign9OrderSlip`).
- New coverage: slip wiring + styles (kicker text, helpers, stamp
  classes, JSON-as-text construction); rule-number provenance
  (app.js constants == agent.py source == exported agent.json);
  node-level helpers — `agentRules` payload-vs-fallback + stake
  override, `orderInstruction` carries the real pair / stake /
  thresholds, `orderTicket` deep-checked + JSON-round-tripped for
  all three branches (+ UNKNOWN with no payload), `orderChecks`
  pass/fail/cycle statuses with actual label/score/flags named,
  `orderSlip` agreeing with `agentStance`; real-export sweep —
  every live verdict's ticket status equals its stance kind and the
  printed stake is the exported one.
- Render suite: new `slip` mode boots three fixture pools and
  clicks the agent button on each — open (POSITION OPEN stamp,
  HELD BY THE DESK with the fixture P&L, ticket parses and matches
  the verdict field-for-field), qualifies (QUEUED + "Nothing was
  ordered by this tap", no held block), refused with an XSS pair
  name (ORDER REFUSED, failures named, the name inert text in the
  instruction, ticket parses, no SCRIPT/IMG created). The `xss`
  mode now also clicks the agent button on the real malicious
  fixture (AVOID / 12.5 / WASH_SIGNATURE): refused slip, name inert.
  All six modes green (xss / badindex / empty / nav / front / slip).
- `node --check site/assets/app.js` → clean. Local serve smoke
  test: `/`, both assets, index/agent/autopsy/api JSON, api README,
  and the top verdict's verdict + history files all 200.

## Honest limits (unchanged)
- Still no headless browser on the VM: the slip's stamp overlap,
  JSON scroll and narrow-screen layout are verified by
  construction + CSS rules + the DOM-stub render tests, not by
  screenshot. The owner's phone click-through remains the final
  visual gate.

## Fix round 10 — full-audit fixes (AUDIT-fullsite.md F1–F10)

Every finding of the full-site audit is fixed; each maps below.
Suite: 158 tests green (149 baseline + 9 new), `node --check`
clean, local serve smoke all 200 (and an unknown pool returns the
host 404 the corrected docs now describe).

- **F1 (MEDIUM) rotated-out pool dead-ends → archived detail.**
  `renderDetail` now falls back, when the verdict file 404s (or
  resolves not-ok), to the pool's history file: the detail renders
  from the LATEST history entry under a dashed banner — "OFF THE
  CURRENT WIRE — last verdict on file" — with the full history
  timeline. The executor panel works off the same archived
  verdict: an open position in agent.json renders the slip as
  POSITION OPEN with the ticket carrying `basis:
  "last_filed_verdict"` and a printed basis note; a gates-passing
  archived verdict is explicitly NOT QUEUED (the desk acts only on
  the current snapshot; stamp reads OFF THE WIRE). Neither file →
  the honest "Pool not found" stays. Probed on real data: all 19
  rotated-out open positions now resolve, and every history last
  entry carries all fields the detail needs. Regression: render
  mode `archived`.
- **F2 (MEDIUM) malformed hash bricks boot → guarded decode.**
  `route()` wraps `decodeURIComponent` in try/catch; an
  undecodable pool hash is treated as an unknown route and lands
  on the front, so the boot fetches always run. Regression:
  render mode `badhash` boots on `#/pool/%E0%A4%A` and asserts
  data loads and navigation still works.
- **F3 (MEDIUM) README error-body promise → corrected docs.**
  The export README (template in `tailscope/export_api.py` +
  exported `site/api/README.md`, kept identical) now states the
  static export returns the host's HTTP 404 for unknown pools;
  the JSON error body exists only in the dynamic API
  (`tailscope/api.py`) run as a live service. No behaviour change.
- **F4 (MEDIUM) front staleness → honest dateline + tape label.**
  New pure helper `snapshotStale` (same 12h `DECAY_STALE_MS`
  threshold as the screener). `renderDateline()` prints "LAST
  PRINTED <age>" in the dateline once the index lands; past the
  threshold the wire status switches WIRE OPEN → WIRE QUIET (red,
  `#dateline-cycle.wire-quiet`) and the tape label (now
  `#tape-label`) reads "THE TAPE — LAST PRINTED <age> · THE WIRE
  HAS BEEN QUIET". No snapshot timestamp → no age printed.
  Regressions: helper branch tests + render mode `frontstale`
  (fresh branch stays covered by mode `front`).
- **F5 (LOW) detail fetch race → sequence guard.** `renderDetail`
  takes a monotonically increasing token (`detailSeq`); every
  async resolution checks it before touching the DOM, so a slow
  chain for a previous pool can never overwrite the current one.
- **F6 (LOW) slip wording → agent.py verbatim.** The INSTRUCTION
  no longer says "immediately" (the word is gone from app.js):
  exits are "evaluated only when a scoring cycle runs (about
  every 2h)", in the code's priority order (red flag → decay →
  TP/SL), and the decay exit is the full rule — label WEAK /
  AVOID / INSUFFICIENT_DATA OR score below the floor. The JSON
  ticket mirrors it: `exit.evaluated: "at_cycle"` +
  `exit.decay_labels: ["WEAK","AVOID","INSUFFICIENT_DATA"]`
  alongside the existing floor/TP/SL fields.
- **F7 (LOW) track lede → all four gates.** The lede now reads
  "STRONG with a score of at least 70, zero red flags and a valid
  price" — matching agent.py and the README.
- **F8 (LOW) README count claim → scoped.** The envelope sentence
  now covers list/history only; a single-verdict response is "the
  same envelope without `count`, the verdict itself under
  `verdict`".
- **F9 (COSMETIC) "-$0.00" → sign dropped at zero.** `fmtMoney`
  normalises any value rounding to 0.00 to an unsigned "$0.00"
  (`fmtSignedMoney` inherits it).
- **F10 (COSMETIC) "Today's verdicts" → "Verdicts on the wire".**
  The screener H1 no longer claims a calendar day; the freshness
  line beneath it still prints the exact snapshot time.

Harness note: the DOM stub in tests/render_test.js gained a
faithful `classList.toggle` (real browsers have it; its absence
made the new dateline code throw inside the stub only).

## Fix round 11 — desktop-mode compatibility

Owner's verdict after click-testing the live front in phone
desktop mode (and a large-scale webview): INCOMPATIBLE — the
headline ("The tape never lies. Plenty of tickers do.") collapsed
downward into ~5 lines, the dateline shattered mid-phrase
("LAST PRINTED 54M" / "AGO"), the masthead wrapped to two lines,
the tagline's word gaps stretched, and a void still pooled above
the footer on his tall phone. All five fixed; ONLY front CSS +
tests changed. Not pushed (ORYN's step).

- **1. Headline collapse (the headline defect).** Two causes
  compounded: the stamp's `padding-right: 7rem` sat inside the
  headline measure at ALL widths, and the type steps were
  aggressive (2.35 / 2.9 / 3.4rem) — at desktop-mode widths and
  text scales the measure strangled and the two headline lines
  wrapped to five. Fix: the padding is now scoped below 768px
  (base rule unchanged); at >=768px it comes off
  (`padding-right: 0`) and the headline instead takes
  `max-width: 12em`, leaving clear space at its right inside the
  hero — where the stamp already anchors (`.hero` is the
  positioning context, stamp top-right). Steps reduced:
  headline 2.35 / 2.65 / 3.0rem.
- **2. Dateline shattering.** The three dateline segments are now
  atomic — `.dateline > span { white-space: nowrap; }` — over the
  existing `flex-wrap: wrap` container, so the row wraps only
  BETWEEN segments, never inside "LAST PRINTED 54M AGO" (which
  lives inside the left segment's `#dateline-cycle`). The
  dateline font (0.72rem) never steps up at the width
  breakpoints (test-asserted: no `.dateline` rule in either
  width media block).
- **3. Tagline stretch.** No `text-align: justify` existed in the
  stylesheet, but nothing pinned the tagline's alignment either;
  it (and the masthead) now carry explicit `text-align: left`,
  the tagline's letter-spacing drops 0.14em -> 0.13em, and
  justified alignment is banned stylesheet-wide (test-asserted
  absence).
- **4. Masthead wrap.** Steps reduced 1.85 / 2.3 / 2.9 ->
  1.85 / 2.15 / 2.6rem; the nameplate already uses the full
  content width.
- **5. Tall-phone void.** A `@media (min-height: 800px)` block
  grows the section gaps modestly (hero padding-top 30->44px,
  tape margin 26->36px, story margins 26/30->34/40px, lower fold
  38->54px, edition box bottom 36->46px), and the 1100px block
  grows hero/fold gaps a step (38/48px), so leftover space splits
  into breathing room between sections instead of one hole above
  the pinned footer. Subtle on purpose.

**Width math** (root 16px; Fraunces 900 average advance taken at
a conservative 0.62em worst case for mixed-case text):
- Masthead "TailScope Ticker Bureau" = 23 chars -> ~14.3em of
  text. Content boxes: 768px viewport -> front-main 768 wide
  minus 2x34px padding = 700px = 43.75em (one-line fit cap
  3.06rem); 980px viewport (desktop-mode phone) -> width capped
  at 920, content 852px; >=1100px -> 1040 minus padding = 972px
  = 60.75em (cap 4.26rem). Chosen steps print ~492px @768
  (2.15rem; 70% of the box, 639px even under 1.3x text scaling)
  and ~595px @1100 (2.6rem) — one line at 768, 980 and desktop,
  with >=29% headroom everywhere.
- Headline lines are separate blocks: "The tape never lies."
  20 chars @900, ~0.58em avg -> 11.6em; "Plenty of tickers do."
  21 chars italic 600, ~0.54em avg -> 11.3em. Both < the 12em
  measure, so each stays on ONE line at >=768. Stamp clear
  space right of the capped headline: 700 - 12em x 2.65rem =
  191px @768 (stamp ~140px) and 972 - 12em x 3.0rem = 396px
  @1100.

**Tests** — `TestDesign11DesktopModeCompat` (6 new; suite 158 ->
164, all green): stamp padding scoped below 768 (7rem in the
base rule, `padding-right: 0` + `max-width: 12em` in the 768
block); step sequences exactly [1.85, 2.15, 2.6] / [2.35, 2.65,
3.0] and at or below caps; the width math above as executable
assertions; dateline segments nowrap + no `.dateline` in either
width block; no justified alignment anywhere + tagline
letter-spacing <= 0.13em + explicit left alignment; the
min-height block exists and grows the lower-fold gap. One
round-6 assertion updated (desktop headline step 3.4 -> 3.0rem).
`node --check` clean; local serve smoke: /, both assets, all API
JSON, README, top verdict + history all 200.

**Kept intact:** every prior round — nav layers, `[hidden]`
guard, hashchange-first + safeInit boot, the big tape and its
data path, the order slip, dateline derivation + staleness, the
lower fold, and the reduced-motion block (the choreography gains
no new transforms on tappables; the tall-screen block changes
spacing only).

**Honest limits (unchanged):** still no headless browser on the
VM — the one-line fits rest on the character math above (now
encoded as test assertions) plus CSS construction; the owner's
desktop-mode click-through remains the final visual gate.

---

## Fix round 12 — real-data matrix (USDC pairs, micro-prices, quote-aware links)

Owner's catch: the round-10 audit was fixture-blind — "pair USDC
ga kebaca". This round audited the REAL exports pool by pool and
fixed what the matrix found. Full record: `AUDIT-matrix.md`.

**The matrix (new permanent harness).** `tests/render_test.js`
mode `matrix` boots app.js against the real `site/api/` exports
(fetch stub serves disk): front, screener over all 40 verdicts,
detail + self-execute + order slip for all 40 wire pools, track
record over all 39 open positions, archived details + slips for
all 121 rotated-out pools, autopsy. Per render it cross-checks
text anomalies, price formats, Jupiter sell/buy mints vs the
pool's real quote/base (ground truth from the raw GeckoTerminal
caches), slip stance + ticket vs agentStance, decay stage vs
verdict_at, section presence, timeline counts. Pre-fix run: **24
findings, one class**; post-fix strict run: **0 findings**, now
wired as a permanent test (`MATRIX_STRICT=1`).

**Finding M1 — quote-blind self-execute (20 pools).** Every
Jupiter link sold WSOL. Wire offenders: STONK/USDC, Bonk/USDC,
TRUMP/USDC (USDC), SI/NVDAx (NVDAx), BUFFETT/BRK.Bx, Warren/BRK.Bx
(BRK.Bx), HOLDCO/PUMP (PUMP); rotated offenders incl. master/USDC
and the SPCX-quoted pools. Root cause: `PoolSnapshot` always
parsed the quote mint from GeckoTerminal, but the `Verdict`
dropped it, so no export carried it. The reveal copy compounded
it by naming SOL for every pool.

**Pipeline fix.** `Verdict` gains `quote_token_address` +
`quote_symbol` (Optional, defaulted — old snapshots without them
still parse; `score_pool` populates both, symbol derived from the
pair name's quote side since the payload has no token table).
Export README documents both fields. Stored history backfilled
from the raw caches (320 verdict entries, 161/161 pools; identity
fields only). Wire re-scored from cache through the fixed
pipeline: quote fields on all 40; the only score movement was
three pools gaining exactly the 15-pt INFANT_PUMP penalty expiry
(BORK 45.73->60.73, wind 42.76->57.76, MONKEY 4.23->19.23 — clock
behaviour, same as any cycle). **The agent was not run:
agent.json is identical beyond `generated_at`; the ledger is
untouched.**

**Front-end fix.** `jupiterUrl(base, quote)` sells the pool's
actual quote mint, WSOL fallback for missing/malformed quotes
(pre-round-12 behaviour preserved for old data); the archived
path passes the history entry's own quote mint; the reveal copy
names the real quote symbol (`quoteSymbol()` helper: exported
field, else pair-name side, else SOL).

**Micro-prices — premise checked, one latent fix.** The brief's
"$0.00 price" defect does NOT reproduce: `fmtPrice` was already
adaptive (3 significant figures below a cent) at every price
render site — all 78 position prices verified, Bonk's 2.17e-06
prints `$0.00000217`. The rule is now documented in code and
pinned by the strict matrix. The one same-class gap the matrix
pass found by inspection: `fmtUsd` rounded sub-cent reserves to
"$0.00" — no current pool in the danger band (min non-zero
reserve $0.9511), fixed anyway with the same significant-figure
branch; exactly-zero still prints "$0.00".

**Tests — suite 164 -> 170, all green.** New: exact USDC Jupiter
URL regression (STONK mint + `sell=EPjFWdd5…TDt1v`); helpers
extended (quote URL, garbage/missing-quote fallback, quoteSymbol,
fmtUsd micro/zero/normal); export quote-field integrity over
index + per-pool + all history files; the strict real-data
matrix as a permanent test; pipeline quote carriage in
test_tailscope (USDC carried, SOL carried, unseparated name ->
symbol None, mint still carried). `node --check` clean on
app.js + render_test.js; local smoke 200s across /, assets, API
JSONs, README, USDC verdict + rotated history files.

**Kept intact:** every prior round — textContent-only rendering,
[hidden] guard, nav layers, slip rules pinned to agent.py,
reduced-motion, desktop-mode CSS. Presentation/export only: no
agent decision logic changed anywhere.

## Fix round 13 — data sanity (pair dedupe, zero-reserve, name sanitization)

Owner's catch: the wire listed "MONKEY / SOL" three times and one
verdict was literally named "[invalid] / SOL" — the round-12
matrix verified rendering, not data sanity. Full record:
`AUDIT-matrix.md` ("Round 13 — data sanity").

**Fixes (pipeline level; scoring/agent rules untouched).**
(1) Wire selection in `VerdictStore._latest_verdicts`
(`tailscope/api.py: _wire_select`): zero-reserve pools never
enter the wire, and each (base, quote) pair appears once —
highest reserve wins; stored snapshots and history keep every
pool, and the winner's content is byte-faithful. (2) Name
sanitization at intake (`tailscope/models.py:
sanitize_pair_name`, wired into `PoolSnapshot.from_api_pool`;
symbols from the payload's `included` table via
`fetch.pools_from_payload`): an empty or bracketed-placeholder
name side falls back to the payload symbol, else the truncated
mint — "[invalid] / SOL" is now "97Qzrn… / SOL". The 2 stored
history entries were backfilled identity-only (name field only,
diff-proven). (3) Permanent gate `tests/test_data_sanity.py`
over the real exports: no duplicate pairs, no zero reserves, no
placeholder names (index + per-pool + latest history entries),
every open position resolves.

**Result.** Exports regenerated (agent NOT run): wire 40 → 38;
MONKEY survivor `FyW3vsud…` at 81.24 / $12,792.58 unchanged;
losers keep history files only; `agent.json` + ledger untouched;
all 39 positions resolve. Suite 170 → **186, all green** (strict
matrix findings=0 over the new exports); `node --check` clean;
smoke 200s incl. both loser history files, loser verdict files
correctly 404.

## Fix round 14 — held-pool coverage + missing-pool fallback

Owner-ordered from the main chat. Diagnosis (verified there from the
live API, snapshot 2026-12-03T03:33:11Z): of 57 open paper positions,
38 were stale and 34 sat frozen exactly at entry
(`last_price_at == entry_at`, the oldest from 2 Dec 17:31 UTC), with
only 2 CLOSEs ever. Root cause: each cycle scored only the 40
discovery pools; a held pool that rotated out of the feeds received
no fresh price and no fresh verdict, so NO close trigger could ever
fire — TP/SL need a price, red-flag/decay closes need a verdict, and
rotated pools were never re-scored into INSUFFICIENT_DATA either.
Desk math was clean; this was a coverage/lifecycle gap.

**Fix 1 — held pools are always scored** (`tailscope/fetch.py`,
`tailscope/run.py`). Every live run now re-fetches every pool with
an open position, by address, IN ADDITION TO the discovery quota:
`fetch_pools_by_addresses` uses GeckoTerminal's multi-pool endpoint
in 30-address chunks, falls back to the single-pool endpoint per
address when a chunk fails, caches under the name `held_pools` with
one batch timestamp (so the agent's price index resolves held
verdicts exactly like discovery ones), and reports the addresses
GeckoTerminal did not return. A cycle in which NOT ONE held pool
could be fetched raises FetchError — an outage must not age every
position toward a forced close. The held set comes from the agent
ledger itself (`run.held_pool_addresses`, via the agent's own
loader/derivation); a corrupt ledger fails the run loudly. Held
snapshots are scored into the SAME verdict file as discovery
(discovery wins address collisions, per fetch_all precedence).
`--no-fetch` rebuilds held coverage from the newest cached
held-pool stamp group.

**Index-semantics decision.** Held verdicts are full citizens of
the snapshot and of the wire: they pass through the existing
`_wire_select` (zero-reserve drop + pair dedupe), so the screener
cannot gain duplicate pairs, the agent reads them from the snapshot
directly, and a held pool's detail page serves its CURRENT verdict
instead of the archived fallback. The index is every market the
bureau currently stands behind, not only this cycle's discoveries;
the export README states this.

**Fix 2 — missing-pool fallback** (`tailscope/agent.py`). The
ledger gains a persistent `missing_cycles` counter per pool. A held
pool ABSENT from a snapshot was — under coverage — genuinely not
fetched/scored that cycle, so the streak increments; a pool that IS
scored resets it (a scored-but-priceless verdict is not an absence:
the position still holds stale, as before). At 3 consecutive
absences the position closes through the existing verdict_decay
path — label INSUFFICIENT_DATA, score 0.0 — at its last known price.
No new close path was invented; the locked OPEN/CLOSE rules, the
priority order, the $100 stake and the scoring formula are
untouched.

**First run under the new rules** (2026-12-03 05:42 UTC; full
record in AUDIT-matrix.md "Round 14"): coverage fetched 60/60 held
pools (45 beyond discovery, 0 missing); the snapshot scored 85
pools. Before: 60 open / 5 closed, realised −$79.80, equity
$9,864.10. After: 43 open / 28 closed, realised +$292,785.93,
equity $302,575.00 — with one artifact flagged below. 23 positions
closed by real triggers on fresh verdicts (16 red_flags, 7
stop_loss), 37 held positions were repriced and remain open, 6 new
positions opened under the locked rules, 0 closes needed the
missing-pool fallback, and `missing_cycles` stands empty.

**⚠ Artifact the owner must see.** MONKEY / SOL (FyW3vsud…) closed
on red_flags at GeckoTerminal's printed price $0.146645 for a
+$293,018.45 paper P&L. The print is genuine — cross-checked on the
single-pool endpoint — but the pool had RUGGED: reserve
$12,792.58 → $0.0069, verdict 81.24 STRONG → 25.66 AVOID
(THIN_LIQUIDITY_CHURN + EXTREME_PRICE_MOVE). $0.146645 is the
residual ratio of a drained pool, not a realisable exit: nobody
could sell $100 into a pool holding less than a cent. The close
followed the locked rules at the snapshot's own price, the ledger
entry stands (append-only), and the verdict history showing the
collapse is exported alongside it. Excluding that one print, this
run's realised is −$152.72 and the desk's honest equity is
≈ $9,556.55. Whether a future round adds a realisability guard
(e.g. settling reserve-collapsed closes at the last liquid mark)
is a rules decision for the owner — it was NOT improvised here.

**Gate.** `tests/test_staleness.py` (see AUDIT-matrix.md) asserts
over the real exports that no open position is absent from the
latest snapshot's scored set and none is frozen at entry past its
opening cycle; `tests/test_held_coverage.py` pins the fetch
fallback chain and the 3-cycle INSUFFICIENT_DATA close in fixtures.
Suite 186 → **199, all green** (the staleness gate failed on the
frozen exports before the run and passes after); `node --check`
clean; smoke 200s incl. a held pool's verdict + history files.

## Fix round 15 — realisability guard

Owner decision (Musa): combine the last-liquid price with $0 — in
a rug, liquidity slides from thin to 0, so the realisable exit
slides from the last liquid price down to $0 with it. The guard
lives at the agent's single price-use layer
(`tailscope/agent.py: realisable_price()`): with reserve >= the
$1,000 floor a print is honoured in full; below the floor, exits
and open-position marks settle at `last_liquid_price ×
current_reserve / last_liquid_reserve` (last liquid = most recent
snapshot with reserve >= floor and a usable cached price), or $0
when the pool has no liquid snapshot in its history. Locked
triggers, priority, stake and scoring are untouched — triggers
still fire on prints; the guard only prices the settlement.

Pre-guard damage is corrected append-only: 11 closes had settled
below the floor, 10 received CORRECTION entries (total
−$294,518.81). MONKEY / SOL settles at $2.698e-11 — corrected P&L
−$100.00 against the booked +$293,018.45 (correction
−$293,118.45); its closed record now shows `pnl_as_booked_usd`
and `printed_exit_price` beside the settled figures. Desk after
corrections + one re-run cycle: 41 open / 34 closed, realised
−$1,809.11, equity $7,894.59 — the $302,575.00 phantom is gone.
Full narrative + before/after table: AUDIT-matrix.md "Round 15".
Gate: `tests/test_realisability.py`; suite 199 -> 209, all green.
