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
import os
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
                             ("front", "render-front-ok"),
                             ("slip", "render-slip-ok"),
                             ("archived", "render-archived-ok"),
                             ("badhash", "render-badhash-ok"),
                             ("frontstale", "render-frontstale-ok")):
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
        if (url !== "https://jup.ag/swap?sell=" + good + "&buy=" + good) throw new Error("bad url: " + url);
        if (app.jupiterUrl("<script>alert(1)</script>") !== null) throw new Error("xss addr accepted");
        if (app.jupiterUrl(null) !== null) throw new Error("null accepted");
        if (app.jupiterUrl("") !== null) throw new Error("empty accepted");
        if (app.fmtMoney(10010) !== "$10,010.00") throw new Error("fmtMoney: " + app.fmtMoney(10010));
        if (app.fmtMoney(-40.5) !== "-$40.50") throw new Error("fmtMoney neg");
        if (app.fmtSignedMoney(10) !== "+$10.00") throw new Error("fmtSignedMoney");
        if (!app.fmtPrice(0.0000000326).includes("3.26")) throw new Error("fmtPrice tiny: " + app.fmtPrice(0.0000000326));
        if (app.fmtPrice(0) !== "unknown") throw new Error("fmtPrice zero");
        // Fix round 12: the sell side is the pool's real quote mint
        // when one is supplied; a missing or malformed quote falls
        // back to wrapped SOL (the pre-round-12 behaviour).
        const usdc = "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v";
        if (app.jupiterUrl(good, usdc) !== "https://jup.ag/swap?sell=" + usdc + "&buy=" + good)
          throw new Error("quote-aware url: " + app.jupiterUrl(good, usdc));
        if (app.jupiterUrl(good, "not a mint") !== url) throw new Error("garbage quote must fall back");
        if (app.jupiterUrl(good, null) !== url) throw new Error("missing quote must fall back");
        if (app.quoteSymbol({{ name: "STONK / USDC" }}) !== "USDC") throw new Error("quoteSymbol from name");
        if (app.quoteSymbol({{ name: "X / SOL", quote_symbol: "USDC" }}) !== "USDC") throw new Error("quoteSymbol field wins");
        if (app.quoteSymbol({{ name: "NoSeparator" }}) !== "SOL") throw new Error("quoteSymbol default");
        // fmtUsd micro rule (round 12): a non-zero sub-cent reserve
        // keeps significant figures; exactly zero stays "$0.00".
        if (!app.fmtUsd(0.0049).includes("0.0049")) throw new Error("fmtUsd tiny: " + app.fmtUsd(0.0049));
        if (app.fmtUsd(0) !== "$0.00") throw new Error("fmtUsd zero");
        if (app.fmtUsd(0.9511) !== "$0.95") throw new Error("fmtUsd normal: " + app.fmtUsd(0.9511));
        console.log("unit4-helpers-ok");
        """
        self.assertIn("unit4-helpers-ok", self.run_node(script))

    def test_jupiter_url_regression_exact(self):
        # Fix round 8 regression: jup.ag ignores the legacy
        # /swap/SOL-<mint> path and falls back to SOL->USDC. Pin the
        # exact query-format URL for a real fixture mint (STONK).
        script = f"""
        const app = require({json.dumps(str(APP_JS))});
        const mint = "6GmAFSYs4gk3FDao5FzzySQpPZaWsa4rUJHacpMpUNgx";
        const url = app.jupiterUrl(mint);
        const want = "https://jup.ag/swap?sell=So11111111111111111111111111111111111111112&buy=6GmAFSYs4gk3FDao5FzzySQpPZaWsa4rUJHacpMpUNgx";
        if (url !== want) throw new Error("bad url: " + url);
        if (url.includes("SOL-")) throw new Error("legacy path segment present: " + url);
        console.log("jupiter-url-regression-ok");
        """
        self.assertIn("jupiter-url-regression-ok", self.run_node(script))

    def test_jupiter_url_usdc_regression_exact(self):
        # Fix round 12 regression: a USDC-quoted pool must pre-fill
        # a USDC sell. STONK/USDC is a real pool on the wire; its
        # base mint is the STONK mint from the round-8 test and its
        # quote mint is the canonical USDC mint. Pin the exact URL.
        script = f"""
        const app = require({json.dumps(str(APP_JS))});
        const stonk = "6GmAFSYs4gk3FDao5FzzySQpPZaWsa4rUJHacpMpUNgx";
        const usdc = "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v";
        const url = app.jupiterUrl(stonk, usdc);
        const want = "https://jup.ag/swap?sell=EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v&buy=6GmAFSYs4gk3FDao5FzzySQpPZaWsa4rUJHacpMpUNgx";
        if (url !== want) throw new Error("bad USDC url: " + url);
        console.log("jupiter-url-usdc-regression-ok");
        """
        self.assertIn("jupiter-url-usdc-regression-ok", self.run_node(script))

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
        # (The design2 thin top tape was removed in round 6; the big
        # tape band's static print is brand-only — see
        # TestDesign6BigTape.)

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
        # #view-front is the growing flex child of the 100svh body,
        # so the footer pins to the bottom of tall screens.
        front = re.search(r"#view-front\s*\{([^}]*)\}", css).group(1)
        self.assertIn("flex: 1", front,
                      "front view must grow to fill the viewport height")
        # The vertical-centring assertions that used to live here
        # (round 4) are superseded by round 6 — see
        # TestDesign6BigTape.test_no_front_centring.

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
    directory footer, and one orchestrated load choreography that
    prefers-reduced-motion disables completely. The round-3 layered
    navigation fixes must not regress. (The round-4 specimen slip
    was removed in round 6 — its tests moved to TestDesign6BigTape;
    the topVerdict/cycleCount helpers survive and stay covered
    here.)"""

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
        # (Scoped to the dateline element: since round 6 the tape
        # label legitimately contains the word CYCLE.)
        self.assertIn(">WIRE OPEN<", front)
        dateline = front[front.index('id="dateline-cycle"'):
                         front.index("SOLANA CITY EDITION")]
        self.assertNotIn("CYCLE", dateline)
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
        # prefers-reduced-motion disables ALL of it (including the
        # round-6 tape feed) and leaves the stamp standing visible
        # at its resting rotation.
        rm = css[css.index("@media (prefers-reduced-motion: reduce)"):]
        for sel in (".late-stamp", ".wire-dot", ".h-line",
                    ".tape-block", ".big-tape-track"):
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

    def test_dateline_wiring_in_app_js(self):
        js = APP_JS.read_text(encoding="utf-8")
        self.assertIn('getElementById("dateline-cycle")', js)
        self.assertIn("deriveDateline()", js)
        # The cycle number comes from the top pool's history file.
        self.assertIn('fetchJson("api/history/" + top.pool_address + ".json")', js)


