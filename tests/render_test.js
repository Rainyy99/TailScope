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

if (mode === "badindex") {
  global.fetch = () => Promise.resolve({
    ok: true, status: 200,
    json: () => Promise.reject(new SyntaxError("Unexpected token < in JSON")),
  });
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
    console.log("render-empty-ok");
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
