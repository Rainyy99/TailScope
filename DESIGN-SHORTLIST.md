# TailScope — Design shortlist (Musa, 3 Dec 2026 01:54 WIB)

From the first 10 mockup themes, KEPT for further consideration:
- **#4 Solar Observatory** — deep-space elegant; gold + teal; verdict = star measured by magnitude; autopsy = star gone dark.
- **#5 Naturalist Field Journal** — LIGHT paper theme; ink + specimen stamps (rotated STRONG/AVOID), handwritten pencil annotations (blue bull / red bear); verdict = species, mimics = fake demand.
- **#8 Specimen Lab** — LIGHT clinical lab; verdict rows as test tubes filled to score height; hazard-orange stripes; autopsy synergy strongest (autopsy is literally a lab product).

Discarded: #1 Bioluminescent Deep, #2 Neon Night Market, #3 CRT Arcade Terminal, #6 Casino Floor, #7 Cyberpunk Rain, #9 Magma Forge, #10 Blueprint Table.

Standing structure decisions (Musa, same night):
- Front page does NOT lead with the main feature: story/hero first, screener below.
- Add an agent prompt ("Command the agent") on the front: user command → agent parses → paper execution into the public ledger, or a Jupiter deep-link the user signs (no custody, ever).
- Mockup-first workflow: no implementation on the live site until Musa picks a theme.

Round 2 themes (#11–#20) presented 3 Dec 2026, awaiting Musa's shortlist/pick.
Mockups for all 10 built and delivered in chat 3 Dec 2026 ±01:56 WIB:
#11 Airport Split-Flap Board, #12 NASA Mission Control (GO/NO-GO), #13 Detective Case Board,
#14 Weather Station, #15 CCTV Surveillance Room, #16 Bauhaus Poster, #17 The Long Tail Gazette,
#18 Ticker Tape 1920s, #19 Steampunk Instruments, #20 Lighthouse Coast Watch.
Awaiting Musa's keep/discard on round 2.

## DECISION (Musa, 3 Dec 2026 01:58 WIB): **#18 Ticker Tape 1920s WINS.**
- Final theme for the TailScope front end: 1920s ticker-tape bureau — cream paper, black ink,
  live scrolling tape strip, mono wire copy, green/red tape arrows, verdicts "off the wire",
  autopsy = clippings filed.
- **BUILD ON HOLD** — Musa's words: "jangan langsung bikin". Do NOT implement until he says go.
- Round-1 shortlist (#4/#5/#8) and all other themes are backups only, superseded by this pick.

## FLOW SPEC (Musa, 3 Dec 2026 01:59 WIB) — applies to the #18 build when it starts:
1. **Front page is CLEAN**: branding + story only, NOTHING feature-related on it.
   The only action is one button: **"Explore verdict"**.
2. **Verdict section**: the user picks ONE token from the verdict list.
3. **Execution choice** (per picked token): the user chooses —
   (a) **execute it themselves** → Jupiter deep-link, user signs in their own wallet; or
   (b) **the agent executes** → paper execution into the public ledger (agent never holds keys).
No prompt/command bar in this spec — the earlier "command the agent" idea is superseded by
the pick-token → choose-executor flow above.