@unittest.skipUnless(NODE, "node not available")
class TestDesign6BigTape(unittest.TestCase):
    """Fix round 6 (owner-approved big-tape mockup): the front's
    centrepiece is now a big physical tape band — cream paper,
    sprocket-hole edges — printing the current cycle from real data
    (top verdict + edition numbers). The thin top tape and the
    round-4 specimen slip are REMOVED entirely (element, render code,
    styles, tests). The front flows naturally with fixed rem spacing
    (no viewport centring, no vw type); type steps up and the measure
    widens at 768px / 1100px breakpoints, single column throughout."""

    CSS = (SITE / "assets" / "style.css").read_text(encoding="utf-8") \
        if (SITE / "assets" / "style.css").exists() else ""

    @classmethod
    def setUpClass(cls):
        html = INDEX_HTML.read_text(encoding="utf-8")
        cls.html = html
        cls.front = html[html.index('id="view-front"'):html.index('id="view-app"')]
        cls.js = APP_JS.read_text(encoding="utf-8")

    def test_thin_tape_and_specimen_removed(self):
        # Thin top tape: element + styles gone.
        self.assertNotIn('class="tape"', self.html)
        self.assertNotIn('class="tape ', self.html)
        self.assertNotIn(".tape {", self.CSS)
        self.assertNotIn(".tape-track", self.CSS)
        self.assertNotIn("@keyframes tape-scroll", self.CSS)
        # Specimen slip: element, render code and styles gone.
        for token in ("specimen", "Specimen", "SPECIMEN"):
            self.assertNotIn(token, self.html, f"{token} left in index.html")
            self.assertNotIn(token, self.js, f"{token} left in app.js")
            self.assertNotIn(token, self.CSS, f"{token} left in style.css")
        self.assertNotIn("renderSpecimen", self.js)

    def test_big_tape_markup(self):
        front = self.front
        self.assertIn('id="big-tape-track"', front)
        self.assertIn("THE TAPE — AS PRINTED THIS CYCLE", front)
        # The band sits between the headline and the story.
        self.assertLess(front.index('class="front-h"'),
                        front.index('class="tape-block"'))
        self.assertLess(front.index('class="tape-block"'),
                        front.index('class="front-story"'))
        # The static template prints brand lines ONLY: no hard-coded
        # score and no hard-coded edition counts — those are data,
        # rendered by app.js from the payloads or not at all.
        self.assertIsNone(re.search(r"\d{2}\.\d{2}", front),
                          "score-shaped number baked into the front template")
        for baked in ("POOLS ON THE WIRE", "PAPER POSITIONS OPEN",
                      "DEATHS FILED"):
            self.assertNotIn(baked, front,
                             f"edition count baked into the template: {baked}")
        self.assertIn("THE TAPE NEVER LIES", front)
        # Front cleanliness stays strict (round 2/4 rule, unchanged).
        for marker in ("verdict-grid", "freshness-line", "stat-card",
                       "track-body", "autopsy-body", "label-filters",
                       "sort-select", "screener-status", "command"):
            self.assertNotIn(marker, front,
                             f"feature markup crept onto the front: {marker}")
        self.assertEqual(front.count('class="explore-btn"'), 1)

    def test_big_tape_styles(self):
        band = re.search(r"\.big-tape\s*\{([^}]*)\}", self.CSS).group(1)
        self.assertIn("background: var(--paper-raise)", band,
                      "the band is cream paper (#FBF7EA)")
        self.assertIn("box-shadow: 0 3px 0", band, "hard little shadow")
        self.assertIn("#FBF7EA", self.CSS, "cream paper colour token")
        # Sprocket-hole rows along both edges.
        sprockets = re.search(r"\.big-tape::before[^{]*\{([^}]*)\}",
                              self.CSS).group(1)
        self.assertIn("radial-gradient", sprockets)
        self.assertIn(".big-tape::after", self.CSS)
        # Label: mono, letterspaced, muted gold.
        label = re.search(r"\.tape-label\s*\{([^}]*)\}", self.CSS).group(1)
        self.assertIn("var(--mono)", label)
        self.assertIn("letter-spacing", label)
        self.assertIn("var(--gold)", label)
        # Slow seamless feed (~46s), killed under reduced motion.
        track = re.search(r"\.big-tape-track\s*\{([^}]*)\}", self.CSS).group(1)
        self.assertIn("big-tape-feed 46s", track)
        self.assertIn("@keyframes big-tape-feed", self.CSS)
        rm = self.CSS[self.CSS.index("@media (prefers-reduced-motion: reduce)"):]
        self.assertIn(".big-tape-track", rm)

    def test_responsive_rules(self):
        css = self.CSS
        self.assertIn("@media (min-width: 768px)", css)
        self.assertIn("@media (min-width: 1100px)", css)
        # No vw in ANY font-size declaration (fluid vw type is what
        # made phone desktop-mode render unpredictably).
        self.assertIsNone(re.search(r"font-size\s*:[^;}]*vw", css),
                          "vw font sizing found")
        # Type steps up at the breakpoints (single column throughout:
        # no two-column front grid appears at desktop widths).
        start = css.index("@media (min-width: 1100px)")
        wide = css[start:start + 800]
        # Round 11 reduced the desktop headline step 3.4 -> 3.0rem
        # (desktop-mode collapse); TestDesign11 pins the new steps.
        self.assertIn("font-size: 3.0rem", wide)
        self.assertNotIn("grid-template-columns", wide,
                         "front must stay single-column at desktop widths")

    def test_no_front_centring(self):
        # Round 6 kills the round-4 vertical centring: no front
        # container centres its content; leftover space collects
        # above the pinned footer instead of mid-page.
        for sel in (r"#view-front", r"\.front-main", r"\.hero"):
            block = re.search(sel + r"\s*\{([^}]*)\}", self.CSS).group(1)
            self.assertNotIn("justify-content: center", block,
                             f"front container centres vertically: {sel}")
            self.assertNotIn("align-items: center", block,
                             f"front container centres horizontally: {sel}")

    def test_stamp_anchored_in_hero(self):
        # The stamp's positioning context is the hero wrapper, and
        # the headline carries right padding so the stamp can never
        # cover headline text; the stamp markup lives inside the
        # hero, before the headline.
        hero = re.search(r"\.hero\s*\{([^}]*)\}", self.CSS).group(1)
        self.assertIn("position: relative", hero)
        hero_html = self.front[self.front.index('class="hero"'):
                               self.front.index('class="tape-block"')]
        self.assertIn("late-stamp", hero_html)
        headline = re.search(r"\.front-h\s*\{([^}]*)\}", self.CSS).group(1)
        self.assertIn("padding-right", headline)

    def test_tape_wiring_in_app_js(self):
        js = self.js
        self.assertIn('getElementById("big-tape-track")', js)
        self.assertIn("renderTape()", js)
        self.assertIn("tapeLine(state.index, state.agent, state.autopsy)", js)
        # The tape re-prints as each payload lands.
        self.assertIn("state.agent = payload", js)
        self.assertIn("state.autopsy = payload", js)

    def test_tape_line_helper_in_node(self):
        # tapeLine prints the top verdict (by score) + the edition
        # numbers from the payloads, in the approved order; missing
        # payloads omit their piece; nothing usable -> brand only.
        script = f"""
        const app = require({json.dumps(str(APP_JS))});
        const idx = {{ count: 2, verdicts: [
          {{ name: "LowCoin / SOL", score: 41.5, label: "WEAK" }},
          {{ name: "TopCoin / SOL", score: 96.13, label: "STRONG" }}] }};
        const agent = {{ summary: {{ open_positions: 39 }} }};
        const autopsy = {{ count: 0, autopsies: [] }};
        const line = app.tapeLine(idx, agent, autopsy);
        const want = "TopCoin / SOL 96.13 ▲ STRONG ···· 2 POOLS ON THE WIRE ···· " +
                     "39 PAPER POSITIONS OPEN ···· 0 DEATHS FILED ···· " +
                     "EVERY VERDICT ARGUED FROM BOTH SIDES ···· ";
        if (line !== want) throw new Error("tape line wrong:\\n got: " + line + "\\nwant: " + want);
        if (app.tapeLine(null, null, null) !== app.TAPE_BRAND)
          throw new Error("no data must fall back to brand only");
        if (app.tapeLine({{ verdicts: [] }}, null, null) !== app.TAPE_BRAND)
          throw new Error("empty index must fall back to brand only");
        const partial = app.tapeLine(idx, null, null);
        if (!partial.includes("TopCoin / SOL")) throw new Error("partial lost the top verdict");
        if (partial.includes("DEATHS FILED") || partial.includes("PAPER POSITIONS OPEN"))
          throw new Error("partial invented counts: " + partial);
        const junk = app.tapeLine({{ count: "40", verdicts: "nope" }},
                                  {{ summary: {{}} }}, {{ count: "0" }});
        if (junk !== app.TAPE_BRAND) throw new Error("malformed payloads must yield brand only: " + junk);
        console.log("tape-line-ok");
        """
        proc = subprocess.run([NODE, "-e", script], capture_output=True,
                              text=True, timeout=30)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("tape-line-ok", proc.stdout)


