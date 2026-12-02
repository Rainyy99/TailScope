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
        html = INDEX_HTML.read_text(encoding="utf-8")
        css = (SITE / "assets" / "style.css").read_text(encoding="utf-8")
        for blob, name in ((html, "index.html"), (css, "style.css")):
            self.assertNotIn("http://", blob, f"external asset in {name}")
            self.assertNotIn("https://", blob, f"external asset in {name}")
            self.assertNotIn("//cdn", blob, f"CDN reference in {name}")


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
                             ("empty", "render-empty-ok")):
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


if __name__ == "__main__":
    unittest.main()
