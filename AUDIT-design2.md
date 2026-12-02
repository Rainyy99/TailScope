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