@unittest.skipUnless(NODE, "node not available")
class TestDesign7LowerFold(unittest.TestCase):
    """Fix round 7 (owner-approved mockup D): the front's empty lower
    half is filled with newspaper furniture — an "Inside this
    edition" index box (slim) whose numbers are printed by app.js
    from the already-fetched payloads, and the bureau's five House
    Rules as static brand text. The front's dynamic/furniture
    additions are now exactly {big tape, index box, house rules};
    the index rows are plain text (no links, no buttons) and no
    number is baked into the template."""

    CSS = (SITE / "assets" / "style.css").read_text(encoding="utf-8") \
        if (SITE / "assets" / "style.css").exists() else ""

    @classmethod
    def setUpClass(cls):
        html = INDEX_HTML.read_text(encoding="utf-8")
        cls.html = html
        cls.front = html[html.index('id="view-front"'):html.index('id="view-app"')]
        cls.fold = cls.front[cls.front.index('class="lower-fold"'):
                             cls.front.index("</main>")]
        cls.js = APP_JS.read_text(encoding="utf-8")

    def test_lower_fold_markup_and_order(self):
        front = self.front
        for marker in ('class="lower-fold"', 'class="edition-box"',
                       'class="house-rules"', "Inside this edition"):
            self.assertIn(marker, front, f"lower-fold piece missing: {marker}")
        # The fold sits below the Explore ticket, inside the front.
        self.assertLess(front.index('id="explore-btn"'),
                        front.index('class="lower-fold"'))
        self.assertLess(front.index('class="edition-box"'),
                        front.index('class="house-rules"'))
        # Edition header carries an (initially empty) cycle slot —
        # the number is derived by app.js, shared with the dateline.
        self.assertIn('id="edition-cycle"', front)
        self.assertIn('<span class="edition-cycle" id="edition-cycle"></span>',
                      front)

    def test_index_rows_structure(self):
        fold = self.fold
        self.assertEqual(fold.count('class="edition-row"'), 4)
        desks = ["THE WIRE DESK", "THE PAPER DESK", "THE MORGUE",
                 "WIRE SERVICE"]
        refs = ["DESK 1", "DESK 2", "DESK 3", "DESK 4"]
        positions = [fold.index(d) for d in desks]
        self.assertEqual(positions, sorted(positions),
                         "index rows out of order")
        for ref in refs:
            self.assertIn(ref, fold)
        for el_id in ("edition-wire", "edition-paper", "edition-morgue"):
            self.assertIn(f'id="{el_id}"', fold)
        # The wire-service row is static brand text (no numbers in it).
        self.assertIn("Verdicts for other bureaus", fold)

    def test_no_numbers_baked_into_index_box(self):
        box = self.fold[:self.fold.index('class="house-rules"')]
        # No equity figure, no verdict count, no cycle number in the
        # static template — those are data, printed by app.js or
        # omitted. (DESK 1–4 references are furniture, not data.)
        self.assertNotIn("$", box)
        self.assertNotIn("CYCLE", box)
        self.assertIsNone(re.search(r"\d+\s+verdicts", box),
                          "verdict count baked into the index box")
        self.assertIsNone(re.search(r"\d+\s+open", box),
                          "open-position count baked into the index box")
        self.assertIsNone(re.search(r"\d+\s+deaths?\s+filed", box),
                          "death count baked into the index box")
        # The static fallbacks are the honest numberless texts.
        self.assertIn("verdicts, argued from both sides", box)
        self.assertIn("ledger public", box)
        self.assertIn("Filed with what the signals said at the time", box)

    def test_index_rows_are_plain_text(self):
        # The lower fold adds NO interactivity: no links, no buttons,
        # no form controls. The Explore ticket stays the front's
        # only action (plus the footer's repo link, outside the fold).
        for token in ("<a ", "<button", "<input", "<select", "<form"):
            self.assertNotIn(token, self.fold,
                             f"interactive element in the lower fold: {token}")
        # The only ids inside the fold are the four edition print slots.
        ids = set(re.findall(r'id="([^"]+)"', self.fold))
        self.assertEqual(ids, {"edition-cycle", "edition-wire",
                               "edition-paper", "edition-morgue"})

    def test_front_furniture_is_exactly_the_three_additions(self):
        front = self.front
        # Present: exactly the approved dynamic/furniture additions.
        for marker in ('class="big-tape"', 'class="edition-box"',
                       'class="house-rules"'):
            self.assertIn(marker, front)
        # Absent: every feature marker, as before (rounds 2/4/6 rule).
        for marker in ("verdict-grid", "freshness-line", "stat-card",
                       "track-body", "autopsy-body", "label-filters",
                       "sort-select", "screener-status", "command",
                       "<form", "<input", "<button"):
            self.assertNotIn(marker, front,
                             f"feature markup crept onto the front: {marker}")
        self.assertEqual(front.count('class="explore-btn"'), 1)

    def test_house_rules_verbatim(self):
        fold = self.fold
        self.assertEqual(fold.count('class="rule"'), 5)
        self.assertEqual(fold.count('class="rule-num"'), 5)
        for numeral in "12345":
            self.assertIn(f'<span class="rule-num">{numeral}</span>', fold)
        for title, body in (
            ("Both sides, always",
             "bull case and strongest bear case, printed together"),
            ("Verdicts decay",
             "an old STRONG is a rumour; verdicts are re-earned from fresh tape"),
            ("We trade our own verdicts",
             "on paper, in public, in the open ledger"),
            ("Deaths get an autopsy",
             "filed with what the signals said at the time"),
            ("Your keys stay yours",
             "the bureau never takes custody"),
        ):
            self.assertIn(title, fold, f"rule title missing: {title}")
            self.assertIn(body, fold, f"rule body missing: {body}")

    def test_lower_fold_styles(self):
        css = self.CSS
        # Index box top border is the nameplate double rule (5 + 1.5).
        before = re.search(r"\.edition-box::before\s*\{([^}]*)\}",
                           css).group(1)
        self.assertIn("border-top: 5px", before)
        self.assertIn("border-bottom: 1.5px", before)
        head = re.search(r"\.edition-head\s*\{([^}]*)\}", css).group(1)
        self.assertIn("border-bottom: 1.5px", head)
        # Dotted leaders between desk and contents.
        dots = re.search(r"\.edition-dots\s*\{([^}]*)\}", css).group(1)
        self.assertIn("border-bottom: 2px dotted", dots)
        self.assertIn("flex: 1", dots)
        # House Rules header: centred, double rules on both flanks.
        for pseudo in (".rules-head::before", ".rules-head::after"):
            self.assertIn(pseudo, css)
        flank = re.search(r"\.rules-head::before[^{]*\{([^}]*)\}",
                          css).group(1)
        self.assertIn("border-top: 4px double", flank)
        head_rule = re.search(r"\.rules-head\s*\{([^}]*)\}", css).group(1)
        self.assertIn("var(--display)", head_rule)
        # Numerals: big Fraunces, ink-red.
        num = re.search(r"\.rule-num\s*\{([^}]*)\}", css).group(1)
        self.assertIn("var(--display)", num)
        self.assertIn("var(--red)", num)
        self.assertIn("font-size: 1.55rem", num)
        # Choreography: the fold joins the entrance sequence, and
        # reduced motion kills its animations like everything else.
        self.assertRegex(css, r"\.edition-box\s*\{\s*animation:\s*front-in")
        self.assertRegex(css, r"\.house-rules\s*\{\s*animation:\s*front-in")
        rm = css[css.index("@media (prefers-reduced-motion: reduce)"):]
        self.assertIn(".edition-box", rm)
        self.assertIn(".house-rules", rm)

    def test_edition_wiring_in_app_js(self):
        js = self.js
        for el_id in ("edition-cycle", "edition-wire",
                      "edition-paper", "edition-morgue"):
            self.assertIn(f'getElementById("{el_id}")', js)
        self.assertIn("renderEdition()", js)
        self.assertIn("editionFacts(state.index, state.agent, state.autopsy)", js)
        # The cycle number is shared: deriveDateline stores it and
        # both labels are formatted by the one helper. (Fix round 10,
        # F4: the dateline text itself is composed by renderDateline,
        # which also prints the snapshot age / WIRE QUIET state.)
        self.assertIn("state.cycle = n", js)
        self.assertIn("renderDateline()", js)
        self.assertIn("snapshotStale(state.index, now)", js)

    def test_edition_helpers_in_node(self):
        # editionFacts extracts only numbers a payload actually
        # carries; the row texts print them (equity via fmtMoney:
        # thousands separator + cents) or degrade by omission; the
        # morgue wording covers 0 / 1 / many deaths; cycleLabel
        # zero-pads and refuses junk.
        script = f"""
        const app = require({json.dumps(str(APP_JS))});
        const idx = {{ count: 40, verdicts: [{{}}, {{}}] }};
        const agent = {{ summary: {{ open_positions: 39, equity_usd: 9991.6 }} }};
        const autopsy = {{ count: 0, autopsies: [] }};
        const f = app.editionFacts(idx, agent, autopsy);
        if (f.verdicts !== 40 || f.open !== 39 || f.equity !== 9991.6 || f.deaths !== 0)
          throw new Error("facts wrong: " + JSON.stringify(f));
        if (app.editionWireText(f) !== "40 verdicts, argued from both sides")
          throw new Error("wire text: " + app.editionWireText(f));
        if (app.editionPaperText(f) !== "39 open · equity $9,991.60 · ledger public")
          throw new Error("paper text: " + app.editionPaperText(f));
        if (app.editionMorgueText(f) !== "No deaths filed — yet")
          throw new Error("morgue 0: " + app.editionMorgueText(f));
        const dead = app.editionFacts(null, null, {{ count: 3, autopsies: [1, 2, 3] }});
        if (app.editionMorgueText(dead) !== "3 deaths filed")
          throw new Error("morgue 3: " + app.editionMorgueText(dead));
        const one = app.editionFacts(null, null, {{ count: 1, autopsies: [1] }});
        if (app.editionMorgueText(one) !== "1 death filed")
          throw new Error("morgue 1: " + app.editionMorgueText(one));
        const none = app.editionFacts(null, null, null);
        if (none.verdicts !== null || none.open !== null ||
            none.equity !== null || none.deaths !== null)
          throw new Error("empty facts must be all null");
        if (app.editionWireText(none) !== "verdicts, argued from both sides")
          throw new Error("wire fallback: " + app.editionWireText(none));
        if (app.editionPaperText(none) !== "ledger public")
          throw new Error("paper fallback: " + app.editionPaperText(none));
        if (app.editionMorgueText(none) !== "Filed with what the signals said at the time")
          throw new Error("morgue fallback: " + app.editionMorgueText(none));
        const partial = app.editionFacts(null, {{ summary: {{ equity_usd: 5 }} }}, null);
        if (app.editionPaperText(partial) !== "equity $5.00 · ledger public")
          throw new Error("paper partial invented an open count: " + app.editionPaperText(partial));
        const junk = app.editionFacts({{ count: "40", verdicts: "nope" }},
                                      {{ summary: {{ open_positions: "39" }} }},
                                      {{ count: "0" }});
        if (junk.verdicts !== null || junk.open !== null || junk.deaths !== null)
          throw new Error("malformed payloads must yield null facts: " + JSON.stringify(junk));
        if (app.cycleLabel(3) !== "CYCLE 03") throw new Error("cycleLabel pad");
        if (app.cycleLabel(12) !== "CYCLE 12") throw new Error("cycleLabel 12");
        if (app.cycleLabel(0) !== "" || app.cycleLabel(null) !== "" ||
            app.cycleLabel("7") !== "")
          throw new Error("cycleLabel must refuse junk");
        console.log("edition-helpers-ok");
        """
        proc = subprocess.run([NODE, "-e", script], capture_output=True,
                              text=True, timeout=30)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("edition-helpers-ok", proc.stdout)


