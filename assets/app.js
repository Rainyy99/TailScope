"use strict";
/*
 * TailScope — Ticker Tape front end (design2: clean front, wire
 * screener, two-sided detail with the WHO EXECUTES? panel).
 *
 * Security contract: every string that comes from the API (pool names,
 * reasons, flags) is attacker-controlled. This file NEVER assigns API
 * data to innerHTML and never builds HTML strings from API data. All
 * rendering goes through createElement + textContent, which the DOM
 * guarantees cannot create elements. escapeHtml below is defence in
 * depth for any future string-template use, and is covered by tests.
 *
 * Decay contract: age_status is recomputed in the browser from
 * verdict_at, using the exact thresholds of the scoring engine
 * (tailscope/scoring.py: DECAY_FRESH_S=15m, DECAY_AGING_S=2h,
 * DECAY_STALE_S=12h). The age_status stored in the export is a
 * snapshot-time value and is NOT trusted for display.
 */

/* ---------------- pure helpers (unit-testable) ---------------- */

var DECAY_FRESH_MS = 15 * 60 * 1000;
var DECAY_AGING_MS = 2 * 3600 * 1000;
var DECAY_STALE_MS = 12 * 3600 * 1000;
var DECAY_STAGES = ["fresh", "aging", "stale", "dead"];

var LABELS = ["STRONG", "WATCH", "WEAK", "AVOID", "INSUFFICIENT_DATA"];

var FLAG_TEXT = {
  WASH_SIGNATURE: "Wash-trading signature — volume is large but unique traders are few, so demand may be manufactured",
  SINGLE_TRADER: "Single-trader pool — activity traces back to one wallet",
  SELL_PRESSURE: "Sell pressure — sellers dominate buyers",
  NO_LIQUIDITY: "No liquidity — reserve is zero, exits are impossible",
  UNKNOWN_LIQUIDITY: "Liquidity unknown — reserve not reported for this pool yet",
  THIN_LIQUIDITY_CHURN: "Thin liquidity with heavy churn — slippage risk is high",
  EXTREME_PRICE_MOVE: "Extreme price move — price action is parabolic or collapsing",
  INFANT_PUMP: "Infant pump — brand-new pool with an outsized price spike"
};

