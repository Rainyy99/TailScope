"use strict";
/*
 * Headless render test for site/assets/app.js using a minimal DOM stub.
 *
 * Modes:
 *   node tests/render_test.js xss      — boot with a malicious fixture
 *     verdict (name contains <script>/<img onerror>), assert it renders
 *     as inert TEXT (no SCRIPT/IMG element is ever created), open the
 *     detail view, assert the two-sided panel renders, then navigate to
 *     an unknown pool and assert the clean 404 not-found state.
 *   node tests/render_test.js badindex — index.json body is malformed
 *     JSON; assert the page degrades to an error box, not a blank page.
 */
const path = require("path");
const mode = process.argv[2] || "xss";
const APP = path.join(__dirname, "..", "site", "assets", "app.js");
const FIXTURE = require(path.join(__dirname, "fixtures", "xss-verdict.json"));

/* ---------------- minimal DOM stub ---------------- */
let createdTags = [];

function makeTextNode(text) {
  return { nodeType: 3, _text: String(text),
           get textContent() { return this._text; },
           set textContent(v) { this._text = String(v); } };
}

function makeElement(tag) {
  const node = {
    nodeType: 1,
    tagName: tag.toUpperCase(),
    children: [],
    style: {},
    hidden: false,
    value: "score-desc",
    _text: "",
    _classes: new Set(),
    _listeners: {},
    appendChild(child) { this.children.push(child); return child; },
    replaceChildren(...nodes) { this.children = nodes.slice(); this._text = ""; },
    addEventListener(type, fn) { (this._listeners[type] = this._listeners[type] || []).push(fn); },
    scrollIntoView() {},
    set className(v) { this._classes = new Set(String(v).split(/\s+/).filter(Boolean)); },
    get className() { return Array.from(this._classes).join(" "); },
    set textContent(v) { this.children = []; this._text = String(v); },
    get textContent() {
      return this._text + this.children.map((c) => c.textContent).join("");
    },
  };
  node.classList = {
    add: (c) => node._classes.add(c),
    remove: (c) => node._classes.delete(c),
    contains: (c) => node._classes.has(c),
  };
  createdTags.push(node.tagName);
  return node;
}

const registry = {};
function elementFor(id) {
  if (!registry[id]) registry[id] = makeElement("div");
  return registry[id];
}

const hashListeners = [];
global.document = {
  createElement: (tag) => makeElement(tag),
  createTextNode: (text) => makeTextNode(text),
  getElementById: (id) => elementFor(id),
};
let currentHash = "#/";
global.window = {
  location: {},
  addEventListener: (type, fn) => { if (type === "hashchange") hashListeners.push(fn); },
  scrollTo: () => {},
};
Object.defineProperty(global.window.location, "hash", {
  get: () => currentHash,
  set: (v) => { currentHash = v; },
});
global.location = global.window.location;

/* ---------------- fetch stub ---------------- */
const verdict = FIXTURE.verdict;
const ADDR = verdict.pool_address;
const indexPayload = {
  ok: true, kind: "verdict_list", api_version: "1",
  generated_at: new Date().toISOString(), snapshot_at: new Date().toISOString(),
  empty: false, count: 1, verdicts: [verdict],
};
const historyPayload = {
  ok: true, kind: "verdict_history", api_version: "1",
  generated_at: new Date().toISOString(), snapshot_at: indexPayload.snapshot_at,
  empty: false, pool_address: ADDR, count: 1, history: [verdict],
};

function okJson(payload) {
  return Promise.resolve({ ok: true, status: 200, json: () => Promise.resolve(payload) });
}
function notFound() {
  return Promise.resolve({ ok: false, status: 404, json: () => Promise.reject(new Error("no body")) });
}

/* Front-mode payloads: the top verdict is deliberately NOT first in
 * the index (the tape's top-verdict pick must be by score), and its
 * history holds 4 entries across only 3 distinct snapshot timestamps
 * (the dateline cycle number must count distinct snapshots). The
 * agent/autopsy payloads carry the edition numbers the tape prints:
 * 39 paper positions open, 0 deaths filed. */