@unittest.skipUnless(NODE, "node not available")
class TestDesign9OrderSlip(unittest.TestCase):
    """Fix round 9 (owner-approved mockup): the agent side of the
    executor panel is a two-layer order slip — a natural-language
    INSTRUCTION and the same order as a structured JSON ticket —
    generated per token from the real verdict + track record, with
    the entry checklist evaluated live and the desk's stance
    (POSITION OPEN / QUEUED / ORDER REFUSED) stamped on it. The
    printed rules are the paper agent's REAL locked rules
    (tailscope/agent.py), read from api/agent.json where the export
    carries them as numbers."""

    def run_node(self, script):
        proc = subprocess.run([NODE, "-e", script], capture_output=True,
                              text=True, timeout=30)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        return proc.stdout

    def test_slip_wiring_and_styles(self):
        js = APP_JS.read_text(encoding="utf-8")
        for marker in ("Order to the Paper Desk", "orderSlip",
                       "orderTicket", "orderInstruction", "orderChecks",
                       "agentRules", "POSITION OPEN", "QUEUED",
                       "ORDER REFUSED", "HELD BY THE DESK",
                       "Nothing was ordered by this tap"):
            self.assertIn(marker, js, f"slip wiring missing: {marker}")
        # The JSON ticket is a <pre> filled with a stringified ticket
        # (textContent via the el() helper) — never markup.
        self.assertIn("JSON.stringify(data.ticket, null, 2)", js)
        self.assertIn('"pre", "slip-json"', js)
        css = (SITE / "assets" / "style.css").read_text(encoding="utf-8")
        for marker in (".order-slip", ".slip-stamp", ".stamp-open",
                       ".stamp-qualifies", ".stamp-refused",
                       ".slip-kicker", ".slip-instruction",
                       ".slip-instr-label", ".slip-json", ".slip-check",
                       ".slip-check-status.pass", ".slip-check-status.fail",
                       ".slip-check-status.cycle", ".slip-held",
                       ".slip-status-line"):
            self.assertIn(marker, css, f"slip style missing: {marker}")
        # Both execute choices survive, self side untouched.
        self.assertIn("I'll execute it myself", js)
        self.assertIn("Let the agent execute", js)

    def test_slip_rule_numbers_match_agent_py(self):
        # The fallbacks in app.js must equal the locked constants in
        # tailscope/agent.py — the slip may not invent its numbers.
        py = (ROOT / "tailscope" / "agent.py").read_text(encoding="utf-8")
        for marker in ("STAKE_USD = 100.00", "OPEN_MIN_SCORE = 70.0",
                       "CLOSE_SCORE_FLOOR = 50.0", "TAKE_PROFIT_PCT = 50.0",
                       "STOP_LOSS_PCT = -30.0"):
            self.assertIn(marker, py, f"agent.py locked rule moved: {marker}")
        js = APP_JS.read_text(encoding="utf-8")
        for marker in ("AGENT_TAKE_PROFIT_PCT = 50", "AGENT_STOP_LOSS_PCT = -30",
                       "AGENT_DECAY_FLOOR = 50", "AGENT_DEFAULT_STAKE_USD = 100",
                       "AGENT_OPEN_MIN_SCORE = 70"):
            self.assertIn(marker, js, f"app.js rule mirror missing: {marker}")
        # And the exported track record carries the same numbers.
        agent = load_json(API / "agent.json")
        self.assertEqual(agent["rules"]["stake_usd"], 100.0)
        self.assertEqual(agent["rules"]["take_profit_pct"], 50.0)
        self.assertEqual(agent["rules"]["stop_loss_pct"], -30.0)

    def test_slip_helpers_on_fixtures(self):
        script = f"""
        const app = require({json.dumps(str(APP_JS))});
        const ADDR = "C".repeat(40), QADDR = "D".repeat(40), BADDR = "E".repeat(40);
        const agent = {{
          ok: true, kind: "agent_track_record",
          rules: {{ stake_usd: 100, take_profit_pct: 50, stop_loss_pct: -30 }},
          open_positions: [{{ pool_address: ADDR, stake_usd: 100 }}],
          closed_positions: [], entries: []
        }};
        const open = {{ pool_address: ADDR, base_token_address: ADDR,
                        name: "OpenCoin / SOL", label: "STRONG", score: 96.92,
                        red_flags: [] }};
        const qual = {{ pool_address: QADDR, base_token_address: QADDR,
                        name: "QualCoin / SOL", label: "STRONG", score: 88.4,
                        red_flags: [] }};
        const bad  = {{ pool_address: BADDR, base_token_address: BADDR,
                        name: "BadCoin / SOL", label: "AVOID", score: 12.5,
                        red_flags: ["WASH_SIGNATURE"] }};

        // Rules: payload numbers win; absent payload -> locked constants.
        const r = app.agentRules(agent);
        if (r.stakeUsd !== 100 || r.tpPct !== 50 || r.slPct !== -30 ||
            r.minScore !== 70 || r.decayFloor !== 50)
          throw new Error("rules from payload: " + JSON.stringify(r));
        const r0 = app.agentRules(null);
        if (r0.stakeUsd !== 100 || r0.tpPct !== 50 || r0.slPct !== -30)
          throw new Error("rules fallback: " + JSON.stringify(r0));
        const rBig = app.agentRules({{ ok: true, rules: {{ stake_usd: 250 }} }});
        if (rBig.stakeUsd !== 250) throw new Error("stake override ignored");

        // Instruction: real pair, real stake, real thresholds.
        // (Fix round 10, F6: exits are cycle-time only, in agent.py's
        // priority order, with the full decay rule — never
        // "immediately", never score-only.)
        const instr = app.orderInstruction(qual, r);
        for (const needle of ["QualCoin / SOL", "$100", "if and only if",
                              "STRONG", "≥ 70", "+50%", "−30%",
                              "scoring cycle runs", "has appeared",
                              "has decayed", "INSUFFICIENT_DATA",
                              "below 50", "One position per pool",
                              "Paper only"])
          if (!instr.includes(needle)) throw new Error("instruction missing '" + needle + "': " + instr);
        if (instr.includes("immediately")) throw new Error("instruction must not promise immediate exits");
        if (!app.orderInstruction(qual, rBig).includes("$250"))
          throw new Error("instruction must print the payload stake");

        // Ticket: structured order, JSON-round-trippable, per branch.
        function checkTicket(v, payload, status) {{
          const t = app.orderTicket(v, payload);
          const back = JSON.parse(JSON.stringify(t));
          if (back.order !== "PAPER_BUY") throw new Error("ticket order");
          if (back.pool !== v.pool_address) throw new Error("ticket pool");
          if (back.mint !== v.base_token_address) throw new Error("ticket mint");
          if (back.stake_usd !== 100) throw new Error("ticket stake: " + back.stake_usd);
          if (back.entry.label !== "STRONG" || back.entry.min_score !== 70 ||
              back.entry.red_flags !== 0)
            throw new Error("ticket entry: " + JSON.stringify(back.entry));
          if (back.exit.tp_pct !== 50 || back.exit.sl_pct !== -30 ||
              back.exit.on_red_flag !== true || back.exit.on_decay_below !== 50)
            throw new Error("ticket exit: " + JSON.stringify(back.exit));
          // F6: the ticket mirrors the instruction — cycle-time
          // evaluation and the full decay label set.
          if (back.exit.evaluated !== "at_cycle")
            throw new Error("ticket exit timing: " + JSON.stringify(back.exit));
          if (JSON.stringify(back.exit.decay_labels) !== '["WEAK","AVOID","INSUFFICIENT_DATA"]')
            throw new Error("ticket decay labels: " + JSON.stringify(back.exit));
          if (back.basis !== undefined)
            throw new Error("live ticket must not carry an archived basis");
          if (back.status !== status)
            throw new Error("ticket status " + back.status + ", want " + status);
        }}
        checkTicket(open, agent, "POSITION_OPEN");
        checkTicket(qual, agent, "QUALIFIES");
        checkTicket(bad, agent, "REFUSED");
        checkTicket(qual, null, "UNKNOWN");
        // F1: an archived slip marks its basis on the ticket.
        const archT = app.orderTicket(qual, agent, {{ archived: true }});
        if (archT.basis !== "last_filed_verdict")
          throw new Error("archived ticket basis: " + JSON.stringify(archT));

        // Checklist: evaluated against the CURRENT verdict; the
        // price gate is a cycle-time check, never a fake pass.
        const qc = app.orderChecks(qual, r).map(c => c.status);
        if (JSON.stringify(qc) !== '["pass","pass","pass","cycle"]')
          throw new Error("qual checks: " + JSON.stringify(qc));
        const bc = app.orderChecks(bad, r);
        if (JSON.stringify(bc.map(c => c.status)) !== '["fail","fail","fail","cycle"]')
          throw new Error("bad checks: " + JSON.stringify(bc.map(c => c.status)));
        if (!bc[0].text.includes("AVOID")) throw new Error("label check must name the actual label");
        if (!bc[1].text.includes("12.5")) throw new Error("score check must name the actual score");
        if (!bc[2].text.includes("Wash-trading signature"))
          throw new Error("flag check must name the flags: " + bc[2].text);
        if (!bc[3].text.includes("cycle time"))
          throw new Error("price check must be honest about cycle time");

        // Bundle agrees with agentStance on every branch.
        if (app.orderSlip(open, agent).stance.kind !== "open") throw new Error("slip open");
        if (app.orderSlip(qual, agent).stance.kind !== "qualifies") throw new Error("slip qual");
        if (app.orderSlip(bad, agent).stance.kind !== "refused") throw new Error("slip bad");
        console.log("slip-helpers-ok");
        """
        self.assertIn("slip-helpers-ok", self.run_node(script))

    def test_slip_statuses_on_real_exports(self):
        # Over the REAL exports: every verdict's ticket status must
        # equal its agentStance kind, and the printed stake must be
        # the track record's own exported stake.
        script = f"""
        const app = require({json.dumps(str(APP_JS))});
        const agent = require({json.dumps(str(API / "agent.json"))});
        const index = require({json.dumps(str(API / "index.json"))});
        const MAP = {{ open: "POSITION_OPEN", qualifies: "QUALIFIES",
                       refused: "REFUSED", unknown: "UNKNOWN" }};
        if (app.agentRules(agent).stakeUsd !== agent.rules.stake_usd)
          throw new Error("stake must come from the exported rules");
        for (const v of index.verdicts) {{
          const t = app.orderTicket(v, agent);
          const want = MAP[app.agentStance(v, agent).kind];
          if (t.status !== want)
            throw new Error("status mismatch for " + v.pool_address +
                            ": " + t.status + " vs " + want);
          if (t.pool !== v.pool_address) throw new Error("ticket pool mismatch");
          const instr = app.orderInstruction(v, app.agentRules(agent));
          if (!instr.includes(v.name || "this pool"))
            throw new Error("instruction must name the real pair");
        }}
        console.log("slip-real-ok:" + index.verdicts.length);
        """
        out = self.run_node(script)
        self.assertIn("slip-real-ok:", out)