function escapeHtml(value) {
  return String(value == null ? "" : value)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

function parseTime(iso) {
  if (!iso) return null;
  var t = Date.parse(iso);
  return isNaN(t) ? null : t;
}

/* Mirrors tailscope.scoring.decay_status exactly. */
function decayStatus(verdictAtIso, nowMs) {
  var t = parseTime(verdictAtIso);
  if (t === null) return "dead";
  var age = nowMs - t;
  if (age < DECAY_FRESH_MS) return "fresh";
  if (age < DECAY_AGING_MS) return "aging";
  if (age < DECAY_STALE_MS) return "stale";
  return "dead";
}

/* F4: the front page's staleness test — the SAME 12h threshold the
 * screener's freshness line uses (DECAY_STALE_MS). True only when a
 * snapshot timestamp exists and is older than the threshold; a
 * missing/unparseable snapshot is not "stale", it is unknown, and
 * the front simply prints no age for it. */
function snapshotStale(indexPayload, nowMs) {
  if (!indexPayload || !indexPayload.snapshot_at) return false;
  var t = parseTime(indexPayload.snapshot_at);
  if (t === null) return false;
  return nowMs - t > DECAY_STALE_MS;
}

function flagText(code) {
  if (Object.prototype.hasOwnProperty.call(FLAG_TEXT, code)) return FLAG_TEXT[code];
  return String(code).toLowerCase().replace(/_/g, " ");
}

function fmtScore(score) {
  if (typeof score !== "number" || !isFinite(score)) return "—";
  return (Math.round(score * 100) / 100).toString();
}

function fmtUsd(value) {
  if (value === null || value === undefined || typeof value !== "number" || !isFinite(value)) {
    return "unknown";
  }
  if (value >= 1e6) return "$" + (value / 1e6).toFixed(2) + "M";
  if (value >= 1e3) return "$" + (value / 1e3).toFixed(1) + "K";
  /* Fix round 12: a non-zero sub-cent value (a dust-sized reserve)
   * must not round away to "$0.00" — the same significant-figure
   * form fmtPrice uses. Exactly zero still prints "$0.00": zero is
   * zero, and a NO_LIQUIDITY pool's reserve really is nothing. */
  if (value > 0 && value < 0.01) return "$" + value.toPrecision(3);
  return "$" + value.toFixed(2);
}

function fmtUtc(iso) {
  var t = parseTime(iso);
  if (t === null) return "unknown time";
  return new Date(t).toISOString().replace("T", " ").slice(0, 16) + " UTC";
}

function fmtAge(iso, nowMs) {
  var t = parseTime(iso);
  if (t === null) return "";
  var s = Math.max(0, Math.floor((nowMs - t) / 1000));
  if (s < 60) return s + "s ago";
  if (s < 3600) return Math.floor(s / 60) + "m ago";
  if (s < 86400) return Math.floor(s / 3600) + "h ago";
  return Math.floor(s / 86400) + "d ago";
}

function isValidPoolAddress(addr) {
  return typeof addr === "string" && /^[1-9A-HJ-NP-Za-km-z]{32,44}$/.test(addr);
}

/* Exact money for the track record (fmtUsd is the compact display form;
 * P&L and equity must reconcile to the cent, so no K/M rounding here). */
function fmtMoney(value) {
  if (value === null || value === undefined || typeof value !== "number" || !isFinite(value)) {
    return "unknown";
  }
  var parts = Math.abs(value).toFixed(2).split(".");
  parts[0] = parts[0].replace(/\B(?=(\d{3})+(?!\d))/g, ",");
  /* F9: a value that rounds to zero carries no sign — "-$0.00" is a
   * printing artefact, not a loss. */
  var sign = value < 0 && parts.join(".") !== "0.00" ? "-$" : "$";
  return sign + parts.join(".");
}

function fmtSignedMoney(value) {
  if (typeof value !== "number" || !isFinite(value)) return "—";
  return (value > 0 ? "+" : "") + fmtMoney(value);
}

/* Token-price format (fix round 12 documents the rule): at or above
 * a cent, prices print like money (fmtMoney — 2 decimals, thousands
 * separators). Below a cent they print with 3 SIGNIFICANT FIGURES
 * (2.17e-06 -> "$0.00000217"), so a real micro price never rounds
 * away to "$0.00". Zero, negative, missing or non-finite prices are
 * not prices at all and print "unknown". fmtUsd applies the same
 * sub-cent rule to reserve figures. */
function fmtPrice(value) {
  if (value === null || value === undefined || typeof value !== "number" || !isFinite(value) || value <= 0) {
    return "unknown";
  }
  if (value >= 0.01) return fmtMoney(value);
  return "$" + value.toPrecision(3);
}

function fmtPct(value) {
  if (value === null || value === undefined || typeof value !== "number" || !isFinite(value)) {
    return "—";
  }
  return (value > 0 ? "+" : "") + (Math.round(value * 100) / 100).toString() + "%";
}

/* The ONLY outbound execution path: a plain Jupiter swap link the user
 * opens and signs in their own wallet. TailScope never holds keys.
 * Jupiter's current deep-link format is query-based with explicit mints
 * (sell = the pool's quote mint, buy = the token); the legacy
 * /swap/SOL-<mint> path format is ignored by jup.ag, which falls back
 * to SOL->USDC.
 * Fix round 12: the sell side is the pool's ACTUAL quote mint — a
 * USDC-quoted pool must pre-fill a USDC sell, not SOL (the round-12
 * matrix caught 20 pools, wire + rotated, selling the wrong side).
 * Verdicts scored before the pipeline carried quote_token_address
 * (and any malformed quote value) fall back to wrapped SOL, the
 * pre-round-12 behaviour. */
var WSOL_MINT = "So11111111111111111111111111111111111111112";
function jupiterUrl(baseTokenAddress, quoteTokenAddress) {
  if (!isValidPoolAddress(baseTokenAddress)) return null;
  var sell = isValidPoolAddress(quoteTokenAddress) ? quoteTokenAddress : WSOL_MINT;
  return "https://jup.ag/swap?sell=" + sell + "&buy=" + baseTokenAddress;
}

/* The quote symbol a verdict names for its pair: the exported
 * quote_symbol when present, else the quote side of the pair name
 * ("STONK / USDC" -> "USDC"), else SOL (the historical default). */
function quoteSymbol(verdict) {
  if (verdict && typeof verdict.quote_symbol === "string" && verdict.quote_symbol) {
    return verdict.quote_symbol;
  }
  var name = verdict && typeof verdict.name === "string" ? verdict.name : "";
  var idx = name.lastIndexOf(" / ");
  if (idx >= 0 && name.slice(idx + 3).trim()) return name.slice(idx + 3).trim();
  return "SOL";
}

/* Ticker-tape direction arrow for a verdict, by label. */
function scoreArrow(verdict) {
  if (!verdict) return "";
  if (verdict.label === "STRONG" || verdict.label === "WATCH") return "▲";
  if (verdict.label === "WEAK" || verdict.label === "AVOID") return "▼";
  return "·";
}

/* The agent's locked open rules (tailscope/agent.py): label STRONG,
 * score >= 70, zero red flags, and a valid price at cycle time. The
 * exported verdict JSON carries no price, so the stance derived here
 * covers label/score/flags exactly and treats price honestly: a
 * qualifying verdict is one the agent opens on at the next cycle
 * PROVIDED a valid live price is available then. Nothing here ever
 * claims a paper execution happened — positions are read verbatim
 * from api/agent.json, never invented.
 *
 * Returns one of:
 *   {kind:"open", position}   — an open paper position exists for the pool
 *   {kind:"qualifies"}        — passes label/score/flags gates
 *   {kind:"refused", reasons} — names every failed gate
 *   {kind:"unknown"}          — verdict or track record unavailable
 */
var AGENT_OPEN_MIN_SCORE = 70;
function agentStance(verdict, agentPayload) {
  if (!verdict || typeof verdict !== "object") return { kind: "unknown" };
  if (!agentPayload || agentPayload.ok !== true ||
      !Array.isArray(agentPayload.open_positions)) {
    return { kind: "unknown" };
  }
  for (var i = 0; i < agentPayload.open_positions.length; i++) {
    var pos = agentPayload.open_positions[i];
    if (pos && pos.pool_address === verdict.pool_address) {
      return { kind: "open", position: pos };
    }
  }
  var reasons = [];
  if (verdict.label !== "STRONG") {
    reasons.push("label is " + String(verdict.label || "unknown").replace(/_/g, " ") +
      ", not STRONG");
  }
  if (typeof verdict.score !== "number" || !isFinite(verdict.score) ||
      verdict.score < AGENT_OPEN_MIN_SCORE) {
    reasons.push("score " + fmtScore(verdict.score) + " is below the agent's " +
      AGENT_OPEN_MIN_SCORE + " minimum");
  }
  var flags = Array.isArray(verdict.red_flags) ? verdict.red_flags : [];
  if (flags.length > 0) {
    reasons.push(flags.length + " red flag" + (flags.length > 1 ? "s" : "") +
      " present: " + flags.map(flagText).join("; "));
  }
  if (reasons.length > 0) return { kind: "refused", reasons: reasons };
  return { kind: "qualifies" };
}

/* The agent's remaining locked rules (tailscope/agent.py), mirrored
 * as constants for the order slip's exit side. api/agent.json's
 * exported rules carry stake_usd / take_profit_pct / stop_loss_pct
 * as numbers (agentRules reads those live); the score gates exist
 * in the export only as prose, so they stay constants here —
 * AGENT_OPEN_MIN_SCORE above and the decay floor below (agent.py
 * CLOSE_SCORE_FLOOR, TAKE_PROFIT_PCT, STOP_LOSS_PCT, STAKE_USD). */
var AGENT_TAKE_PROFIT_PCT = 50;
var AGENT_STOP_LOSS_PCT = -30;
var AGENT_DECAY_FLOOR = 50;
var AGENT_DEFAULT_STAKE_USD = 100;

function _ruleNumber(rules, key, fallback) {
  var v = rules && typeof rules === "object" ? rules[key] : null;
  return typeof v === "number" && isFinite(v) ? v : fallback;
}

/* The rules the order slip prints, resolved from the track record's
 * own exported config where it carries numbers, else the locked
 * constants from tailscope/agent.py. Never invented: every number
 * here is either in api/agent.json or in agent.py. */
function agentRules(agentPayload) {
  var rules = agentPayload && agentPayload.ok === true ? agentPayload.rules : null;
  return {
    stakeUsd: _ruleNumber(rules, "stake_usd", AGENT_DEFAULT_STAKE_USD),
    minScore: AGENT_OPEN_MIN_SCORE,
    decayFloor: AGENT_DECAY_FLOOR,
    tpPct: _ruleNumber(rules, "take_profit_pct", AGENT_TAKE_PROFIT_PCT),
    slPct: _ruleNumber(rules, "stop_loss_pct", AGENT_STOP_LOSS_PCT)
  };
}

function _rulePct(v) {
  var n = Math.round(Math.abs(v) * 100) / 100;
  return (v < 0 ? "−" : "+") + n + "%";
}

/* The slip's checklist: every entry condition of the agent's locked
 * open rules, evaluated against the CURRENT verdict. The price gate
 * cannot be evaluated here — the verdict export carries no price —
 * so it is reported as a cycle-time check, exactly as agentStance
 * treats it: the desk verifies a valid price when the cycle runs. */
function orderChecks(verdict, rules) {
  rules = rules || agentRules(null);
  var checks = [];
  var label = verdict && verdict.label ? String(verdict.label) : "unknown";
  checks.push({
    text: label === "STRONG" ? "Label is STRONG"
      : "Label is " + label.replace(/_/g, " ") + ", not STRONG",
    status: label === "STRONG" ? "pass" : "fail"
  });
  var scoreOk = !!verdict && typeof verdict.score === "number" &&
    isFinite(verdict.score) && verdict.score >= rules.minScore;
  checks.push({
    text: scoreOk
      ? "Score " + fmtScore(verdict.score) + " ≥ " + rules.minScore
      : "Score " + fmtScore(verdict && verdict.score) + " is below the " +
        rules.minScore + " minimum",
    status: scoreOk ? "pass" : "fail"
  });
  var flags = verdict && Array.isArray(verdict.red_flags) ? verdict.red_flags : [];
  checks.push({
    text: flags.length === 0
      ? "Red flags: 0"
      : "Red flags: " + flags.length + " — " + flags.map(flagText).join("; "),
    status: flags.length === 0 ? "pass" : "fail"
  });
  checks.push({
    text: "Valid live price — verified by the desk at cycle time " +
      "(the verdict export carries no price)",
    status: "cycle"
  });
  return checks;
}

/* The natural-language half of the order: one instruction an agent
 * (or a reader) can act on, templated from the verdict's real pair
 * and the desk's real rules. This is the same rule set the paper
 * agent runs every cycle — printed per token, not decoration.
 * F6: the exit side mirrors agent.py exactly — exits are evaluated
 * ONLY when a scoring cycle runs (~2h), never in real time, in the
 * code's priority order (red flags, then verdict decay, then
 * take-profit / stop-loss), and the decay exit is the code's full
 * rule: label WEAK / AVOID / INSUFFICIENT_DATA OR score below the
 * floor — not score alone, and never in real time. */
function orderInstruction(verdict, rules) {
  rules = rules || agentRules(null);
  var pair = (verdict && verdict.name) || "this pool";
  var stake = rules.stakeUsd % 1 === 0 ? "$" + rules.stakeUsd
    : fmtMoney(rules.stakeUsd);
  return "Open a " + stake + " paper position in " + pair +
    " if and only if the current verdict is STRONG with score ≥ " +
    rules.minScore + " and zero red flags. Nothing exits in real " +
    "time — exits are evaluated only when a scoring cycle runs " +
    "(about every 2h). At the next cycle, close the position if a " +
    "red flag has appeared, or the verdict has decayed (label WEAK, " +
    "AVOID or INSUFFICIENT_DATA, or score below " + rules.decayFloor +
    "), or the price return reaches " + _rulePct(rules.tpPct) +
    " (take-profit) or " + _rulePct(rules.slPct) + " (stop-loss). " +
    "One position per pool. Paper only — no real funds.";
}

var ORDER_STATUS = {
  open: "POSITION_OPEN", qualifies: "QUALIFIES",
  refused: "REFUSED", unknown: "UNKNOWN"
};

/* The structured half of the order: the same instruction as a
 * machine-readable ticket. entry{} states the REQUIREMENTS (the
 * gates), exit{} the locked exit rules; status is the desk's real
 * stance from agentStance — never a claim that a tap ordered
 * anything. F6: exit{} mirrors the instruction (and agent.py)
 * exactly — evaluation happens at cycle time, and the decay exit
 * carries the code's label set alongside the score floor. When the
 * slip is printed for a rotated-out pool (fix round 10, F1), opts
 * marks the ticket's basis as the last filed verdict. */
function orderTicket(verdict, agentPayload, opts) {
  var rules = agentRules(agentPayload);
  var stance = agentStance(verdict, agentPayload);
  var ticket = {
    order: "PAPER_BUY",
    pool: verdict ? verdict.pool_address : null,
    mint: verdict ? (verdict.base_token_address || null) : null,
    stake_usd: rules.stakeUsd,
    entry: { label: "STRONG", min_score: rules.minScore, red_flags: 0 },
    exit: {
      evaluated: "at_cycle",
      tp_pct: rules.tpPct, sl_pct: rules.slPct,
      on_red_flag: true, on_decay_below: rules.decayFloor,
      decay_labels: ["WEAK", "AVOID", "INSUFFICIENT_DATA"]
    },
    status: ORDER_STATUS[stance.kind] || "UNKNOWN"
  };
  if (opts && opts.archived) ticket.basis = "last_filed_verdict";
  return ticket;
}

/* Everything the order slip renders, in one pure bundle. */
function orderSlip(verdict, agentPayload, opts) {
  var rules = agentRules(agentPayload);
  return {
    rules: rules,
    stance: agentStance(verdict, agentPayload),
    checks: orderChecks(verdict, rules),
    instruction: orderInstruction(verdict, rules),
    ticket: orderTicket(verdict, agentPayload, opts)
  };
}

function filterVerdicts(verdicts, label) {
  if (!label || label === "ALL") return verdicts.slice();
  return verdicts.filter(function (v) { return v.label === label; });
}

function sortVerdicts(verdicts, mode) {
  var out = verdicts.slice();
  if (mode === "score-asc") {
    out.sort(function (a, b) { return a.score - b.score; });
  } else if (mode === "name-asc") {
    out.sort(function (a, b) { return String(a.name).localeCompare(String(b.name)); });
  } else if (mode === "newest") {
    out.sort(function (a, b) {
      return (parseTime(b.pool_created_at) || 0) - (parseTime(a.pool_created_at) || 0);
    });
  } else {
    out.sort(function (a, b) { return b.score - a.score; });
  }
  return out;
}

/* The front page's big tape prints the single strongest verdict of
 * the loaded snapshot. The index is documented as best-first, but
 * the pick is made by score so it stays correct whatever the order. */
function topVerdict(verdicts) {
  if (!Array.isArray(verdicts)) return null;
  var best = null;
  for (var i = 0; i < verdicts.length; i++) {
    var v = verdicts[i];
    if (v && typeof v.score === "number" && isFinite(v.score) &&
        (best === null || v.score > best.score)) {
      best = v;
    }
  }
  return best;
}

/* The export carries NO cycle counter (index.json / api.json have no
 * such field, and none may be invented). The dateline's cycle number
 * is therefore DERIVED from stored history: the number of DISTINCT
 * snapshot timestamps in the current top verdict's history file —
 * i.e. the number of wire cycles in which that verdict has been
 * issued. With the present data the top pool has appeared in every
 * snapshot the bureau has run, so the number equals the total
 * snapshot count; if the history cannot be loaded, the dateline
 * omits the number entirely rather than guessing. */
function cycleCount(historyPayload) {
  if (!historyPayload || !Array.isArray(historyPayload.history)) return 0;
  var seen = {};
  historyPayload.history.forEach(function (entry) {
    var t = entry && (entry.snapshot_at || entry.verdict_at);
    if (t) seen[t] = true;
  });
  return Object.keys(seen).length;
}

/* Brand-only print for the big tape — used verbatim when no data has
 * loaded (and as the static fallback baked into index.html). It
 * carries no numbers, because numbers on the tape are data and data
 * is printed from the payloads or not at all. */
var TAPE_BRAND = "THE TAPE NEVER LIES ···· READING THE LONG TAIL ···· " +
  "EVERY VERDICT ARGUED FROM BOTH SIDES ···· PAPER TRADES, PUBLIC LEDGER ···· " +
  "WHEN A VERDICT DIES, WE PUBLISH THE AUTOPSY ···· ";

/* The line the front page's big tape prints this cycle, built ONLY
 * from payloads the app already fetched (index / agent / autopsy):
 * the top verdict by score, then the edition numbers that exist —
 * pools on the wire (index count), paper positions open (agent
 * summary), deaths filed (autopsy count) — closing with the brand
 * line. Any missing or malformed payload simply omits its piece;
 * if nothing usable exists at all, the tape falls back to the
 * brand-only print. Numbers are NEVER invented. */
function tapeLine(indexPayload, agentPayload, autopsyPayload) {
  var parts = [];
  var top = indexPayload && Array.isArray(indexPayload.verdicts)
    ? topVerdict(indexPayload.verdicts) : null;
  if (top) {
    parts.push((top.name || "Unnamed pool") + " " + fmtScore(top.score) +
      " " + scoreArrow(top) + " " +
      String(top.label || "").replace(/_/g, " "));
  }
  if (indexPayload && typeof indexPayload.count === "number" &&
      isFinite(indexPayload.count)) {
    parts.push(indexPayload.count + " POOLS ON THE WIRE");
  } else if (top) {
    parts.push(indexPayload.verdicts.length + " POOLS ON THE WIRE");
  }
  var open = agentPayload && agentPayload.summary &&
    typeof agentPayload.summary.open_positions === "number" &&
    isFinite(agentPayload.summary.open_positions)
    ? agentPayload.summary.open_positions : null;
  if (open !== null) parts.push(open + " PAPER POSITIONS OPEN");
  var deaths = null;
  if (autopsyPayload && typeof autopsyPayload.count === "number" &&
      isFinite(autopsyPayload.count)) {
    deaths = autopsyPayload.count;
  } else if (autopsyPayload && Array.isArray(autopsyPayload.autopsies)) {
    deaths = autopsyPayload.autopsies.length;
  }
  if (deaths !== null) parts.push(deaths + " DEATHS FILED");
  if (parts.length === 0) return TAPE_BRAND;
  parts.push("EVERY VERDICT ARGUED FROM BOTH SIDES");
  return parts.join(" ···· ") + " ···· ";
}

/* "CYCLE 07" — the dateline and the front's index box share ONE
 * derived cycle number (see cycleCount), formatted in one place.
 * Zero-padded below 10, as the dateline has printed it since
 * round 4; anything unusable yields "" (no label, never a guess). */
function cycleLabel(n) {
  if (typeof n !== "number" || !isFinite(n) || n <= 0) return "";
  return "CYCLE " + (n < 10 ? "0" + n : String(n));
}

/* The front's "Inside this edition" index box prints the same
 * edition numbers as the big tape, extracted from the payloads the
 * app already fetched — index count (verdicts on the wire), agent
 * summary (paper positions open + equity), autopsy count (deaths
 * filed). Every fact is null when its payload is missing or
 * malformed, so the row texts below can degrade by OMISSION —
 * a number is printed only when a payload actually carries it. */
function editionFacts(indexPayload, agentPayload, autopsyPayload) {
  var facts = { verdicts: null, open: null, equity: null, deaths: null };
  if (indexPayload) {
    if (typeof indexPayload.count === "number" && isFinite(indexPayload.count)) {
      facts.verdicts = indexPayload.count;
    } else if (Array.isArray(indexPayload.verdicts)) {
      facts.verdicts = indexPayload.verdicts.length;
    }
  }
  var s = agentPayload && agentPayload.summary;
  if (s) {
    if (typeof s.open_positions === "number" && isFinite(s.open_positions)) {
      facts.open = s.open_positions;
    }
    if (typeof s.equity_usd === "number" && isFinite(s.equity_usd)) {
      facts.equity = s.equity_usd;
    }
  }
  if (autopsyPayload) {
    if (typeof autopsyPayload.count === "number" && isFinite(autopsyPayload.count)) {
      facts.deaths = autopsyPayload.count;
    } else if (Array.isArray(autopsyPayload.autopsies)) {
      facts.deaths = autopsyPayload.autopsies.length;
    }
  }
  return facts;
}

function editionWireText(facts) {
  if (facts && typeof facts.verdicts === "number") {
    return facts.verdicts + (facts.verdicts === 1 ? " verdict" : " verdicts") +
      ", argued from both sides";
  }
  return "verdicts, argued from both sides";
}

function editionPaperText(facts) {
  var parts = [];
  if (facts && typeof facts.open === "number") parts.push(facts.open + " open");
  if (facts && typeof facts.equity === "number") {
    parts.push("equity " + fmtMoney(facts.equity));
  }
  parts.push("ledger public");
  return parts.join(" · ");
}

function editionMorgueText(facts) {
  if (!facts || typeof facts.deaths !== "number") {
    /* No autopsy payload: describe the desk, claim no count. */
    return "Filed with what the signals said at the time";
  }
  if (facts.deaths === 0) return "No deaths filed — yet";
  return facts.deaths + (facts.deaths === 1 ? " death filed" : " deaths filed");
}

/* ---------------- browser app ---------------- */

if (typeof document !== "undefined") {
  initApp();
}

function initApp() {
  var state = {
    index: null,        // parsed index.json payload
    agent: null,        // parsed agent.json payload (for the big tape)
    autopsy: null,      // parsed autopsy.json payload (for the big tape)
    cycle: null,        // derived cycle number (dateline + index box)
    loadError: null,    // Error if index fetch/parse failed
    label: "ALL",
    sort: "score-desc"
  };

  var els = {
    front: document.getElementById("view-front"),
    app: document.getElementById("view-app"),
    explore: document.getElementById("explore-btn"),
    datelineCycle: document.getElementById("dateline-cycle"),
    tapeLabel: document.getElementById("tape-label"),
    bigTapeTrack: document.getElementById("big-tape-track"),
    editionCycle: document.getElementById("edition-cycle"),
    editionWire: document.getElementById("edition-wire"),
    editionPaper: document.getElementById("edition-paper"),
    editionMorgue: document.getElementById("edition-morgue"),
    screener: document.getElementById("view-screener"),
    detail: document.getElementById("view-detail"),
    freshness: document.getElementById("freshness-line"),
    filters: document.getElementById("label-filters"),
    sort: document.getElementById("sort-select"),
    grid: document.getElementById("verdict-grid"),
    screenerStatus: document.getElementById("screener-status"),
    detailStatus: document.getElementById("detail-status"),
    detailBody: document.getElementById("detail-body"),
    trackStatus: document.getElementById("track-status"),
    trackBody: document.getElementById("track-body"),
    autopsyStatus: document.getElementById("autopsy-status"),
    autopsyBody: document.getElementById("autopsy-body")
  };

  function el(tag, className, text) {
    var node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined && text !== null) node.textContent = String(text);
    return node;
  }

  function showStatus(box, title, message, isError) {
    box.replaceChildren();
    box.className = "status-box" + (isError ? " error" : "");
    if (title) box.appendChild(el("h3", null, title));
    if (message) box.appendChild(el("p", null, message));
    box.hidden = false;
  }

  function hideStatus(box) {
    box.hidden = true;
    box.replaceChildren();
  }

  function pill(text, className) {
    return el("span", "pill " + className, text);
  }

  function labelPill(label) {
    var known = LABELS.indexOf(label) >= 0 ? label : "INSUFFICIENT_DATA";
    return pill(String(label).replace(/_/g, " "), "label-" + known);
  }

  function decayPill(verdict) {
    var status = decayStatus(verdict.verdict_at, Date.now());
    return pill("● " + status, "decay decay-" + status);
  }

  function scoreColor(score) {
    if (typeof score !== "number" || !isFinite(score)) return "var(--insufficient)";
    if (score >= 75) return "var(--strong)";
    if (score >= 55) return "var(--watch)";
    if (score >= 35) return "var(--weak)";
    return "var(--avoid)";
  }

  /* ---------- screener ---------- */

  function renderFreshness() {
    var p = state.index;
    if (!p || !p.snapshot_at) {
      els.freshness.textContent = "No snapshot has been published yet.";
      return;
    }
    var now = Date.now();
    var snapAge = now - (parseTime(p.snapshot_at) || now);
    els.freshness.textContent =
      "OFF THE WIRE · Data as of " + fmtUtc(p.snapshot_at) + " (" + fmtAge(p.snapshot_at, now) + ") · " +
      (p.count || 0) + " verdicts in this snapshot";
    if (snapAge > DECAY_STALE_MS) {
      els.freshness.classList.add("stale-data");
      els.freshness.textContent +=
        " · this snapshot is stale — its verdicts have decayed and must be re-earned from fresh data";
    } else {
      els.freshness.classList.remove("stale-data");
    }
  }

  function renderFilters() {
    els.filters.replaceChildren();
    var verdicts = state.index ? state.index.verdicts : [];
    var counts = { ALL: verdicts.length };
    verdicts.forEach(function (v) { counts[v.label] = (counts[v.label] || 0) + 1; });
    var options = ["ALL"].concat(LABELS.filter(function (l) { return counts[l]; }));
    options.forEach(function (label) {
      var btn = el("button", "chip" + (state.label === label ? " active" : ""));
      btn.type = "button";
      btn.appendChild(document.createTextNode(label === "ALL" ? "All" : label.replace(/_/g, " ")));
      btn.appendChild(el("span", "chip-count", counts[label] || 0));
      btn.addEventListener("click", function () {
        state.label = label;
        renderFilters();
        renderGrid();
      });
      els.filters.appendChild(btn);
    });
  }

  function renderGrid() {
    els.grid.replaceChildren();
    if (!state.index) return;
    var verdicts = sortVerdicts(filterVerdicts(state.index.verdicts, state.label), state.sort);
    if (verdicts.length === 0) {
      showStatus(els.screenerStatus, "No verdicts match this filter",
        "The snapshot has no pools with this label right now. Try another label.", false);
      return;
    }
    hideStatus(els.screenerStatus);
    verdicts.forEach(function (v) { els.grid.appendChild(verdictCard(v)); });
  }

  function verdictCard(v) {
    var card = el("a", "card");
    card.href = "#/pool/" + v.pool_address;

    var top = el("div", "card-top");
    top.appendChild(el("div", "pool-name", v.name || "Unnamed pool"));
    var scoreBlock = el("div", "score-block");
    var num = el("div", "score-num");
    num.appendChild(document.createTextNode(fmtScore(v.score)));
    var arrow = el("span", "score-arrow", scoreArrow(v));
    arrow.style.color = scoreColor(v.score);
    num.appendChild(arrow);
    num.style.color = scoreColor(v.score);
    scoreBlock.appendChild(num);
    scoreBlock.appendChild(el("div", "score-cap", "demand score"));
    top.appendChild(scoreBlock);
    card.appendChild(top);

    var bar = el("div", "score-bar");
    var fill = el("div", "score-fill");
    var pct = typeof v.score === "number" && isFinite(v.score) ? Math.max(0, Math.min(100, v.score)) : 0;
    fill.style.width = pct + "%";
    fill.style.background = scoreColor(v.score);
    bar.appendChild(fill);
    card.appendChild(bar);

    var meta = el("div", "card-meta");
    meta.appendChild(labelPill(v.label));
    meta.appendChild(decayPill(v));
    card.appendChild(meta);

    if (Array.isArray(v.red_flags) && v.red_flags.length > 0) {
      var flagLine = el("div", "card-flag", "⚑ " + flagText(v.red_flags[0]));
      card.appendChild(flagLine);
      if (v.red_flags.length > 1) {
        card.appendChild(el("div", "card-flag more", "+ " + (v.red_flags.length - 1) + " more red flag" + (v.red_flags.length > 2 ? "s" : "")));
      }
    }

    card.appendChild(el("div", "card-foot", v.pool_address));
    return card;
  }

  /* ---------- detail ---------- */

  function fetchJson(url) {
    return fetch(url).then(function (res) {
      if (!res.ok) {
        var err = new Error("HTTP " + res.status + " for " + url);
        err.status = res.status;
        throw err;
      }
      return res.json();
    });
  }

  /* F5: every renderDetail call takes a sequence token; async
   * resolutions check it before touching the DOM, so a slow chain
   * for pool A can never overwrite the detail of pool B the visitor
   * has already navigated to. */
  var detailSeq = 0;

  function renderDetail(address) {
    var seq = ++detailSeq;
    els.detailBody.replaceChildren();
    hideStatus(els.detailStatus);

    if (!isValidPoolAddress(address)) {
      showStatus(els.detailStatus, "Pool not found",
        "That address is not a valid Solana pool address, so no verdict can exist for it.", true);
      return;
    }
    showStatus(els.detailStatus, "Loading verdict…", "Fetching the two-sided verdict for this pool.", false);

    var verdictReq = fetchJson("api/verdicts/" + address + ".json").then(
      function (p) { return { payload: p }; },
      function (err) { return { error: err }; }
    );
    var historyReq = fetchJson("api/history/" + address + ".json").then(
      function (h) { return h; },
      function () { return null; } // history failure degrades, never blocks
    );
    var agentReq = fetchJson("api/agent.json").then(
      function (a) { return a; },
      function () { return null; } // stance degrades to "unknown"; verdict still renders
    );

    Promise.all([verdictReq, historyReq, agentReq]).then(function (res) {
      if (seq !== detailSeq) return; // a newer navigation owns the view
      var vRes = res[0], historyPayload = res[1], agentPayload = res[2];

      if (vRes.payload && vRes.payload.ok === true && vRes.payload.verdict) {
        hideStatus(els.detailStatus);
        buildDetail(vRes.payload.verdict, historyPayload, agentPayload, null);
        return;
      }

      /* F1: no current verdict file — the pool has rotated out of
       * the snapshot. If a history file exists, the detail renders
       * from its LATEST entry, labelled as the last verdict on
       * file, instead of dead-ending on "Pool not found": the
       * track record and the autopsy feed link here for exactly
       * these pools, and their history is real. Nothing is
       * fabricated — the archived entry is the pool's own last
       * filed verdict, decay and all. */
      var verdictMissing = !!vRes.payload ||
        (vRes.error && vRes.error.status === 404);
      var entries = historyPayload && historyPayload.ok === true &&
        Array.isArray(historyPayload.history) ? historyPayload.history : [];
      if (verdictMissing && entries.length > 0) {
        hideStatus(els.detailStatus);
        buildDetail(entries[entries.length - 1], historyPayload,
          agentPayload, { archived: true });
        return;
      }

      if (vRes.error && vRes.error.status !== 404) {
        showStatus(els.detailStatus, "Could not load this verdict",
          "The verdict file could not be fetched or parsed. Check your connection and reload.", true);
      } else if (vRes.payload) {
        showStatus(els.detailStatus, "Pool not found",
          "No verdict has been issued for this pool in the current snapshot.", true);
      } else {
        showStatus(els.detailStatus, "Pool not found",
          "No verdict file exists for this pool — it is not in the current snapshot.", true);
      }
    });
  }

  function buildDetail(v, historyPayload, agentPayload, opts) {
    var archived = !!(opts && opts.archived);
    var body = els.detailBody;
    body.replaceChildren();
    var now = Date.now();
    var status = decayStatus(v.verdict_at, now);

    var head = el("div", "detail-head");
    head.appendChild(el("h1", null, v.name || "Unnamed pool"));
    var sub = el("p", "detail-sub");
    sub.appendChild(document.createTextNode("Pool "));
    var addrSpan = el("span", "mono", v.pool_address);
    sub.appendChild(addrSpan);
    head.appendChild(sub);
    head.appendChild(el("p", "detail-sub",
      "Liquidity (reserve): " + fmtUsd(v.reserve_in_usd) +
      " · Pool created: " + (v.pool_created_at ? fmtUtc(v.pool_created_at) : "unknown") +
      " · Verdict issued: " + fmtUtc(v.verdict_at) + " (" + fmtAge(v.verdict_at, now) + ")"));

    if (archived) {
      /* F1: the rotated-out label — this page is the pool's last
       * filed verdict, not a current one, and it says so before
       * anything else on the page can be mistaken for live data. */
      var banner = el("div", "archived-banner");
      banner.appendChild(el("p", "archived-title",
        "OFF THE CURRENT WIRE — last verdict on file"));
      banner.appendChild(el("p", "detail-sub",
        "This pool rotated out of the current snapshot, so there is no " +
        "current verdict for it. What follows is the last verdict the " +
        "bureau filed for it — kept on the record with its full history " +
        "below, not a live call."));
      head.appendChild(banner);
    }

    var scoreRow = el("div", "detail-score-row");
    var big = el("span", "detail-score", fmtScore(v.score));
    big.style.color = scoreColor(v.score);
    scoreRow.appendChild(big);
    scoreRow.appendChild(labelPill(v.label));
    scoreRow.appendChild(decayPill(v));
    head.appendChild(scoreRow);
    head.appendChild(decayTrack(status));
    body.appendChild(head);

    /* WHO EXECUTES? — the visitor picks who acts on this verdict:
     * themselves (a Jupiter deep-link they sign in their own wallet)
     * or the paper agent (whose real stance is read from the public
     * track record — never fabricated). */
    body.appendChild(executorPanel(v, agentPayload, opts));

    /* two-sided panel — the signature view */
    var two = el("div", "two-sided");
    two.appendChild(sidePanel("bull", "Bull case — evidence for real demand", v.bull_reasons,
      "No supporting evidence recorded in this snapshot."));
    two.appendChild(sidePanel("bear", "Bear case — the strongest counter-arguments", v.bear_points,
      "No counter-arguments recorded in this snapshot."));
    body.appendChild(two);

    if (Array.isArray(v.red_flags) && v.red_flags.length > 0) {
      var flagsBox = el("div", "flags-box");
      flagsBox.appendChild(el("h2", null, "Red flags"));
      var ful = document.createElement("ul");
      v.red_flags.forEach(function (code) {
        var li = document.createElement("li");
        li.appendChild(document.createTextNode(flagText(code) + " "));
        li.appendChild(el("span", "flag-code", "(" + code + ")"));
        ful.appendChild(li);
      });
      flagsBox.appendChild(ful);
      body.appendChild(flagsBox);
    }

    body.appendChild(subScores(v.sub_scores));
    body.appendChild(timeline(historyPayload, v, archived));
  }

  /* ---------- executor panel ---------- */

  function executorPanel(v, agentPayload, opts) {
    var panel = el("div", "exec-panel");
    panel.appendChild(el("h2", null, "Who executes?"));
    panel.appendChild(el("p", "detail-sub",
      "Two ways to act on this verdict — pick one. Either way, TailScope " +
      "never holds your keys and signs nothing for you."));

    var choices = el("div", "exec-choices");
    var selfBtn = el("button", "exec-btn self", "I'll execute it myself");
    selfBtn.type = "button";
    var agentBtn = el("button", "exec-btn agent", "Let the agent execute");
    agentBtn.type = "button";
    choices.appendChild(selfBtn);
    choices.appendChild(agentBtn);
    panel.appendChild(choices);

    var reveal = el("div", "exec-reveal");
    panel.appendChild(reveal);

    selfBtn.addEventListener("click", function () {
      reveal.replaceChildren();
      reveal.appendChild(el("h3", null, "Your execution — you sign, you keep custody"));
      var jup = jupiterUrl(v.base_token_address, v.quote_token_address);
      if (jup) {
        var link = el("a", "jupiter-link", "Open this pool on Jupiter ↗");
        link.href = jup;
        link.target = "_blank";
        link.rel = "noopener noreferrer";
        reveal.appendChild(link);
        reveal.appendChild(el("p", "detail-sub",
          "The link pre-fills a " + quoteSymbol(v) + " → this token swap on Jupiter. Review the " +
          "route, the price impact and the amount yourself, then sign in your " +
          "own wallet — TailScope never touches your keys at any step."));
      } else {
        var gt = el("a", "jupiter-link", "Open this pool on GeckoTerminal ↗");
        gt.href = "https://www.geckoterminal.com/solana/pools/" + v.pool_address;
        gt.target = "_blank";
        gt.rel = "noopener noreferrer";
        reveal.appendChild(gt);
        reveal.appendChild(el("p", "detail-sub",
          "This verdict carries no verified token mint, so there is no safe " +
          "deep-link to pre-fill. GeckoTerminal is the trading venue for this " +
          "pool — open it, verify the pool address yourself, and sign any swap " +
          "in your own wallet. TailScope never touches your keys."));
      }
    });

    agentBtn.addEventListener("click", function () {
      reveal.replaceChildren();
      var stance = agentStance(v, agentPayload);
      if (stance.kind === "unknown") {
        /* No track record, no ticket: the desk's stance cannot be
         * shown honestly, so no slip is printed at all. */
        reveal.appendChild(el("h3", null, "Agent stance unknown right now"));
        reveal.appendChild(el("p", "detail-sub",
          "The agent's public track record (api/agent.json) could not be loaded, " +
          "so its stance on this pool cannot be shown honestly. The verdict above " +
          "is unaffected — reload to try again."));
        return;
      }
      reveal.appendChild(orderSlipView(v, agentPayload, stance, opts));
    });

    return panel;
  }

  /* ---------- agent order slip ---------- */

  /* The agent side of the executor panel (fix round 9): the order
   * the paper desk works from, printed as a two-layer slip — a
   * natural-language INSTRUCTION and the same order as a structured
   * JSON ticket — with the entry checklist evaluated against the
   * current verdict and the desk's real stance stamped on it.
   * Everything is built by orderSlip() from the real verdict + the
   * public track record; the JSON block is a <pre> whose textContent
   * is the stringified ticket — text, never markup — and every other
   * string goes through createElement + textContent as everywhere. */
  function orderSlipView(v, agentPayload, stance, opts) {
    var archived = !!(opts && opts.archived);
    var data = orderSlip(v, agentPayload, opts);
    var slip = el("div", "order-slip");

    var stampText = stance.kind === "open" ? "POSITION OPEN"
      : stance.kind === "qualifies" && archived ? "OFF THE WIRE"
      : stance.kind === "qualifies" ? "QUEUED" : "ORDER REFUSED";
    slip.appendChild(el("div", "slip-stamp stamp-" + stance.kind, stampText));
    slip.appendChild(el("div", "slip-kicker",
      "Order to the Paper Desk — the instruction the agent reads"));
    if (archived) {
      /* F1: on a rotated-out pool the slip is printed from the last
       * filed verdict — the ticket carries basis=last_filed_verdict
       * and the slip says so in words, too. */
      slip.appendChild(el("p", "detail-sub",
        "Printed from this pool's last filed verdict — the pool is off " +
        "the current wire (see the banner above)."));
    }

    var instr = el("div", "slip-instruction");
    instr.appendChild(el("span", "slip-instr-label", "INSTRUCTION:"));
    instr.appendChild(document.createTextNode(" " + data.instruction));
    slip.appendChild(instr);

    slip.appendChild(el("pre", "slip-json",
      JSON.stringify(data.ticket, null, 2)));

    var checks = el("div", "slip-checks");
    data.checks.forEach(function (check) {
      var row = el("div", "slip-check");
      row.appendChild(el("span", "slip-check-text", check.text));
      row.appendChild(el("span", "slip-check-status " + check.status,
        check.status === "pass" ? "PASS ✓"
          : check.status === "fail" ? "FAIL ✗" : "CYCLE TIME"));
      checks.appendChild(row);
    });
    slip.appendChild(checks);

    if (stance.kind === "open") {
      var pos = stance.position;
      var held = el("div", "slip-held");
      held.appendChild(el("div", null,
        "HELD BY THE DESK — notional " + fmtMoney(pos.stake_usd) + " paper" +
        " · entry " + fmtPrice(pos.entry_price) +
        " · opened " + fmtUtc(pos.entry_at) +
        " on a " + fmtScore(pos.entry_score) + " " +
        String(pos.entry_label || "") + " verdict"));
      held.appendChild(el("div", null,
        "Unrealised P&L: " + fmtSignedMoney(pos.unrealised_pnl_usd) +
        " at last price " + fmtPrice(pos.last_price) +
        (pos.price_stale ? " (stale — pool not in the latest snapshot)" : "")));
      slip.appendChild(held);
      slip.appendChild(el("p", "detail-sub",
        "Read from the agent's public track record (api/agent.json) — the full " +
        "ledger is in the Track record section below. Paper only: no real funds move."));
    } else if (stance.kind === "qualifies" && archived) {
      /* F1: a rotated-out pool cannot be queued — the desk only
       * acts on verdicts in the current snapshot. The gates passed
       * on the last filed verdict; the queue claim must not. */
      slip.appendChild(el("p", "slip-status-line",
        "NOT QUEUED — the last filed verdict passes the desk's entry " +
        "rules, but this pool is off the current wire and the desk acts " +
        "only on verdicts in the current snapshot. If the pool returns " +
        "to the wire and re-earns a qualifying verdict, the desk " +
        "reconsiders it then."));
    } else if (stance.kind === "qualifies") {
      slip.appendChild(el("p", "slip-status-line",
        "QUEUED — the desk opens this at the next cycle (~2h) if the verdict " +
        "still qualifies. Nothing was ordered by this tap: the desk acts on " +
        "its locked rules when a scoring cycle runs, and only with a valid " +
        "live price at that moment. When it acts, the position appears in " +
        "the public track record below, on the record."));
    } else {
      slip.appendChild(el("p", "slip-status-line",
        "The desk refuses this order — it fails the locked entry rules:"));
      var rul = document.createElement("ul");
      stance.reasons.forEach(function (reason) {
        var li = document.createElement("li");
        li.textContent = reason;
        rul.appendChild(li);
      });
      slip.appendChild(rul);
      slip.appendChild(el("p", "detail-sub",
        "The rules do not bend per-pool — that refusal is the product. If fresh " +
        "data re-earns a qualifying verdict, the desk reconsiders it next cycle."));
    }
    return slip;
  }

  function decayTrack(current) {
    var wrap = el("div", "card-meta");
    wrap.appendChild(el("span", "detail-sub", "Verdict decay: "));
    DECAY_STAGES.forEach(function (stage, i) {
      var p = pill(stage, "decay decay-" + stage);
      if (stage !== current) p.style.opacity = "0.38";
      wrap.appendChild(p);
      if (i < DECAY_STAGES.length - 1) wrap.appendChild(el("span", "detail-sub", " → "));
    });
    return wrap;
  }

  function sidePanel(kind, title, items, emptyNote) {
    var panel = el("div", "side " + kind);
    panel.appendChild(el("h2", null, title));
    if (!Array.isArray(items) || items.length === 0) {
      panel.appendChild(el("p", "empty-note", emptyNote));
      return panel;
    }
    var ul = document.createElement("ul");
    items.forEach(function (item) {
      var li = document.createElement("li");
      li.textContent = String(item);
      ul.appendChild(li);
    });
    panel.appendChild(ul);
    return panel;
  }

  function subScores(sub) {
    var wrap = el("div", "subscores");
    wrap.appendChild(el("h2", null, "Sub-scores"));
    var names = [
      ["demand_proof", "Demand proof"],
      ["liquidity", "Liquidity"],
      ["momentum_sanity", "Momentum sanity"]
    ];
    names.forEach(function (pair) {
      var value = sub && typeof sub[pair[0]] === "number" ? sub[pair[0]] : null;
      var row = el("div", "subscore-row");
      row.appendChild(el("div", "subscore-name", pair[1]));
      var bar = el("div", "bar");
      var fill = el("div", "bar-fill");
      fill.style.width = (value === null ? 0 : Math.max(0, Math.min(100, value))) + "%";
      bar.appendChild(fill);
      row.appendChild(bar);
      row.appendChild(el("div", "subscore-val", value === null ? "—" : fmtScore(value)));
      wrap.appendChild(row);
    });
    return wrap;
  }

  function timeline(historyPayload, currentVerdict, archived) {
    var wrap = el("div", "timeline");
    wrap.appendChild(el("h2", null, "Verdict history — the living timeline"));
    var entries = historyPayload && Array.isArray(historyPayload.history)
      ? historyPayload.history.slice() : [];
    if (entries.length === 0) {
      wrap.appendChild(el("p", "detail-sub",
        "No history file could be loaded for this pool yet — the timeline grows with each new snapshot."));
      return wrap;
    }
    var list = el("ul", "timeline-list");
    var newestFirst = entries.slice().reverse();
    newestFirst.forEach(function (entry, idx) {
      var li = el("li", "timeline-item" + (idx === 0 ? " latest" : ""));
      li.appendChild(el("div", "timeline-when",
        fmtUtc(entry.verdict_at) + " (" + fmtAge(entry.verdict_at, Date.now()) + ")"));
      var main = el("div", "timeline-main");
      main.appendChild(el("span", "timeline-score", fmtScore(entry.score)));
      main.appendChild(labelPill(entry.label));
      var older = newestFirst[idx + 1];
      if (older && typeof entry.score === "number" && typeof older.score === "number") {
        var delta = Math.round((entry.score - older.score) * 100) / 100;
        main.appendChild(el("span", "timeline-delta",
          (delta > 0 ? "+" : "") + delta + " vs previous verdict"));
      }
      if (Array.isArray(entry.red_flags) && entry.red_flags.length > 0) {
        main.appendChild(el("span", "timeline-delta",
          "⚑ " + entry.red_flags.length + " red flag" + (entry.red_flags.length > 1 ? "s" : "")));
      }
      li.appendChild(main);
      list.appendChild(li);
    });
    wrap.appendChild(list);
    wrap.appendChild(el("p", "detail-sub",
      entries.length + " verdict" + (entries.length > 1 ? "s" : "") +
      " issued for this pool so far. The " +
      (archived ? "last filed verdict" : "current verdict") + " is " +
      decayStatus(currentVerdict.verdict_at, Date.now()) +
      " — verdicts decay and must be re-earned from fresh data."));
    return wrap;
  }

  /* ---------- track record ---------- */

  var EXIT_REASON_TEXT = {
    verdict_decay: "verdict decayed",
    red_flags: "red flag appeared",
    take_profit: "take-profit (+50%)",
    stop_loss: "stop-loss (−30%)"
  };

  function pnlSpan(value) {
    var cls = value > 0 ? "pnl-pos" : value < 0 ? "pnl-neg" : "";
    return el("span", cls, fmtSignedMoney(value));
  }

  function statCard(label, valueText, subText) {
    var card = el("div", "stat-card");
    card.appendChild(el("div", "stat-value", valueText));
    card.appendChild(el("div", "stat-label", label));
    if (subText) card.appendChild(el("div", "stat-sub", subText));
    return card;
  }

  function poolLink(pos) {
    var link = el("a", null, pos.name || "Unnamed pool");
    link.href = "#/pool/" + pos.pool_address;
    return link;
  }

  function renderTrackRecord(payload) {
    var body = els.trackBody;
    body.replaceChildren();
    hideStatus(els.trackStatus);
    if (!payload || payload.ok !== true || !payload.summary) {
      showStatus(els.trackStatus, "Track record unavailable",
        "The agent's track record file could not be loaded. The verdicts above are unaffected.", true);
      return;
    }
    var s = payload.summary;
    if (!Array.isArray(payload.entries) || payload.entries.length === 0) {
      showStatus(els.trackStatus, "No paper trades yet",
        "The agent opens its first position when a STRONG verdict with zero red flags appears in a snapshot. Nothing has qualified yet.", false);
      return;
    }

    var grid = el("div", "stat-grid");
    grid.appendChild(statCard("Paper equity", fmtMoney(s.equity_usd),
      "started at " + fmtMoney(s.starting_balance_usd)));
    grid.appendChild(statCard("Realised P&L", fmtSignedMoney(s.realised_pnl_usd),
      s.trades + " closed trade" + (s.trades === 1 ? "" : "s")));
    grid.appendChild(statCard("Unrealised P&L", fmtSignedMoney(s.unrealised_pnl_usd),
      (s.open_positions || 0) + " open position" + (s.open_positions === 1 ? "" : "s")));
    grid.appendChild(statCard("Win rate",
      s.win_rate_pct === null || s.win_rate_pct === undefined ? "—" : fmtPct(s.win_rate_pct).replace("+", ""),
      (s.wins || 0) + "W / " + (s.losses || 0) + "L"));
    grid.appendChild(statCard("Cash", fmtMoney(s.cash_usd), "uninvested paper balance"));
    body.appendChild(grid);

    var open = Array.isArray(payload.open_positions) ? payload.open_positions : [];
    body.appendChild(el("h3", "track-h", "Open positions (" + open.length + ")"));
    if (open.length === 0) {
      body.appendChild(el("p", "detail-sub", "No open positions right now."));
    } else {
      var openList = el("ul", "track-list");
      open.forEach(function (pos) {
        var li = el("li", "track-item");
        var main = el("div", "track-main");
        main.appendChild(poolLink(pos));
        main.appendChild(pnlSpan(pos.unrealised_pnl_usd));
        li.appendChild(main);
        li.appendChild(el("div", "detail-sub",
          "Opened " + fmtUtc(pos.entry_at) + " at " + fmtPrice(pos.entry_price) +
          " · verdict " + fmtScore(pos.entry_score) + " " + String(pos.entry_label || "") +
          " · last price " + fmtPrice(pos.last_price) +
          (pos.price_stale ? " (stale — pool not in the latest snapshot)" : "")));
        openList.appendChild(li);
      });
      body.appendChild(openList);
    }

    var closed = Array.isArray(payload.closed_positions) ? payload.closed_positions : [];
    body.appendChild(el("h3", "track-h", "Closed positions (" + closed.length + ")"));
    if (closed.length === 0) {
      body.appendChild(el("p", "detail-sub", "No closed trades yet — the record fills as positions exit."));
    } else {
      var closedList = el("ul", "track-list");
      closed.slice().reverse().forEach(function (pos) {
        var li = el("li", "track-item");
        var main = el("div", "track-main");
        main.appendChild(poolLink(pos));
        main.appendChild(pnlSpan(pos.pnl_usd));
        li.appendChild(main);
        li.appendChild(el("div", "detail-sub",
          fmtPrice(pos.entry_price) + " → " + fmtPrice(pos.exit_price) +
          " (" + fmtPct(pos.return_pct) + ") · " +
          "in " + fmtUtc(pos.entry_at) + ", out " + fmtUtc(pos.exit_at) +
          " · exit: " + (EXIT_REASON_TEXT[pos.exit_reason] || String(pos.exit_reason || "unknown")) +
          " · verdict at exit " + fmtScore(pos.exit_score) + " " + String(pos.exit_label || "")));
        closedList.appendChild(li);
      });
      body.appendChild(closedList);
    }

    body.appendChild(el("p", "band-note",
      "Every number above is derived from the agent's append-only ledger — " +
      "the full record, including every action and its reason, is published " +
      "as api/agent.json so anyone can re-derive the totals by hand."));
  }

  function loadTrackRecord() {
    fetchJson("api/agent.json").then(function (payload) {
      state.agent = payload;
      renderTrackRecord(payload);
      renderTape();
      renderEdition();
    }).catch(function () {
      renderTrackRecord(null);
      renderTape();
      renderEdition();
    });
  }

  /* ---------- autopsy feed ---------- */

  var TRIGGER_TEXT = {
    agent_loss: "the agent exited at a loss",
    liquidity_drained: "liquidity drained to zero",
    label_collapse: "verdict collapsed to AVOID",
    score_collapse: "score collapsed from its peak",
    reserve_collapse: "liquidity drained away",
    sell_pressure_collapse: "sellers took over"
  };

  function triggerText(code) {
    if (Object.prototype.hasOwnProperty.call(TRIGGER_TEXT, code)) return TRIGGER_TEXT[code];
    return String(code || "unknown").toLowerCase().replace(/_/g, " ");
  }

  function autopsyAgentLine(agent) {
    if (!agent || agent.status === "unknown") {
      return "Agent outcome unknown — the ledger was unavailable when this feed was derived.";
    }
    if (agent.status === "closed") {
      var parts = (agent.trades || []).map(function (t) {
        return fmtPrice(t.entry_price) + " → " + fmtPrice(t.exit_price) +
          " (" + fmtPct(t.return_pct) + ", " + fmtSignedMoney(t.pnl_usd) +
          ", exit: " + (EXIT_REASON_TEXT[t.exit_reason] || String(t.exit_reason || "unknown")) + ")";
      });
      return "Agent traded it: " + parts.join("; ") +
        " · total P&L " + fmtSignedMoney(agent.total_pnl_usd);
    }
    if (agent.status === "open") {
      return "Agent still holds a paper position: opened " + fmtUtc(agent.entry_at) +
        " at " + fmtPrice(agent.entry_price) + " · unrealised " +
        fmtSignedMoney(agent.unrealised_pnl_usd) +
        (agent.price_stale ? " (last price stale)" : "");
    }
    if (agent.save) {
      return "Agent never traded it — the score said STRONG, but red flags vetoed " +
        "the open every time. The flags were right: a save.";
    }
    return "Agent never traded it — " + String(agent.note || "it never qualified for an open.");
  }

  function renderAutopsy(payload) {
    var body = els.autopsyBody;
    body.replaceChildren();
    hideStatus(els.autopsyStatus);
    if (!payload || payload.ok !== true || !Array.isArray(payload.autopsies)) {
      els.autopsyStatus.classList.remove("clipping-empty");
      showStatus(els.autopsyStatus, "Autopsy feed unavailable",
        "The autopsy file could not be loaded. The verdicts and track record above are unaffected.", true);
      return;
    }
    if (payload.autopsies.length === 0) {
      showStatus(els.autopsyStatus, "No autopsies yet",
        payload.note || "No verdict in the stored history has collapsed on evidence yet. " +
        "Pools that merely rotated out of the feeds are unknown, not dead, and are never listed here.", false);
      /* The empty morgue is still a filed clipping: dashed cut-line
       * card + FILED stamp (CSS), copy unchanged and truthful. */
      els.autopsyStatus.classList.add("clipping-empty");
      return;
    }
    body.appendChild(el("p", "detail-sub",
      payload.count + " dead verdict" + (payload.count === 1 ? "" : "s") +
      " out of " + (payload.pools_tracked || 0) + " pools tracked — most recent death first."));
    var list = el("ul", "track-list");
    payload.autopsies.forEach(function (rec) {
      var li = el("li", "track-item autopsy-item");
      var main = el("div", "track-main");
      main.appendChild(poolLink(rec));
      var drop = el("span", null,
        "peak " + fmtScore(rec.peak_score) + " → final " + fmtScore(rec.final_score));
      main.appendChild(drop);
      li.appendChild(main);
      li.appendChild(el("div", "detail-sub",
        "Born " + fmtUtc(rec.born && rec.born.verdict_at) +
        " at " + fmtScore(rec.born && rec.born.score) + " " + String((rec.born && rec.born.label) || "") +
        " · died " + fmtUtc(rec.died && rec.died.at) + " — " + triggerText(rec.died && rec.died.trigger)));
      if (rec.died && rec.died.detail) {
        li.appendChild(el("div", "detail-sub", String(rec.died.detail)));
      }
      if (rec.died && Array.isArray(rec.died.also_triggered) && rec.died.also_triggered.length > 0) {
        li.appendChild(el("div", "detail-sub",
          "Also fired: " + rec.died.also_triggered.map(triggerText).join(", ") + "."));
      }
      var two = el("div", "two-sided");
      two.appendChild(sidePanel("bull", "What we saw at its peak", rec.peak && rec.peak.bull_reasons,
        "No bull evidence was recorded at the peak verdict."));
      two.appendChild(sidePanel("bear", "What the bear case warned", rec.peak && rec.peak.bear_points,
        "No bear points were recorded at the peak verdict."));
      li.appendChild(two);
      li.appendChild(el("div", "detail-sub", autopsyAgentLine(rec.agent)));
      list.appendChild(li);
    });
    body.appendChild(list);
    body.appendChild(el("p", "band-note",
      "Every autopsy is derived only from stored verdict history and the agent ledger — " +
      "the full record, including the death rules and thresholds, is published as api/autopsy.json."));
  }

  function loadAutopsy() {
    fetchJson("api/autopsy.json").then(function (payload) {
      state.autopsy = payload;
      renderAutopsy(payload);
      renderTape();
      renderEdition();
    }).catch(function () {
      renderAutopsy(null);
      renderTape();
      renderEdition();
    });
  }

  /* ---------- front page: big tape + index box + dateline cycle ---------- */

  /* The big physical tape band is the front's centrepiece: it prints
   * the current cycle from the payloads already fetched (see
   * tapeLine) — top verdict + edition numbers, duplicated into two
   * identical chunks so the slow CSS feed loops seamlessly. All
   * content is built with createElement + textContent. Called after
   * every payload arrival (index / agent / autopsy), so the print
   * completes as the data lands; with no data it prints the
   * brand-only line — never an invented number. */
  function renderTape() {
    if (!els.bigTapeTrack) return;
    var line = tapeLine(state.index, state.agent, state.autopsy);
    els.bigTapeTrack.replaceChildren(
      el("span", "big-tape-chunk", line),
      el("span", "big-tape-chunk", line)
    );
  }

  /* "Inside this edition" — the front's index box (lower fold). Its
   * numbers come from editionFacts over the same already-fetched
   * payloads as the tape; its header carries the SAME derived cycle
   * number as the dateline (state.cycle, set by deriveDateline).
   * Called after every payload arrival, like renderTape, so the box
   * completes as the data lands; with no data it prints the
   * numberless fallback texts — never an invented figure. Rows are
   * plain text: nothing here is a link or a button. */
  function renderEdition() {
    var facts = editionFacts(state.index, state.agent, state.autopsy);
    if (els.editionWire) els.editionWire.textContent = editionWireText(facts);
    if (els.editionPaper) els.editionPaper.textContent = editionPaperText(facts);
    if (els.editionMorgue) els.editionMorgue.textContent = editionMorgueText(facts);
    if (els.editionCycle) {
      els.editionCycle.textContent = state.cycle ? cycleLabel(state.cycle) : "";
    }
  }

  /* F4: the front's dateline + tape label carry the snapshot's age
   * honestly. The dateline always prints "LAST PRINTED <age>" once
   * the index is in; past the screener's own 12h stale threshold
   * the wire status switches from WIRE OPEN to WIRE QUIET and the
   * tape label stops claiming "this cycle". The cycle number (when
   * derived) stays. With no snapshot timestamp, no age is printed —
   * omission over invention, as everywhere on the front. */
  function renderDateline() {
    if (!els.datelineCycle) return;
    var now = Date.now();
    var stale = snapshotStale(state.index, now);
    var parts = [stale ? "WIRE QUIET" : "WIRE OPEN"];
    if (state.cycle) parts.push(cycleLabel(state.cycle));
    var snapAt = state.index && state.index.snapshot_at;
    if (snapAt && parseTime(snapAt) !== null) {
      parts.push("LAST PRINTED " + fmtAge(snapAt, now).toUpperCase());
    }
    els.datelineCycle.textContent = parts.join(" · ");
    els.datelineCycle.classList.toggle("wire-quiet", stale);
    if (els.tapeLabel) {
      els.tapeLabel.textContent = stale
        ? "THE TAPE — LAST PRINTED " + fmtAge(snapAt, now).toUpperCase() +
          " · THE WIRE HAS BEEN QUIET"
        : "THE TAPE — AS PRINTED THIS CYCLE";
    }
  }

  /* The dateline cycle number is derived from the top pool's stored
   * history (see cycleCount); if there is no top verdict or the
   * history fetch fails, the dateline keeps its static "WIRE OPEN"
   * with no number — omission over invention. The same number is
   * shared with the index box header via state.cycle. */
  function deriveDateline() {
    if (!state.index || !els.datelineCycle) return;
    renderDateline();
    var top = topVerdict(state.index.verdicts);
    if (!top) return;
    fetchJson("api/history/" + top.pool_address + ".json").then(function (h) {
      var n = cycleCount(h);
      if (n > 0) {
        state.cycle = n;
        renderDateline();
        renderEdition();
      }
    }).catch(function () {
      /* No history, no number — the dateline never invents one. */
    });
  }

  /* ---------- routing / boot ---------- */

  function route() {
    var hash = window.location.hash || "#/";
    var m = hash.match(/^#\/pool\/(.+)$/);
    var poolAddr = null;
    if (m) {
      /* F2: a malformed percent-encoding makes decodeURIComponent
       * throw URIError. route() runs at boot BEFORE the data
       * fetches start, so an unguarded throw here bricks the whole
       * app for that visitor (one mangled shared link = a site that
       * never loads). Guard it: an undecodable address is treated
       * as an unknown route and lands on the front, like any other
       * unrecognised hash. */
      try {
        poolAddr = decodeURIComponent(m[1]);
      } catch (err) {
        m = null;
      }
    }
    var isBand = hash === "#how" || hash === "#api" || hash === "#track" || hash === "#autopsy";
    var isApp = !!m || hash === "#/verdicts" || isBand;

    if (!isApp) {
      /* Front view (#/ and anything unknown): brand + story + the one
       * Explore button. No feature content lives here. */
      els.app.hidden = true;
      els.front.hidden = false;
      window.scrollTo(0, 0);
      return;
    }
    els.front.hidden = true;
    els.app.hidden = false;

    if (m) {
      els.screener.hidden = true;
      els.detail.hidden = false;
      renderDetail(poolAddr);
      window.scrollTo(0, 0);
      return;
    }
    els.detail.hidden = true;
    els.screener.hidden = false;
    if (isBand) {
      var target = document.getElementById(hash.slice(1));
      if (target) target.scrollIntoView();
    }
  }

  /* Routing is registered FIRST — before the sort listener and before
   * any fetch — and every non-routing init step runs inside safeInit.
   * A failure in any of them must never be able to kill navigation or
   * the initial route() call (the dead Explore-button bug: on the
   * owner's phone the tap appeared to do nothing — see
   * AUDIT-design2.md, "Fix round 3"). */
  window.addEventListener("hashchange", route);
  route();

  /* The Explore button does not rely on default anchor behaviour
   * alone: the click sets the hash AND routes directly, so the tap
   * works even where a stuck :hover state eats the first click. */
  if (els.explore) {
    els.explore.addEventListener("click", function (ev) {
      if (ev && ev.preventDefault) ev.preventDefault();
      if (window.location.hash !== "#/verdicts") {
        window.location.hash = "#/verdicts";
      }
      route();
    });
  }

  function safeInit(fn) {
    try { fn(); } catch (err) { /* non-routing init must never kill routing */ }
  }

  safeInit(function () {
    els.sort.addEventListener("change", function () {
      state.sort = els.sort.value;
      renderGrid();
    });
  });

  safeInit(loadTrackRecord);
  safeInit(loadAutopsy);

  safeInit(function () {
    fetchJson("api/index.json").then(function (payload) {
      if (!payload || !Array.isArray(payload.verdicts)) {
        throw new Error("index payload malformed");
      }
      state.index = payload;
      renderFreshness();
      renderFilters();
      renderTape();
      renderEdition();
      deriveDateline();
      if (payload.empty || payload.verdicts.length === 0) {
        showStatus(els.screenerStatus, "No verdicts published yet",
          "The verdict store is empty right now. When the next snapshot is scored, verdicts will appear here.", false);
      } else {
        renderGrid();
      }
      route();
    }).catch(function () {
      state.loadError = true;
      els.freshness.textContent = "The verdict snapshot could not be loaded.";
      showStatus(els.screenerStatus, "Could not load verdicts",
        "The snapshot file (api/index.json) could not be fetched or parsed. If you opened this page from a local file, serve the site/ folder over HTTP instead — see the preview instructions in AUDIT-unit3.md.", true);
      route();
    });
  });
}

/* ---------------- exports for tests ---------------- */
if (typeof module !== "undefined" && module.exports) {
  module.exports = {
    escapeHtml: escapeHtml,
    decayStatus: decayStatus,
    flagText: flagText,
    fmtScore: fmtScore,
    fmtUsd: fmtUsd,
    fmtMoney: fmtMoney,
    fmtSignedMoney: fmtSignedMoney,
    fmtPrice: fmtPrice,
    fmtPct: fmtPct,
    jupiterUrl: jupiterUrl,
    quoteSymbol: quoteSymbol,
    scoreArrow: scoreArrow,
    agentStance: agentStance,
    AGENT_OPEN_MIN_SCORE: AGENT_OPEN_MIN_SCORE,
    agentRules: agentRules,
    orderChecks: orderChecks,
    orderInstruction: orderInstruction,
    orderTicket: orderTicket,
    orderSlip: orderSlip,
    snapshotStale: snapshotStale,
    isValidPoolAddress: isValidPoolAddress,
    filterVerdicts: filterVerdicts,
    sortVerdicts: sortVerdicts,
    topVerdict: topVerdict,
    cycleCount: cycleCount,
    cycleLabel: cycleLabel,
    tapeLine: tapeLine,
    TAPE_BRAND: TAPE_BRAND,
    editionFacts: editionFacts,
    editionWireText: editionWireText,
    editionPaperText: editionPaperText,
    editionMorgueText: editionMorgueText,
    DECAY_STAGES: DECAY_STAGES,
    LABELS: LABELS
  };
}
