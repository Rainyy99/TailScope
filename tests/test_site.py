"""Unit 3 smoke tests: static site integrity + rendering safety.

Covers the AUDIT-unit3 failure paths that can be checked headlessly:
- every verdict in site/api/index.json has its verdict + history files,
  and the envelopes agree with the index;
- every local reference in index.html resolves to a real file in site/;
- app.js passes `node --check`;
- app.js contains NO innerHTML usage (the XSS contract: API strings are
  rendered only via textContent);
- the exported helpers neutralise a malicious fixture verdict and the
  client-side decay math matches tailscope.scoring.decay_status.
"""
import json
import re
import shutil
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SITE = ROOT / "site"
API = SITE / "api"
APP_JS = SITE / "assets" / "app.js"
INDEX_HTML = SITE / "index.html"
FIXTURE = ROOT / "tests" / "fixtures" / "xss-verdict.json"
NODE = shutil.which("node")


def load_json(path):
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


class TestApiTreeIntegrity(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.index = load_json(API / "index.json")

    def test_index_shape(self):
        self.assertTrue(self.index["ok"])
        self.assertIsInstance(self.index["verdicts"], list)
        self.assertEqual(self.index["count"], len(self.index["verdicts"]))

    def test_every_verdict_has_detail_and_history_files(self):
        for verdict in self.index["verdicts"]:
            addr = verdict["pool_address"]
            vpath = API / "verdicts" / f"{addr}.json"
            hpath = API / "history" / f"{addr}.json"
            self.assertTrue(vpath.is_file(), f"missing verdict file for {addr}")
            self.assertTrue(hpath.is_file(), f"missing history file for {addr}")
            detail = load_json(vpath)
            self.assertTrue(detail["ok"])
            self.assertEqual(detail["verdict"]["pool_address"], addr)
            self.assertEqual(detail["verdict"]["score"], verdict["score"])
            history = load_json(hpath)
            self.assertTrue(history["ok"])
            self.assertEqual(history["pool_address"], addr)
            self.assertGreaterEqual(len(history["history"]), 1)

    def test_no_orphan_detail_files(self):
        addrs = {v["pool_address"] for v in self.index["verdicts"]}
        # verdicts/ serves CURRENT verdicts only: a file for a pool that
        # rotated out of the latest snapshot would be a stale verdict
        # masquerading as current — strictly forbidden.
        for path in (API / "verdicts").glob("*.json"):
            self.assertIn(path.stem, addrs, f"orphan file {path}")
        # history/ is the living timeline (unit 2 design): it legitimately
        # covers every pool EVER scored, including pools that rotated out
        # of the latest snapshot — that history is the track-record /
        # autopsy substrate and must NOT be deleted.  Each history file
        # must still be self-consistent (own address, ok envelope).
        for path in (API / "history").glob("*.json"):
            payload = load_json(path)
            self.assertTrue(payload["ok"], f"bad history file {path}")
            self.assertEqual(payload["pool_address"], path.stem)


class TestSiteReferences(unittest.TestCase):
    def test_html_references_resolve(self):
        html = INDEX_HTML.read_text(encoding="utf-8")
        refs = re.findall(r'(?:href|src)="([^"]+)"', html)
        self.assertTrue(refs, "no references found in index.html")
        for ref in refs:
            if ref.startswith(("#", "http://", "https://", "mailto:")):
                continue
            target = (SITE / ref).resolve()
            self.assertTrue(target.is_file(), f"unresolved reference: {ref}")

    def test_fetch_targets_exist(self):
        js = APP_JS.read_text(encoding="utf-8")
        self.assertIn("api/index.json", js)
        self.assertTrue((API / "index.json").is_file())
        self.assertTrue((API / "verdicts").is_dir())
        self.assertTrue((API / "history").is_dir())

    def test_no_external_assets(self):
        # Design2 (Ticker Tape): the page loads Google Fonts (with system
        # fallbacks) and links out via ordinary anchors (repo, Jupiter —
        # the latter built in app.js). What stays forbidden: external
        # ASSETS (link/script/img) from anywhere except Google Fonts,
        # and any CDN reference in the CSS.
        html = INDEX_HTML.read_text(encoding="utf-8")
        css = (SITE / "assets" / "style.css").read_text(encoding="utf-8")
        for tag in re.findall(r"<(?:link|script|img)\b[^>]*>", html):
            m = re.search(r'(?:href|src)="([^"]+)"', tag)
            if m and m.group(1).startswith(("http://", "https://")):
                self.assertTrue(
                    "fonts.googleapis.com" in m.group(1)
                    or "fonts.gstatic.com" in m.group(1),
                    f"external asset not from Google Fonts: {tag}")
        self.assertNotIn("//cdn", css)
        self.assertNotIn("url(http", css)
        self.assertNotIn("@import", css)


@unittest.skipUnless(NODE, "node not available")
class TestJsSafety(unittest.TestCase):
    def run_node(self, script):
        proc = subprocess.run(
            [NODE, "-e", script], capture_output=True, text=True, timeout=30
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        return proc.stdout

    def test_syntax_check(self):
        proc = subprocess.run(
            [NODE, "--check", str(APP_JS)], capture_output=True, text=True, timeout=30
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)

    def test_no_innerhtml_anywhere(self):
        # Property-usage patterns only: the word "innerHTML" appears in
        # app.js's header comment (documenting the ban), which is fine.
        js = APP_JS.read_text(encoding="utf-8")
        for pattern in (r"\.innerHTML\b", r"\.outerHTML\b",
                        r"insertAdjacentHTML", r"document\.write",
                        r"\.insertAdjacentText"):
            self.assertIsNone(re.search(pattern, js),
                              f"forbidden DOM sink used: {pattern}")
        # And every dynamic text insertion must go through textContent.
        self.assertIn("textContent", js)

    def test_escape_and_helpers_on_malicious_fixture(self):
        script = f"""
        const app = require({json.dumps(str(APP_JS))});
        const fixture = require({json.dumps(str(FIXTURE))});
        const v = fixture.verdict;
        const esc = app.escapeHtml(v.name);
        if (esc.includes("<script") || esc.includes("<img")) throw new Error("escape failed: " + esc);
        if (!esc.includes("&lt;script&gt;")) throw new Error("expected escaped entities");
        for (const r of v.bull_reasons.concat(v.bear_points)) {{
          const e = app.escapeHtml(r);
          if (e.includes("<b>") || e.includes("<script")) throw new Error("reason escape failed");
        }}
        if (app.isValidPoolAddress(v.name)) throw new Error("malicious name accepted as address");
        if (!app.isValidPoolAddress(v.pool_address)) throw new Error("real address rejected");
        console.log("helpers-ok");
        """
        self.assertIn("helpers-ok", self.run_node(script))

    def test_headless_render_modes(self):
        # Full app.js boot under a DOM stub (tests/render_test.js):
        # xss = malicious fixture renders as inert text + 404/invalid
        # address states; badindex = malformed JSON degrades to an
        # error box; empty = empty store shows the empty state.
        script = str(ROOT / "tests" / "render_test.js")
        for mode, marker in (("xss", "render-xss-ok"),
                             ("badindex", "render-badindex-ok"),
                             ("empty", "render-empty-ok"),
                             ("nav", "render-nav-ok"),
                             ("front", "render-front-ok")):
            proc = subprocess.run([NODE, script, mode],
                                  capture_output=True, text=True, timeout=30)
            self.assertEqual(proc.returncode, 0, f"{mode}: {proc.stderr}")
            self.assertIn(marker, proc.stdout)

    def test_jupiter_url_and_money_helpers(self):
        # Unit 4: the Jupiter deep-link is built ONLY in app.js (the
        # no-external-assets rule keeps https:// out of index.html), and
        # only for a valid base58 base token address.
        script = f"""
        const app = require({json.dumps(str(APP_JS))});
        const good = "So11111111111111111111111111111111111111112";
        const url = app.jupiterUrl(good);
        if (url !== "https://jup.ag/swap/SOL-" + good) throw new Error("bad url: " + url);
        if (app.jupiterUrl("<script>alert(1)</script>") !== null) throw new Error("xss addr accepted");
        if (app.jupiterUrl(null) !== null) throw new Error("null accepted");
        if (app.jupiterUrl("") !== null) throw new Error("empty accepted");
        if (app.fmtMoney(10010) !== "$10,010.00") throw new Error("fmtMoney: " + app.fmtMoney(10010));
        if (app.fmtMoney(-40.5) !== "-$40.50") throw new Error("fmtMoney neg");
        if (app.fmtSignedMoney(10) !== "+$10.00") throw new Error("fmtSignedMoney");
        if (!app.fmtPrice(0.0000000326).includes("3.26")) throw new Error("fmtPrice tiny: " + app.fmtPrice(0.0000000326));
        if (app.fmtPrice(0) !== "unknown") throw new Error("fmtPrice zero");
        console.log("unit4-helpers-ok");
        """
        self.assertIn("unit4-helpers-ok", self.run_node(script))

    def test_agent_json_exported(self):
        agent = load_json(API / "agent.json")
        self.assertTrue(agent["ok"])
        self.assertEqual(agent["kind"], "agent_track_record")
        self.assertTrue(agent["paper"])
        for key in ("starting_balance_usd", "cash_usd", "equity_usd",
                    "realised_pnl_usd", "trades", "win_rate_pct",
                    "open_positions"):
            self.assertIn(key, agent["summary"])
        self.assertIsInstance(agent["entries"], list)
        self.assertIsInstance(agent["open_positions"], list)
        self.assertIsInstance(agent["closed_positions"], list)
        meta = load_json(API / "api.json")
        self.assertEqual(meta["endpoints"]["agent"], "agent.json")

    def test_decay_thresholds_match_scoring_engine(self):
        # tailscope/scoring.py: fresh <15m, aging <2h, stale <12h, dead >=12h
        script = f"""
        const app = require({json.dumps(str(APP_JS))});
        const now = Date.parse("2026-12-03T12:00:00Z");
        const at = (mins) => new Date(now - mins * 60000).toISOString();
        const cases = [[1, "fresh"], [14, "fresh"], [15, "aging"], [119, "aging"],
                       [120, "stale"], [719, "stale"], [720, "dead"], [5000, "dead"]];
        for (const [mins, want] of cases) {{
          const got = app.decayStatus(at(mins), now);
          if (got !== want) throw new Error(mins + "m: got " + got + " want " + want);
        }}
        if (app.decayStatus(null, now) !== "dead") throw new Error("null verdict_at must be dead");
        if (app.decayStatus("not-a-date", now) !== "dead") throw new Error("bad date must be dead");
        console.log("decay-ok");
        """
        self.assertIn("decay-ok", self.run_node(script))


@unittest.skipUnless(NODE, "node not available")
class TestDesign2FrontAndExecutor(unittest.TestCase):
    """Design2 (Ticker Tape): the front view is brand + story + ONE
    button; the executor panel and its agent-stance logic live on the
    detail view and are derived from the real exported data shapes."""

    def test_front_view_has_no_feature_markup(self):
        html = INDEX_HTML.read_text(encoding="utf-8")
        start = html.index('id="view-front"')
        end = html.index('id="view-app"')
        front = html[start:end]
        # No feature machinery in the front template: no screener grid,
        # no freshness line, no stats, no track/autopsy containers,
        # no filter controls, no prompt/command bar.
        for marker in ("verdict-grid", "freshness-line", "stat-card",
                       "track-body", "autopsy-body", "label-filters",
                       "sort-select", "screener-status", "command"):
            self.assertNotIn(marker, front, f"feature markup on front: {marker}")
        # Exactly one action, and it routes to the screener.
        self.assertIn("Explore verdicts", front)
        self.assertIn('href="#/verdicts"', front)
        self.assertEqual(front.count('class="explore-btn"'), 1)
        # The front footer is only the data credit + repo link.
        self.assertIn("Data by CoinGecko API", front)
        self.assertIn("github.com/Rainyy99/TailScope", front)
        # The tape carries brand lines only — no score-shaped numbers.
        tape = html[html.index('class="tape"'):start]
        self.assertIn("THE TAPE NEVER LIES", tape)
        self.assertIsNone(re.search(r"\d{2}\.\d{2}", tape),
                          "score-like number found on the front tape")

    def test_executor_panel_wired_in_app_js(self):
        js = APP_JS.read_text(encoding="utf-8")
        self.assertIn("Who executes?", js)
        self.assertIn("I'll execute it myself", js)
        self.assertIn("Let the agent execute", js)
        self.assertIn("agentStance", js)
        # Bands are reachable from the app view nav, not the front.
        html = INDEX_HTML.read_text(encoding="utf-8")
        app = html[html.index('id="view-app"'):]
        for target in ('href="#how"', 'href="#track"',
                       'href="#autopsy"', 'href="#api"'):
            self.assertIn(target, app)

    def test_agent_stance_branches_on_real_data(self):
        # Data-driven over the REAL exports: an open position must read
        # as "open"; a STRONG/≥70/no-flag verdict with no open position
        # as "qualifies"; anything failing a gate as "refused" with at
        # least one named reason; a missing track record as "unknown".
        script = f"""
        const app = require({json.dumps(str(APP_JS))});
        const agent = require({json.dumps(str(API / "agent.json"))});
        const index = require({json.dumps(str(API / "index.json"))});
        const openAddrs = new Set(agent.open_positions.map(p => p.pool_address));
        let checked = [];
        if (agent.open_positions.length > 0) {{
          const pos = agent.open_positions[0];
          const v = index.verdicts.find(x => x.pool_address === pos.pool_address)
                    || {{ pool_address: pos.pool_address, label: "STRONG", score: 90, red_flags: [] }};
          const s = app.agentStance(v, agent);
          if (s.kind !== "open" || !s.position || s.position.pool_address !== pos.pool_address)
            throw new Error("open branch failed: " + JSON.stringify(s));
          checked.push("open");
        }}
        const qual = index.verdicts.find(x => x.label === "STRONG" && x.score >= 70 &&
                                             (x.red_flags || []).length === 0 &&
                                             !openAddrs.has(x.pool_address));
        if (qual) {{
          const s = app.agentStance(qual, agent);
          if (s.kind !== "qualifies") throw new Error("qualifies branch failed: " + JSON.stringify(s));
          checked.push("qualifies");
        }}
        const bad = index.verdicts.find(x => !(x.label === "STRONG" && x.score >= 70 &&
                                               (x.red_flags || []).length === 0));
        if (bad) {{
          const s = app.agentStance(bad, agent);
          if (s.kind !== "refused" || !Array.isArray(s.reasons) || s.reasons.length === 0)
            throw new Error("refused branch failed: " + JSON.stringify(s));
          checked.push("refused");
        }}
        if (app.agentStance(qual || bad || index.verdicts[0], null).kind !== "unknown")
          throw new Error("unknown branch failed");
        checked.push("unknown");
        console.log("stance-ok:" + checked.join(","));
        """
        proc = subprocess.run([NODE, "-e", script], capture_output=True,
                              text=True, timeout=30)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("stance-ok:", proc.stdout)


@unittest.skipUnless(NODE, "node not available")
class TestDesign3FixesAndMenus(unittest.TestCase):
    """Fix round 3 (owner's phone review of the LIVE site):
    (1) the front view fills the viewport — no dead cream void;
    (2) the Explore button actually navigates — layered fix for the
        stuck-:hover tap trap, the [hidden]-vs-display:flex override,
        and boot-order fragility;
    (3) the app-view bands carry Ticker-Bureau department identities.
    All element ids from design2 must survive unchanged."""

    CSS = (SITE / "assets" / "style.css").read_text(encoding="utf-8") \
        if (SITE / "assets" / "style.css").exists() else ""

    def test_all_design2_ids_unchanged(self):
        html = INDEX_HTML.read_text(encoding="utf-8")
        for el_id in ("view-front", "view-app", "view-screener",
                      "view-detail", "freshness-line", "label-filters",
                      "sort-select", "verdict-grid", "screener-status",
                      "detail-status", "detail-body", "how", "track",
                      "track-status", "track-body", "autopsy",
                      "autopsy-status", "autopsy-body", "api"):
            self.assertIn(f'id="{el_id}"', html, f"id renamed/removed: {el_id}")

    def test_front_fills_viewport(self):
        css = self.CSS
        self.assertIn("100svh", css, "front must size to the small viewport height")
        # Round 4 restructure: the nameplate sits at the top of
        # .front-main and the HERO block (flex: 1 inside it) carries
        # the vertical centring in the remaining space.
        hero = re.search(r"\.hero\s*\{([^}]*)\}", css).group(1)
        self.assertIn("justify-content: center", hero,
                      "hero block must be vertically centred, not top-stuck")

    def test_hidden_attribute_always_wins(self):
        # #view-front is display:flex (ID specificity) — without this
        # guard the UA [hidden] rule loses and the front never hides.
        self.assertRegex(self.CSS, r"\[hidden\]\s*\{\s*display:\s*none\s*!important")

    def test_explore_button_tap_layers(self):
        css = self.CSS
        btn = re.search(r"\.explore-btn\s*\{([^}]*)\}", css).group(1)
        self.assertIn("touch-action: manipulation", btn)
        self.assertIn("-webkit-tap-highlight-color: transparent", btn)
        hover = re.search(r"\.explore-btn:hover\s*\{([^}]*)\}", css).group(1)
        self.assertNotIn("transform", hover,
                         "hover transform is the mobile first-tap trap")
        # No hover transform left on the other tap targets either.
        for sel in (r"a\.card:hover", r"\.exec-btn:hover"):
            block = re.search(sel + r"\s*\{([^}]*)\}", css).group(1)
            self.assertNotIn("transform", block, f"hover transform left in {sel}")
        # The anchor carries an id and app.js wires an explicit handler.
        html = INDEX_HTML.read_text(encoding="utf-8")
        self.assertIn('id="explore-btn"', html)
        js = APP_JS.read_text(encoding="utf-8")
        self.assertIn('getElementById("explore-btn")', js)

    def test_routing_registered_before_fetches(self):
        js = APP_JS.read_text(encoding="utf-8")
        hash_pos = js.index('window.addEventListener("hashchange", route)')
        sort_pos = js.index('els.sort.addEventListener')
        fetch_pos = js.index('fetchJson("api/index.json")')
        self.assertLess(hash_pos, sort_pos,
                        "hashchange must be registered before the sort listener")
        self.assertLess(hash_pos, fetch_pos,
                        "hashchange must be registered before any fetch")
        self.assertIn("safeInit(loadTrackRecord)", js)
        self.assertIn("safeInit(loadAutopsy)", js)

    def test_menu_department_identities(self):
        html = INDEX_HTML.read_text(encoding="utf-8")
        for marker in ("The Wire Desk", "How the Bureau Works",
                       "Intake Desk", "Evidence Room", "The Argument",
                       "Paper Desk", "The Morgue",
                       "Public Ledger", "Filed Clippings",
                       "Wire Service for Other Bureaus"):
            self.assertIn(marker, html, f"department identity missing: {marker}")
        # Five desks on the wire, numbered.
        self.assertEqual(html.count('class="step-num"'), 5)
        # Wire-service endpoints carry GET method tags.
        self.assertEqual(html.count('class="method-tag"'), 6)
        # The Argument is two opposing columns.
        self.assertIn("arg-cols", html)
        self.assertIn("arg-bull", html)
        self.assertIn("arg-bear", html)

    def test_menu_styles_present(self):
        css = self.CSS
        for marker in (".wire-kicker", ".band-kicker", ".arg-cols",
                       ".method-tag", "BALANCE", "FILED",
                       "clipping-empty", "perforation"):
            self.assertIn(marker, css, f"menu style missing: {marker}")


@unittest.skipUnless(NODE, "node not available")
class TestDesign4FrontRevision(unittest.TestCase):
    """Fix round 4 (owner-approved front mockup): newspaper nameplate
    with double rules + dateline, left-aligned drop-cap hero, the
    LATE EDITION slam stamp, the Explore button as a red ticket, a
    dynamic specimen slip (real top verdict only), a directory
    footer, and one orchestrated load choreography that
    prefers-reduced-motion disables completely. The round-3 layered
    navigation fixes must not regress."""

    CSS = (SITE / "assets" / "style.css").read_text(encoding="utf-8") \
        if (SITE / "assets" / "style.css").exists() else ""

    @classmethod
    def setUpClass(cls):
        html = INDEX_HTML.read_text(encoding="utf-8")
        cls.front = html[html.index('id="view-front"'):html.index('id="view-app"')]

    def test_nameplate_and_dateline_markup(self):
        front = self.front
        for marker in ("plate-rule-top", "plate-rule-bottom",
                       "front-tagline", "SOLANA CITY EDITION",
                       "PRICE: FREE", "LATE EDITION"):
            self.assertIn(marker, front, f"nameplate piece missing: {marker}")
        self.assertIn('id="dateline-cycle"', front)
        # The static dateline carries NO cycle number — the number is
        # derived from real history data by app.js, never baked in.
        self.assertIn(">WIRE OPEN<", front)
        self.assertNotIn("CYCLE", front)
        # Headline is two separately staggerable lines, story present.
        self.assertEqual(front.count('class="h-line'), 2)
        self.assertIn("The tape never lies.", front)
        self.assertIn("Plenty of tickers do.", front)

    def test_nameplate_double_rules_in_css(self):
        top = re.search(r"\.plate-rule-top\s*\{([^}]*)\}", self.CSS).group(1)
        self.assertIn("border-top: 5px", top)
        self.assertIn("border-bottom: 1.5px", top)
        bottom = re.search(r"\.plate-rule-bottom\s*\{([^}]*)\}", self.CSS).group(1)
        self.assertIn("border-top: 1.5px", bottom)
        self.assertIn("border-bottom: 5px", bottom)

    def test_specimen_slip_static_shell(self):
        # The slip exists in the template ONLY as an empty, hidden
        # anchor — its content is rendered by app.js from live data.
        m = re.search(r'<a class="specimen" id="specimen-slip"[^>]*>', self.front)
        self.assertIsNotNone(m, "specimen anchor missing from the front")
        self.assertIn("hidden", m.group(0), "specimen must start hidden")
        # No hard-coded score anywhere on the front (the tape rule,
        # extended to the whole front view): scores are data, and
        # data is rendered by JS or not at all.
        self.assertIsNone(re.search(r"\d{2}\.\d{2}", self.front),
                          "score-shaped number baked into the front template")
        # Front cleanliness stays strict: the ONLY new dynamic pieces
        # allowed are the specimen slip and the dateline cycle text.
        for marker in ("verdict-grid", "freshness-line", "stat-card",
                       "track-body", "autopsy-body", "label-filters",
                       "sort-select", "screener-status", "command"):
            self.assertNotIn(marker, self.front,
                             f"feature markup crept onto the front: {marker}")
        self.assertEqual(self.front.count('class="explore-btn"'), 1)

    def test_directory_footer(self):
        for marker in ("THE WIRE DESK", "THE PAPER DESK",
                       "PUBLIC LEDGER", "THE MORGUE",
                       "DATA BY COINGECKO API"):
            self.assertIn(marker, self.front, f"directory item missing: {marker}")
        # The exact-case CoinGecko credit + repo link survive.
        self.assertIn("Data by CoinGecko API", self.front)
        self.assertIn("github.com/Rainyy99/TailScope", self.front)
        directory = re.search(r"\.directory\s*\{([^}]*)\}", self.CSS).group(1)
        self.assertIn("border-top: 4px double", directory)

    def test_ticket_button_styles(self):
        btn = re.search(r"\.explore-btn\s*\{([^}]*)\}", self.CSS).group(1)
        self.assertIn("background: var(--red)", btn,
                      "the ticket is red at rest (approved mockup)")
        self.assertIn("box-shadow: 5px 5px 0 rgba(29, 26, 18", btn,
                      "the ticket keeps its hard ink shadow")
        # Round-3 tap hygiene survives the restyle.
        self.assertIn("touch-action: manipulation", btn)
        self.assertIn("-webkit-tap-highlight-color: transparent", btn)
        # Perforation inset down the ticket's left edge.
        perf = re.search(r"\.explore-btn::before\s*\{([^}]*)\}", self.CSS).group(1)
        self.assertIn("border-left: 2px dashed", perf)
        # Press-down lives on :active only; :hover stays colour-only.
        active = re.search(r"\.explore-btn:active\s*\{([^}]*)\}", self.CSS).group(1)
        self.assertIn("transform: translate(2px, 2px)", active)
        hover = re.search(r"\.explore-btn:hover\s*\{([^}]*)\}", self.CSS).group(1)
        self.assertNotIn("transform", hover)

    def test_choreography_and_reduced_motion(self):
        css = self.CSS
        self.assertIn("@keyframes front-in", css)
        self.assertIn("@keyframes stamp-slam", css)
        self.assertIn("@keyframes wire-blink", css)
        # The stamp slams in at ~0.7s; headline lines are staggered.
        stamp = re.search(r"\.late-stamp\s*\{[^}]*animation:[^}]*\}", css)
        self.assertIsNotNone(stamp, "stamp animation rule missing")
        self.assertIn("0.72s", stamp.group(0))
        self.assertIn("rotate(-9deg)", css)
        # Drop cap on the story.
        self.assertIn(".front-story::first-letter", css)
        # prefers-reduced-motion disables ALL of it and leaves the
        # stamp standing visible at its resting rotation.
        rm = css[css.index("@media (prefers-reduced-motion: reduce)"):]
        for sel in (".late-stamp", ".wire-dot", ".h-line", ".specimen"):
            self.assertIn(sel, rm, f"reduced-motion override missing: {sel}")
        self.assertIn("animation: none", rm)
        self.assertRegex(rm, r"\.late-stamp\s*\{\s*opacity:\s*1")

    def test_front_helpers_in_node(self):
        # topVerdict picks by score (not position) and refuses junk;
        # cycleCount counts DISTINCT snapshot timestamps and refuses
        # malformed payloads instead of inventing a number.
        script = f"""
        const app = require({json.dumps(str(APP_JS))});
        const vs = [{{score: 41.5, name: "low"}}, {{score: 96.13, name: "top"}},
                    {{score: 70, name: "mid"}}, {{name: "noscore"}}];
        if (app.topVerdict(vs).name !== "top") throw new Error("topVerdict pick wrong");
        if (app.topVerdict([]) !== null) throw new Error("topVerdict empty must be null");
        if (app.topVerdict(null) !== null) throw new Error("topVerdict null must be null");
        if (app.topVerdict([{{name: "x"}}]) !== null) throw new Error("scoreless must be null");
        const hist = {{ history: [
          {{snapshot_at: "t1"}}, {{snapshot_at: "t1"}},
          {{snapshot_at: "t2"}}, {{verdict_at: "t3"}}, {{}}] }};
        if (app.cycleCount(hist) !== 3) throw new Error("cycleCount distinct: " + app.cycleCount(hist));
        if (app.cycleCount(null) !== 0) throw new Error("cycleCount null must be 0");
        if (app.cycleCount({{}}) !== 0) throw new Error("cycleCount malformed must be 0");
        console.log("front-helpers-ok");
        """
        proc = subprocess.run([NODE, "-e", script], capture_output=True,
                              text=True, timeout=30)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("front-helpers-ok", proc.stdout)

    def test_specimen_wiring_in_app_js(self):
        js = APP_JS.read_text(encoding="utf-8")
        self.assertIn('getElementById("specimen-slip")', js)
        self.assertIn('getElementById("dateline-cycle")', js)
        self.assertIn("renderSpecimen()", js)
        self.assertIn("SPECIMEN — FRESH OFF THE WIRE", js)
        # The cycle number comes from the top pool's history file.
        self.assertIn('fetchJson("api/history/" + top.pool_address + ".json")', js)


if __name__ == "__main__":
    unittest.main()