@unittest.skipUnless(NODE, "node not available")
class TestDesign10FullAuditFixes(unittest.TestCase):
    """Fix round 10 — the AUDIT-fullsite.md findings F1–F10:
    F1 rotated-out pools render an archived detail from history;
    F2 a malformed pool hash can no longer brick the boot;
    F3/F8 the API README tells the truth about the static export
    (HTTP 404, no JSON error body; verdict envelope has no count);
    F4 the front prints snapshot age and goes WIRE QUIET when stale;
    F5 the detail view drops out-of-order fetch resolutions;
    F6 the slip's exits are cycle-time with agent.py's full decay
    rule; F7 the track lede states all four open gates; F9 fmtMoney
    never prints "-$0.00"; F10 the screener heading is time-honest.
    (Render-level regressions for F1/F2/F4 live in render_test.js
    modes archived / badhash / frontstale, wired into
    TestJsSafety.test_headless_render_modes.)"""

    @classmethod
    def setUpClass(cls):
        cls.js = APP_JS.read_text(encoding="utf-8")
        cls.html = INDEX_HTML.read_text(encoding="utf-8")
        cls.css = (SITE / "assets" / "style.css").read_text(encoding="utf-8")

    def run_node(self, script):
        proc = subprocess.run([NODE, "-e", script], capture_output=True,
                              text=True, timeout=30)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        return proc.stdout

    def test_f1_archived_detail_wiring(self):
        js = self.js
        for marker in ("OFF THE CURRENT WIRE — last verdict on file",
                       "{ archived: true }", "last_filed_verdict",
                       "NOT QUEUED", "OFF THE WIRE"):
            self.assertIn(marker, js, f"F1 wiring missing: {marker}")
        self.assertIn(".archived-banner", self.css)
        self.assertIn(".archived-title", self.css)

    def test_f2_decode_guard(self):
        js = self.js
        self.assertIn("try {", js)
        self.assertIn("poolAddr = decodeURIComponent(m[1])", js)
        # The unguarded boot path must be gone.
        self.assertNotIn("renderDetail(decodeURIComponent(m[1]))", js)

    def test_f5_detail_sequence_guard(self):
        js = self.js
        self.assertIn("var detailSeq = 0", js)
        self.assertIn("var seq = ++detailSeq", js)
        self.assertIn("if (seq !== detailSeq) return", js)

    def test_f3_f8_readme_truth(self):
        template = (ROOT / "tailscope" / "export_api.py").read_text(encoding="utf-8")
        exported = (API / "README.md").read_text(encoding="utf-8")
        for doc, name in ((template, "template"), (exported, "exported README")):
            self.assertNotIn("An unknown pool address yields", doc,
                             f"F3: {name} still promises the JSON error body")
            self.assertIn("HTTP 404", doc, f"F3: {name} must state the static 404")
            self.assertIn("dynamic API", doc,
                          f"F3: {name} must scope the JSON body to the dynamic API")
            self.assertIn("List and history responses are envelopes", doc,
                          f"F8: {name} envelope sentence")
            self.assertIn("without `count`", doc,
                          f"F8: {name} must exclude verdict from the count claim")

    def test_f4_front_staleness_helper(self):
        script = f"""
        const app = require({json.dumps(str(APP_JS))});
        const now = Date.parse("2026-12-03T12:00:00Z");
        const idx = (h) => ({{ snapshot_at: new Date(now - h * 3600000).toISOString() }});
        if (app.snapshotStale(idx(1), now) !== false) throw new Error("1h must be fresh");
        if (app.snapshotStale(idx(12), now) !== false) throw new Error("exactly 12h is not yet stale");
        if (app.snapshotStale(idx(13), now) !== true) throw new Error("13h must be stale");
        if (app.snapshotStale(idx(72), now) !== true) throw new Error("72h must be stale");
        if (app.snapshotStale(null, now) !== false) throw new Error("no payload -> unknown, not stale");
        if (app.snapshotStale({{}}, now) !== false) throw new Error("no snapshot_at -> not stale");
        if (app.snapshotStale({{ snapshot_at: "junk" }}, now) !== false)
          throw new Error("unparseable snapshot_at -> not stale");
        console.log("front-stale-ok");
        """
        self.assertIn("front-stale-ok", self.run_node(script))
        # Wiring: dateline + tape label are reprinted from the index.
        for marker in ('getElementById("tape-label")', "WIRE QUIET",
                       "LAST PRINTED", "THE WIRE HAS BEEN QUIET",
                       "renderDateline()"):
            self.assertIn(marker, self.js, f"F4 wiring missing: {marker}")
        self.assertIn('id="tape-label"', self.html)
        self.assertIn("#dateline-cycle.wire-quiet", self.css)

    def test_f6_no_immediate_exits_anywhere(self):
        self.assertNotIn("immediately", self.js,
                         "F6: the slip must not promise immediate exits")
        self.assertIn("evaluated only when a scoring cycle runs", self.js)

    def test_f7_track_lede_states_all_gates(self):
        track = self.html[self.html.index('id="track"'):self.html.index('id="autopsy"')]
        self.assertIn("score of at least 70", track)
        self.assertIn("zero red flags and a valid price", track)

    def test_f9_fmt_money_negative_zero(self):
        script = f"""
        const app = require({json.dumps(str(APP_JS))});
        if (app.fmtMoney(-0.001) !== "$0.00") throw new Error("fmtMoney -0.001: " + app.fmtMoney(-0.001));
        if (app.fmtMoney(-0.004) !== "$0.00") throw new Error("fmtMoney -0.004: " + app.fmtMoney(-0.004));
        if (app.fmtMoney(-0.01) !== "-$0.01") throw new Error("fmtMoney -0.01: " + app.fmtMoney(-0.01));
        if (app.fmtMoney(0) !== "$0.00") throw new Error("fmtMoney 0");
        if (app.fmtSignedMoney(-0.001) !== "$0.00")
          throw new Error("fmtSignedMoney -0.001: " + app.fmtSignedMoney(-0.001));
        if (app.fmtSignedMoney(-42.5) !== "-$42.50") throw new Error("fmtSignedMoney real negative");
        console.log("money-zero-ok");
        """
        self.assertIn("money-zero-ok", self.run_node(script))

    def test_f10_heading_time_honest(self):
        self.assertNotIn("Today&rsquo;s verdicts", self.html)
        self.assertIn("<h1>Verdicts on the wire</h1>", self.html)