const TOP_ADDR = "Q2sPHPdUWFMg7M7wwrQKLrn619cAucfRsmhVJffodSp";
const LOW_ADDR = "B".repeat(40);
function frontVerdict(addr, name, score, label) {
  return {
    pool_address: addr, name: name, score: score, label: label,
    verdict_at: new Date().toISOString(),
    pool_created_at: new Date(Date.now() - 86400000).toISOString(),
    reserve_in_usd: 123456, base_token_address: addr,
    red_flags: [], bull_reasons: ["real bull evidence"],
    bear_points: ["real bear point"],
    sub_scores: { demand_proof: 90, liquidity: 80, momentum_sanity: 70 },
  };
}
const frontTop = frontVerdict(TOP_ADDR, "TopCoin / SOL", 96.13, "STRONG");
const frontLow = frontVerdict(LOW_ADDR, "LowCoin / SOL", 41.5, "WEAK");
const frontIndex = {
  ok: true, kind: "verdict_list", api_version: "1",
  generated_at: new Date().toISOString(), snapshot_at: new Date().toISOString(),
  empty: false, count: 2, verdicts: [frontLow, frontTop],
};
const frontHistory = {
  ok: true, kind: "verdict_history", api_version: "1",
  generated_at: new Date().toISOString(), snapshot_at: frontIndex.snapshot_at,
  empty: false, pool_address: TOP_ADDR, count: 4,
  history: [0, 0, 1, 2].map((i) => {
    const v = frontVerdict(TOP_ADDR, "TopCoin / SOL", 90 + i, "STRONG");
    v.snapshot_at = "2026-12-02T1" + (7 + i) + ":00:00+00:00";
    return v;
  }),
};
const frontAgent = {
  ok: true, kind: "agent_track_record", api_version: "1", paper: true,
  generated_at: new Date().toISOString(),
  summary: { starting_balance_usd: 10000, cash_usd: 6100, equity_usd: 9991.6,
             realised_pnl_usd: 0, unrealised_pnl_usd: -8.4, trades: 0,
             wins: 0, losses: 0, win_rate_pct: null, open_positions: 39 },
  entries: [], open_positions: [], closed_positions: [],
};
const frontAutopsy = {
  ok: true, kind: "autopsy_feed", api_version: "1",
  generated_at: new Date().toISOString(), empty: true, count: 0,
  pools_tracked: 141, autopsies: [], note: "No autopsies yet.",
};

if (mode === "badindex") {
  global.fetch = () => Promise.resolve({
    ok: true, status: 200,
    json: () => Promise.reject(new SyntaxError("Unexpected token < in JSON")),
  });
} else if (mode === "front") {
  global.fetch = (url) => {
    if (url === "api/index.json") return okJson(frontIndex);
    if (url === "api/history/" + TOP_ADDR + ".json") return okJson(frontHistory);
    if (url === "api/agent.json") return okJson(frontAgent);
    if (url === "api/autopsy.json") return okJson(frontAutopsy);
    if (url === "api/verdicts/" + TOP_ADDR + ".json") {
      return okJson({ ok: true, kind: "verdict", verdict: frontTop });
    }
    return notFound();
  };
} else if (mode === "empty") {
  global.fetch = (url) => {
    if (url === "api/index.json") {
      return okJson({ ok: true, kind: "verdict_list", api_version: "1",
                      generated_at: new Date().toISOString(), snapshot_at: null,
                      empty: true, count: 0, verdicts: [] });
    }
    return notFound();
  };
} else {
  global.fetch = (url) => {
    if (url === "api/index.json") return okJson(indexPayload);
    if (url === "api/verdicts/" + ADDR + ".json") return okJson(FIXTURE);
    if (url === "api/history/" + ADDR + ".json") return okJson(historyPayload);
    return notFound();
  };
}

/* ---------------- seed initial state from the real index.html ------
 * The stub auto-creates elements with hidden=false, but the real page
 * starts with #view-app / #view-detail / the status boxes hidden.
 * Parse the real HTML and pre-create every id'd element with the
 * hidden flag its tag actually carries, so boot/navigation behaviour
 * (the Explore-button regression test) is exercised faithfully. */