class TestDesign11DesktopModeCompat(unittest.TestCase):
    """Fix round 11 — desktop-mode compatibility (owner's verdict:
    in desktop mode the front is INCOMPATIBLE). Five defects:
    (1) the headline collapsed to ~5 lines — the stamp's
    padding-right: 7rem applied at ALL widths inside the measure,
    on top of aggressive type steps (2.35/2.9/3.4rem); the padding
    is now scoped below 768px and at >=768 the headline takes a
    12em max-width, leaving clear space at its right inside the
    hero for the stamp; steps reduced to 2.35/2.65/3.0rem.
    (2) The dateline shattered mid-phrase ("LAST PRINTED 54M" /
    "AGO") — its three segments are now atomic (nowrap); wrapping
    happens only between segments, and the dateline font never
    steps up. (3) The tagline stretched (justified-looking word
    gaps) — left-aligned, natural wrap, letter-spacing <= .13em,
    and no text-align: justify anywhere. (4) The masthead wrapped
    to two lines — steps reduced to 1.85/2.15/2.6rem.
    (5) The tall-phone void — section gaps grow modestly on tall
    viewports (min-height: 800px) so the leftover splits into
    breathing room instead of one hole above the footer.

    Width math behind the caps (root font 16px; Fraunces 900
    average advance taken at a conservative 0.62em worst case):
    - Masthead "TailScope Ticker Bureau" = 23 chars -> ~14.3em of
      text. Content boxes: 768px viewport -> front-main 768 wide
      minus 2x34px padding = 700px = 43.75em (fit cap 3.06rem);
      980px viewport -> capped 920 minus padding = 852px;
      >=1100 -> 1040 minus padding = 972px = 60.75em (cap 4.26rem).
      Chosen 2.15rem @768 prints ~492px (70% of the box, and 639px
      even under 1.3x text scaling); 2.6rem @1100 prints ~595px.
    - Headline lines are separate blocks: "The tape never lies."
      20 chars @900 ~0.58em avg -> 11.6em; "Plenty of tickers do."
      21 chars italic 600 ~0.54em avg -> 11.3em. A 12em measure
      keeps each on ONE line at >=768, and the stamp's clear space
      is 700 - 12em*2.65rem = 191px @768 (>= the ~140px stamp) and
      972 - 12em*3.0rem = 396px @1100.
    """

    CSS = (SITE / "assets" / "style.css").read_text(encoding="utf-8") \
        if (SITE / "assets" / "style.css").exists() else ""

    def _media(self, query):
        start = self.CSS.index(query)
        nxt = self.CSS.find("@media", start + len(query))
        return self.CSS[start:nxt if nxt != -1 else len(self.CSS)]

    @staticmethod
    def _rule(block, selector):
        # Line-start anchored so group selectors ("h1, h2,
        # .front-mast { ... }") are not mistaken for the defining
        # rule of a single class.
        return re.search(r"(?m)^\s*" + re.escape(selector) +
                         r"\s*\{([^}]*)\}", block).group(1)

    @staticmethod
    def _rem(body, prop="font-size"):
        return float(re.search(prop + r":\s*([\d.]+)rem", body).group(1))

    def test_stamp_padding_scoped_below_768(self):
        base = self._rule(self.CSS, ".front-h")
        self.assertIn("padding-right: 7rem", base,
                      "below 768 the headline still reserves stamp room")
        wide = self._rule(self._media("@media (min-width: 768px)"),
                          ".front-h")
        self.assertIn("padding-right: 0", wide,
                      ">=768 the in-measure stamp padding must come off")
        self.assertIn("max-width: 12em", wide,
                      ">=768 the headline caps at 12em, stamp right of it")

    def test_type_steps_at_or_below_caps(self):
        m768 = self._media("@media (min-width: 768px)")
        m1100 = self._media("@media (min-width: 1100px)")
        mast = [self._rem(self._rule(self.CSS, ".front-mast")),
                self._rem(self._rule(m768, ".front-mast")),
                self._rem(self._rule(m1100, ".front-mast"))]
        head = [self._rem(self._rule(self.CSS, ".front-h")),
                self._rem(self._rule(m768, ".front-h")),
                self._rem(self._rule(m1100, ".front-h"))]
        self.assertEqual(mast, [1.85, 2.15, 2.6])
        self.assertEqual(head, [2.35, 2.65, 3.0])
        self.assertLessEqual(max(mast), 2.6, "masthead step cap")
        self.assertLessEqual(max(head), 3.0, "headline step cap")

    def test_width_math_fits(self):
        # Masthead: 23 chars at a worst-case 0.62em average advance.
        self.assertLess(23 * 0.62 * 2.15 * 16, 700,
                        "masthead must fit the 768px content box (700px)")
        self.assertLess(23 * 0.62 * 2.15 * 16 * 1.3, 700,
                        "masthead must survive 1.3x text scaling at 768")
        self.assertLess(23 * 0.62 * 2.6 * 16, 972,
                        "masthead must fit the 1100px content box (972px)")
        # Headline: each line fits the 12em measure on one line.
        self.assertLess(20 * 0.58, 12, "headline line 1 fits 12em")
        self.assertLess(21 * 0.54, 12, "headline line 2 fits 12em")
        # Stamp clear space to the right of the capped headline.
        self.assertGreater(700 - 12 * 2.65 * 16, 140,
                           "stamp clear space at 768")
        self.assertGreater(972 - 12 * 3.0 * 16, 140,
                           "stamp clear space at 1100")

    def test_dateline_segments_atomic(self):
        seg = re.search(r"\.dateline > span\s*\{([^}]*)\}", self.CSS)
        self.assertIsNotNone(seg, "dateline segment rule missing")
        self.assertIn("white-space: nowrap", seg.group(1),
                      "dateline segments must be atomic (no mid-phrase wrap)")
        # The dateline font never steps up at the width breakpoints.
        self.assertNotIn(".dateline", self._media("@media (min-width: 768px)"))
        self.assertNotIn(".dateline", self._media("@media (min-width: 1100px)"))

    def test_no_justify_and_tagline_spacing(self):
        self.assertNotIn("text-align: justify", self.CSS,
                         "justified text stretched the tagline's word gaps")
        tag = self._rule(self.CSS, ".front-tagline")
        self.assertIn("text-align: left", tag)
        spacing = float(re.search(r"letter-spacing:\s*([\d.]+)em",
                                  tag).group(1))
        self.assertLessEqual(spacing, 0.13,
                             "tagline letter-spacing cap is .13em")

    def test_tall_viewport_spacing_growth(self):
        self.assertIn("@media (min-height: 800px)", self.CSS)
        tall = self._media("@media (min-height: 800px)")

        def fold_gap(block):
            return float(re.search(
                r"margin-top:\s*([\d.]+)px",
                self._rule(block, ".lower-fold")).group(1))

        self.assertGreater(fold_gap(tall), fold_gap(self.CSS),
                           "tall viewports must grow the section gaps")
        self.assertIn(".hero", tall)
        self.assertIn(".edition-box", tall)