const fs = require("fs");
const REAL_HTML = fs.readFileSync(path.join(__dirname, "..", "site", "index.html"), "utf8");
for (const tagMatch of REAL_HTML.matchAll(/<[a-zA-Z][^>]*>/g)) {
  const tag = tagMatch[0];
  const idMatch = tag.match(/\bid="([^"]+)"/);
  if (!idMatch) continue;
  const node = elementFor(idMatch[1]);
  if (/\shidden(?=[\s>])/.test(tag)) node.hidden = true;
}

/* ---------------- assertions ---------------- */
function fail(msg) { console.error("RENDER TEST FAIL: " + msg); process.exit(1); }
function flush() { return new Promise((r) => setImmediate(r)); }
async function flushAll() { for (let i = 0; i < 12; i++) await flush(); }

function allText(node) { return node.textContent; }
function findAll(node, pred, out) {
  out = out || [];
  (node.children || []).forEach((c) => {
    if (c.nodeType === 1) { if (pred(c)) out.push(c); findAll(c, pred, out); }
  });
  return out;
}

(async () => {
  require(APP);
  await flushAll();

  const grid = elementFor("verdict-grid");
  const screenerStatus = elementFor("screener-status");
  const detailStatus = elementFor("detail-status");
  const detailBody = elementFor("detail-body");

  if (mode === "badindex") {
    if (screenerStatus.hidden) fail("badindex: error box stayed hidden (blank page risk)");
    if (!allText(screenerStatus).includes("Could not load verdicts")) {
      fail("badindex: unexpected status text: " + allText(screenerStatus));
    }
    /* No data -> the big tape falls back to brand lines only (no
     * invented edition numbers), and no cycle number is invented. */
    const badTape = allText(elementFor("big-tape-track"));
    if (!badTape.includes("THE TAPE NEVER LIES")) {
      fail("badindex: tape should fall back to brand lines, got: " + badTape);
    }
    if (badTape.includes("POOLS ON THE WIRE") || badTape.includes("DEATHS FILED")) {
      fail("badindex: tape must not invent edition numbers: " + badTape);
    }
    if (allText(elementFor("dateline-cycle")).includes("CYCLE")) {
      fail("badindex: dateline must not invent a cycle number");
    }
    /* The index box degrades the same way: no payloads, no numbers —
     * the paper row must not show an equity figure, the wire row no
     * count, the edition header no cycle. */
    if (allText(elementFor("edition-paper")).includes("$")) {
      fail("badindex: edition paper row invented an equity figure: " +
           allText(elementFor("edition-paper")));
    }
    if (/[1-9]/.test(allText(elementFor("edition-wire")))) {
      fail("badindex: edition wire row invented a count: " +
           allText(elementFor("edition-wire")));
    }
    if (allText(elementFor("edition-cycle")).includes("CYCLE")) {
      fail("badindex: edition header must not invent a cycle number");
    }
    console.log("render-badindex-ok");
    return;
  }

  if (mode === "empty") {
    if (screenerStatus.hidden) fail("empty: status box stayed hidden");
    if (!allText(screenerStatus).includes("No verdicts published yet")) {
      fail("empty: unexpected status text: " + allText(screenerStatus));
    }
    if (grid.children.length !== 0) fail("empty: grid should have no cards");
    if (!allText(elementFor("freshness-line")).includes("No snapshot")) {
      fail("empty: freshness line should say no snapshot");
    }
    /* Empty store -> the tape prints no verdict and no counts it
     * never loaded (agent/autopsy 404 in this mode), and the
     * dateline stays numberless. (The stub does not seed element
     * text from the HTML, so the invariant checked here is that
     * app.js never ADDS a cycle number — the static "WIRE OPEN" is
     * template text.) */
    const emptyTape = allText(elementFor("big-tape-track"));
    if (emptyTape.includes("STRONG")) {
      fail("empty: tape must not print a verdict from an empty store: " + emptyTape);
    }
    if (emptyTape.includes("DEATHS FILED") || emptyTape.includes("PAPER POSITIONS OPEN")) {
      fail("empty: tape must not print counts from payloads that failed to load: " + emptyTape);
    }
    if (allText(elementFor("dateline-cycle")).includes("CYCLE")) {
      fail("empty: dateline must not invent a cycle number, got: " + allText(elementFor("dateline-cycle")));
    }
    /* Index box on an empty store: the wire row may report the
     * store's real 0 (the payload's own count) or stay numberless,
     * but the paper/morgue rows — whose payloads 404 in this mode —
     * must degrade to their numberless texts, and the edition
     * header carries no cycle. */
    const emWire = allText(elementFor("edition-wire"));
    if (!/^(0 verdicts|verdicts), argued from both sides$/.test(emWire)) {
      fail("empty: edition wire row should report 0 or stay numberless, got: " + emWire);
    }
    if (allText(elementFor("edition-paper")) !== "ledger public") {
      fail("empty: edition paper row should degrade to 'ledger public', got: " +
           allText(elementFor("edition-paper")));
    }
    if (allText(elementFor("edition-morgue")) !== "Filed with what the signals said at the time") {
      fail("empty: edition morgue row should degrade to its numberless text, got: " +
           allText(elementFor("edition-morgue")));
    }
    if (allText(elementFor("edition-cycle")).includes("CYCLE")) {
      fail("empty: edition header must not invent a cycle number");
    }
    console.log("render-empty-ok");
    return;
  }

  if (mode === "front") {
    /* Fix round 6: the big tape prints the REAL cycle — the top
     * verdict picked BY SCORE (not position), the edition numbers
     * from the agent/autopsy payloads — in two identical chunks for
     * the seamless feed loop; the dateline cycle number is derived
     * from distinct snapshots in the top pool's history; and the
     * template itself carries neither the thin top tape nor the
     * removed specimen slip. */
    const track = elementFor("big-tape-track");
    if (track.children.length !== 2) {
      fail("front: tape track should hold exactly 2 chunks, got " + track.children.length);
    }
    if (track.children[0].textContent !== track.children[1].textContent) {
      fail("front: tape chunks must be identical for the seamless loop");
    }
    const tapeText = allText(track);
    for (const needle of ["TopCoin / SOL", "96.13", "STRONG",
                          "2 POOLS ON THE WIRE", "39 PAPER POSITIONS OPEN",
                          "0 DEATHS FILED",
                          "EVERY VERDICT ARGUED FROM BOTH SIDES"]) {
      if (!tapeText.includes(needle)) {
        fail("front: tape print missing '" + needle + "': " + tapeText);
      }
    }
    if (tapeText.includes("LowCoin")) fail("front: tape picked the wrong verdict");
    const dateline = allText(elementFor("dateline-cycle"));
    if (!dateline.includes("CYCLE 03")) {
      fail("front: dateline should derive CYCLE 03 from distinct snapshots, got: " + dateline);
    }
    /* Fix round 7: the lower fold's index box prints the SAME
     * edition from the same payloads — fixture verdict count, the
     * agent's open positions + equity (thousands separator, cents),
     * zero deaths in the "not yet" wording — and its header carries
     * the same derived cycle number as the dateline. */
    if (allText(elementFor("edition-cycle")) !== "CYCLE 03") {
      fail("front: edition header should carry the derived cycle, got: " +
           allText(elementFor("edition-cycle")));
    }
    if (allText(elementFor("edition-wire")) !== "2 verdicts, argued from both sides") {
      fail("front: edition wire row wrong: " + allText(elementFor("edition-wire")));
    }
    const edPaper = allText(elementFor("edition-paper"));
    if (edPaper !== "39 open · equity $9,991.60 · ledger public") {
      fail("front: edition paper row wrong: " + edPaper);
    }
    if (allText(elementFor("edition-morgue")) !== "No deaths filed — yet") {
      fail("front: edition morgue row wrong: " + allText(elementFor("edition-morgue")));
    }
    if (createdTags.includes("SCRIPT") || createdTags.includes("IMG")) {
      fail("front: a SCRIPT/IMG element was created from API data");
    }
    if (REAL_HTML.includes("specimen")) fail("front: specimen still in the template");
    if (REAL_HTML.includes('class="tape"')) fail("front: thin top tape still in the template");
    if (!REAL_HTML.includes("THE TAPE — AS PRINTED THIS CYCLE")) {
      fail("front: big-tape label missing from the template");
    }
    console.log("render-front-ok");
    return;
  }

  if (mode === "nav") {
    /* Regression test for the dead Explore button (owner's phone):
     * boot on the front, navigate by hashchange AND by the Explore
     * anchor's own click handler, assert the views actually swap. */
    const front = elementFor("view-front");
    const app = elementFor("view-app");
    if (front.hidden) fail("nav: front should be visible after boot on #/");
    if (!app.hidden) fail("nav: app view should start hidden on #/");

    currentHash = "#/verdicts";
    hashListeners.forEach((fn) => fn());
    await flushAll();
    if (!front.hidden) fail("nav: front should hide after hashchange to #/verdicts");
    if (app.hidden) fail("nav: app should show after hashchange to #/verdicts");

    currentHash = "#/";
    hashListeners.forEach((fn) => fn());
    await flushAll();
    if (front.hidden) fail("nav: front should return after hashchange to #/");
    if (!app.hidden) fail("nav: app should hide again after hashchange to #/");

    const explore = elementFor("explore-btn");
    const clickHandlers = (explore._listeners && explore._listeners.click) || [];
    if (clickHandlers.length === 0) {
      fail("nav: no click handler registered on the Explore anchor");
    }
    clickHandlers.forEach((fn) => fn({ preventDefault() {} }));
    await flushAll();
    if (currentHash !== "#/verdicts") {
      fail("nav: Explore click should set the hash to #/verdicts, got " + currentHash);
    }
    if (!front.hidden) fail("nav: front should hide after the Explore click");
    if (app.hidden) fail("nav: app should show after the Explore click");

    console.log("render-nav-ok");
    return;
  }

  /* --- screener with malicious verdict --- */
  if (createdTags.includes("SCRIPT") || createdTags.includes("IMG")) {
    fail("a SCRIPT/IMG element was created from API data");
  }
  const cards = findAll(grid, (n) => n.className.split(/\s+/).includes("card"));
  if (cards.length !== 1) fail("expected 1 verdict card, got " + cards.length);
  if (!allText(cards[0]).includes(verdict.name)) {
    fail("malicious name not present as inert text on the card");
  }
  if (cards[0].href !== "#/pool/" + ADDR) fail("card link wrong: " + cards[0].href);

  /* --- detail view --- */
  currentHash = "#/pool/" + ADDR;
  hashListeners.forEach((fn) => fn());
  await flushAll();
  if (createdTags.includes("SCRIPT") || createdTags.includes("IMG")) {
    fail("a SCRIPT/IMG element was created in the detail view");
  }
  const sides = findAll(detailBody, (n) => n.className.startsWith("side"));
  if (sides.length !== 2) fail("expected 2 two-sided panels, got " + sides.length);
  const detailText = allText(detailBody);
  if (!detailText.includes("Bull case")) fail("bull panel missing");
  if (!detailText.includes("Bear case")) fail("bear panel missing");
  if (!detailText.includes(verdict.bear_points[0])) fail("malicious bear point not rendered as text");
  if (!detailText.includes("Red flags")) fail("red-flag box missing");
  if (!detailText.includes("Verdict history")) fail("timeline missing");
  if (!detailText.includes("Wash-trading signature")) fail("flag text not humanised");

  /* --- unknown pool -> clean 404 state --- */
  const UNKNOWN = "A".repeat(40); // valid base58 shape, no verdict file
  currentHash = "#/pool/" + UNKNOWN;
  hashListeners.forEach((fn) => fn());
  await flushAll();
  if (detailStatus.hidden) fail("404: not-found box stayed hidden");
  if (!allText(detailStatus).includes("Pool not found")) {
    fail("404: unexpected status text: " + allText(detailStatus));
  }

  /* --- invalid address -> clean rejection, no fetch crash --- */
  currentHash = "#/pool/<script>alert(1)</script>";
  hashListeners.forEach((fn) => fn());
  await flushAll();
  if (!allText(detailStatus).includes("Pool not found")) {
    fail("invalid address was not rejected cleanly");
  }
  if (createdTags.includes("SCRIPT")) fail("SCRIPT element created via routing");

  console.log("render-xss-ok");
})().catch((err) => fail(err && err.stack ? err.stack : String(err)));