class TestRound12RealDataMatrix(unittest.TestCase):
    """Fix round 12: the real-data matrix. The round-10 audit was
    fixture-blind — it never rendered a non-SOL pair, so the
    quote-blind Jupiter link shipped. These tests run over the REAL
    exports: every verdict must carry its quote mint + symbol, and
    the strict matrix render (tests/render_test.js, mode "matrix")
    must report zero findings across every pool, position and
    rotated-out pool."""

    BASE58 = re.compile(r"^[1-9A-HJ-NP-Za-km-z]{32,44}$")

    def test_exports_carry_quote_fields(self):
        index = load_json(API / "index.json")
        self.assertGreater(len(index["verdicts"]), 0)
        for v in index["verdicts"]:
            self.assertIn("quote_token_address", v, v["name"])
            self.assertRegex(v["quote_token_address"] or "", self.BASE58,
                             v["name"])
            want_symbol = v["name"].rsplit(" / ", 1)[-1] if " / " in v["name"] else None
            self.assertEqual(v.get("quote_symbol"), want_symbol, v["name"])
            per_pool = load_json(API / "verdicts" / f"{v['pool_address']}.json")
            self.assertEqual(per_pool["verdict"].get("quote_token_address"),
                             v["quote_token_address"], v["name"])
        # Archived path: every history file's latest entry carries
        # the quote fields too (backfilled from the raw caches).
        for hist_path in (API / "history").glob("*.json"):
            hist = load_json(hist_path)
            if not hist.get("history"):
                continue
            last = hist["history"][-1]
            self.assertIn("quote_token_address", last, hist_path.name)
            self.assertRegex(last["quote_token_address"] or "", self.BASE58,
                             hist_path.name)

    @unittest.skipUnless(NODE, "node not available")
    def test_real_data_matrix_strict(self):
        script = str(ROOT / "tests" / "render_test.js")
        env = dict(os.environ, MATRIX_STRICT="1")
        proc = subprocess.run([NODE, script, "matrix"], capture_output=True,
                              text=True, timeout=180, env=env)
        self.assertEqual(proc.returncode, 0,
                         f"matrix strict failed:\n{proc.stdout}\n{proc.stderr}")
        self.assertIn("render-matrix-ok", proc.stdout)
        self.assertIn("findings=0", proc.stdout)


if __name__ == "__main__":
    unittest.main()
