"""TailScope autopsy feed — unit 5, the third moment of the living verdict.

A verdict is born two-sided, decays as reality changes — and when the
token behind it rugs, drains or collapses, the verdict does not quietly
disappear.  It moves here: an autopsy record built from what the signals
said *at the time* (the bull evidence and the bear case of its peak
verdict), how it died, and what the paper-trading agent did with it.

Derivation rules (locked here; exported in the payload + API README):

- PURE DERIVATION.  An autopsy is computed only from stored history —
  the append-only verdict snapshots (``data/verdicts/``) and the agent
  ledger (``data/agent/ledger.json``).  No external calls, no re-scoring:
  the stored verdicts are the evidence, quoted verbatim.
- DEATH NEEDS A BEFORE.  A verdict-based death rule can only fire on a
  pool with at least two verdicts: collapse is a change of state, and a
  single snapshot is a photograph, not a collapse.  A pool seen once —
  however bad that one verdict looks — is never pronounced dead here.
- ROTATION IS NOT DEATH.  A pool that simply stops appearing in the
  new/trending feeds is *unknown*, not dead, and is never listed.  Only
  evidence inside the pool's own latest verdicts (or its agent outcome)
  counts.
- DEATH RULES (first firing wins the timestamp; all rules that ever
  fire are recorded):
    agent_loss            the agent closed a paper position in this
                          pool at a loss (hardest evidence: money).
    liquidity_drained     the NO_LIQUIDITY red flag *appeared* (reserve
                          reported $0) after verdicts without it.
    label_collapse        the label fell to AVOID / INSUFFICIENT_DATA
                          after the pool had been alive (an earlier
                          verdict scored >= 30 or was STRONG/WATCH/WEAK).
    score_collapse        the score fell >= 40 points from its peak and
                          ended below 30 (out of WEAK territory).
    reserve_collapse      liquidity fell from a peak >= $1,000 to
                          <= $100 and <= 5% of that peak.
    sell_pressure_collapse the SELL_PRESSURE red flag *appeared* as the
                          verdict fell to WEAK / AVOID.
  A flag present from the pool's first verdict never "appears" — the
  drain predates our records, so it is not claimed as a death we saw.
- NUMBERS ARE GUARDED.  Stored verdicts are data, not gospel: scores,
  reserves and timestamps are parsed defensively (the unit-1/2 store
  discipline).  A non-numeric score can never be a peak, a missing
  reserve can never prove a drain, and the collapse math contains no
  division at all (the reserve ratio is a multiplication).

Usage:
    python3 -m tailscope.autopsy [--data-dir data]
"""

from __future__ import annotations

import argparse
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from .agent import LedgerError, derive_portfolio, load_ledger
from .api import API_VERSION, VerdictStore
from .models import parse_iso8601

# ---------------------------------------------------------------------------
# Locked thresholds
# ---------------------------------------------------------------------------
SCORE_COLLAPSE_DELTA = 40.0     # peak -> final drop that counts as collapse
DEAD_SCORE_CEILING = 30.0       # score_collapse must end below WEAK's floor
ALIVE_SCORE = 30.0              # an earlier verdict >= this = pool was alive
ALIVE_LABELS = ("STRONG", "WATCH", "WEAK")
DEAD_LABELS = ("AVOID", "INSUFFICIENT_DATA")
RESERVE_PEAK_MIN_USD = 1_000.0  # the peak must have been real liquidity
RESERVE_FLOOR_USD = 100.0       # ...and the end must be at/below this
RESERVE_COLLAPSE_MULT = 20.0    # final * 20 <= peak  <=>  final <= 5% of peak
OPEN_MIN_SCORE = 70.0           # mirrors agent.OPEN_MIN_SCORE (for "save")

RULE_PRIORITY = (
    "agent_loss",
    "liquidity_drained",
    "label_collapse",
    "score_collapse",
    "reserve_collapse",
    "sell_pressure_collapse",
)

DEATH_RULES = [
    {"rule": "agent_loss",
     "description": "The paper-trading agent closed a position in this "
                    "pool at a loss."},
    {"rule": "liquidity_drained",
     "description": "The NO_LIQUIDITY red flag appeared (reserve "
                    "reported as $0) after earlier verdicts without it."},
    {"rule": "label_collapse",
     "description": "The verdict label fell to AVOID or "
                    "INSUFFICIENT_DATA after the pool had been alive "
                    "(earlier score >= 30 or label STRONG/WATCH/WEAK)."},
    {"rule": "score_collapse",
     "description": "The Demand Score fell at least 40 points from its "
                    "peak and ended below 30."},
    {"rule": "reserve_collapse",
     "description": "Liquidity fell from a peak of at least $1,000 to "
                    "$100 or less, and to at most 5% of the peak."},
    {"rule": "sell_pressure_collapse",
     "description": "The SELL_PRESSURE red flag appeared while the "
                    "verdict was WEAK or AVOID — sellers took over."},
]

EMPTY_NOTE = (
    "No verdict in the stored history has collapsed on evidence yet. "
    "Pools that merely rotated out of the new/trending feeds are "
    "unknown, not dead, and are never listed here."
)


# ---------------------------------------------------------------------------
# Defensive readers — stored verdicts are data, not gospel
# ---------------------------------------------------------------------------

def _num(value) -> Optional[float]:
    """Finite float or None; garbage scores/reserves prove nothing."""
    if isinstance(value, bool) or value is None:
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if number != number or number in (float("inf"), float("-inf")):
        return None
    return number


def _flags(verdict: dict) -> list:
    flags = verdict.get("red_flags")
    if not isinstance(flags, list):
        return []
    return [f for f in flags if isinstance(f, str)]


def _score(verdict: dict) -> Optional[float]:
    return _num(verdict.get("score"))


def _reserve(verdict: dict) -> Optional[float]:
    return _num(verdict.get("reserve_in_usd"))


def _verdict_time(verdict: dict) -> Optional[datetime]:
    """When this verdict was issued (fall back to its snapshot/fetch)."""
    for key in ("verdict_at", "snapshot_at", "data_timestamp"):
        parsed = parse_iso8601(verdict.get(key))
        if parsed is not None:
            return parsed
    return None


def _pool_history(store: VerdictStore, address: str) -> list:
    """One pool's verdicts, oldest first, one per snapshot.

    ``VerdictStore.history`` returns every stored verdict; a snapshot
    should hold at most one verdict per pool, but if a hand-edited
    snapshot ever held two, the first (stored best-first) wins — the
    same convention as the store's own latest-verdict dedup.
    """
    entries = store.history(address)
    seen_snapshots = set()
    history = []
    for entry in entries:
        snap = entry.get("snapshot_at")
        if snap is not None:
            if snap in seen_snapshots:
                continue
            seen_snapshots.add(snap)
        history.append(entry)
    return history


# ---------------------------------------------------------------------------
# Death rules — each returns (fire_time, firing_verdict, detail) or None
# ---------------------------------------------------------------------------

def _rule_liquidity_drained(history: list):
    for i in range(1, len(history)):
        if "NO_LIQUIDITY" not in _flags(history[i]):
            continue
        if any("NO_LIQUIDITY" in _flags(v) for v in history[:i]):
            continue  # flagged from the start: the drain predates us
        when = _verdict_time(history[i])
        if when is None:
            continue
        return when, history[i], (
            "Reserve hit $0 — the NO_LIQUIDITY red flag appeared after "
            f"{i} earlier verdict(s) without it; the exit liquidity is gone")
    return None


def _rule_label_collapse(history: list):
    for i in range(1, len(history)):
        label = history[i].get("label")
        if label not in DEAD_LABELS:
            continue
        alive_before = any(
            (_score(v) is not None and _score(v) >= ALIVE_SCORE)
            or v.get("label") in ALIVE_LABELS
            for v in history[:i])
        if not alive_before:
            continue
        when = _verdict_time(history[i])
        if when is None:
            continue
        return when, history[i], (
            f"Verdict label fell to {label} after the pool had been "
            "alive — demand is no longer holding")
    return None


def _rule_score_collapse(history: list):
    peak = None
    for i, verdict in enumerate(history):
        score = _score(verdict)
        if score is None:
            continue
        if peak is None or score > peak:
            peak = score
        if i == 0 or peak is None:
            continue
        if score < DEAD_SCORE_CEILING and peak - score >= SCORE_COLLAPSE_DELTA:
            when = _verdict_time(verdict)
            if when is None:
                continue
            return when, verdict, (
                f"Demand Score collapsed {peak - score:.2f} points from "
                f"its peak of {peak:.2f} to {score:.2f}")
    return None


def _rule_reserve_collapse(history: list):
    peak = None
    for i, verdict in enumerate(history):
        reserve = _reserve(verdict)
        if reserve is None:
            continue
        if peak is None or reserve > peak:
            peak = reserve
        if i == 0 or peak is None:
            continue
        if peak >= RESERVE_PEAK_MIN_USD and reserve <= RESERVE_FLOOR_USD \
                and reserve * RESERVE_COLLAPSE_MULT <= peak:
            when = _verdict_time(verdict)
            if when is None:
                continue
            return when, verdict, (
                f"Liquidity fell from ${peak:,.0f} at its peak to "
                f"${reserve:,.0f} — drained below the "
                f"${RESERVE_FLOOR_USD:,.0f} floor")
    return None


def _rule_sell_pressure_collapse(history: list):
    for i in range(1, len(history)):
        if "SELL_PRESSURE" not in _flags(history[i]):
            continue
        if history[i].get("label") not in ("WEAK", "AVOID"):
            continue
        if any("SELL_PRESSURE" in _flags(v) for v in history[:i]):
            continue  # pressure was there from the start, not a takeover
        when = _verdict_time(history[i])
        if when is None:
            continue
        return when, history[i], (
            "The SELL_PRESSURE red flag appeared as the verdict fell "
            f"to {history[i].get('label')} — sellers took over and "
            "buyers left")
    return None


_VERDICT_RULES = {
    "liquidity_drained": _rule_liquidity_drained,
    "label_collapse": _rule_label_collapse,
    "score_collapse": _rule_score_collapse,
    "reserve_collapse": _rule_reserve_collapse,
    "sell_pressure_collapse": _rule_sell_pressure_collapse,
}


# ---------------------------------------------------------------------------
# Agent outcome — what the paper agent did with this pool
# ---------------------------------------------------------------------------

def _agent_outcome(address: str, history: list, portfolio) -> dict:
    """Summarise the agent's history with one pool.

    ``portfolio`` is the derived portfolio (None when the ledger is
    unavailable — the outcome is then honestly 'unknown', never guessed).
    """
    if portfolio is None:
        return {"status": "unknown",
                "note": "Agent ledger unavailable — the agent's outcome "
                        "for this pool is unknown, not guessed."}

    closed = [c for c in portfolio["closed_positions"]
              if c["pool_address"] == address]
    open_pos = next((p for p in portfolio["open_positions"]
                     if p["pool_address"] == address), None)
    trades = [{
        "entry_at": c["entry_at"], "entry_price": c["entry_price"],
        "entry_score": c["entry_score"], "entry_label": c["entry_label"],
        "exit_at": c["exit_at"], "exit_price": c["exit_price"],
        "exit_score": c["exit_score"], "exit_label": c["exit_label"],
        "exit_reason": c["exit_reason"], "return_pct": c["return_pct"],
        "pnl_usd": c["pnl_usd"],
    } for c in closed]

    if open_pos is not None:
        return {
            "status": "open",
            "note": "The agent still holds this paper position — the "
                    "death was called on verdict evidence before the "
                    "agent's own exit rules fired.",
            "entry_at": open_pos["entry_at"],
            "entry_price": open_pos["entry_price"],
            "entry_score": open_pos["entry_score"],
            "entry_label": open_pos["entry_label"],
            "last_price": open_pos["last_price"],
            "price_stale": open_pos["price_stale"],
            "unrealised_pnl_usd": open_pos["unrealised_pnl_usd"],
            "closed_trades": trades,
        }
    if closed:
        total = round(sum(t["pnl_usd"] for t in trades), 2)
        return {
            "status": "closed",
            "note": "The agent traded this pool; every closed paper "
                    "trade is listed.",
            "trades": trades,
            "total_pnl_usd": total,
        }

    # Never traded: say why, from the verdict side of the record only.
    ever_strong_flagged = any(
        v.get("label") == "STRONG" and _flags(v) for v in history)
    ever_qualified = any(
        v.get("label") == "STRONG" and not _flags(v)
        and (_score(v) is not None and _score(v) >= OPEN_MIN_SCORE)
        for v in history)
    if ever_strong_flagged:
        return {
            "status": "never_traded", "save": True,
            "note": "The score said STRONG, but red flags vetoed the "
                    "open every time — the agent never traded this pool. "
                    "The flags were right: this is a save, not a miss.",
        }
    if ever_qualified:
        return {
            "status": "never_traded", "save": False,
            "note": "The verdict qualified at least once (STRONG, clean, "
                    "score >= 70) but the ledger records no trade — the "
                    "agent may have had no cached price or no free cash "
                    "at that snapshot.",
        }
    return {
        "status": "never_traded", "save": False,
        "note": "Never qualified for an open — the agent only buys "
                "STRONG verdicts (score >= 70) with zero red flags.",
    }


# ---------------------------------------------------------------------------
# Derivation
# ---------------------------------------------------------------------------

def derive_autopsies(store: VerdictStore, ledger: Optional[dict] = None,
                     portfolio: Optional[dict] = None) -> list:
    """Derive autopsy records from the store (+ ledger).  Pure.

    One record per dead pool, most recent death first.  Deterministic:
    the same store and ledger always derive the same feed.
    """
    if portfolio is None and ledger is not None:
        try:
            portfolio = derive_portfolio(ledger)
        except LedgerError:
            portfolio = None

    # Agent losses are ledger evidence, indexed by pool.
    loss_closes: dict = {}
    if portfolio is not None:
        for closed in portfolio["closed_positions"]:
            pnl = closed.get("pnl_usd")
            if isinstance(pnl, (int, float)) and pnl < 0:
                loss_closes.setdefault(closed["pool_address"], []).append(closed)

    records = []
    for address in store.known_addresses():
        history = _pool_history(store, address)
        if not history:
            continue

        fired = {}  # rule -> (fire_time, firing_verdict|None, detail)
        for rule, check in _VERDICT_RULES.items():
            hit = check(history)
            if hit is not None:
                fired[rule] = hit
        if address in loss_closes:
            losses = sorted(loss_closes[address],
                            key=lambda c: c.get("exit_at") or "")
            first = losses[0]
            when = parse_iso8601(first.get("exit_at"))
            if when is not None:
                fired["agent_loss"] = (when, None, (
                    f"The agent closed its paper position at a loss "
                    f"({first['pnl_usd']:+.2f} USD, exit: "
                    f"{first.get('exit_reason') or 'unknown'}) — the "
                    "market confirmed the collapse"))
        if not fired:
            continue

        died_at = min(hit[0] for hit in fired.values())
        primary = next(
            rule for rule in RULE_PRIORITY
            if rule in fired and fired[rule][0] == died_at)
        also = [rule for rule in RULE_PRIORITY
                if rule in fired and rule != primary]
        _, firing_verdict, detail = fired[primary]

        born = history[0]
        final = history[-1]
        scored = [(v, _score(v)) for v in history]
        numeric = [(v, s) for v, s in scored if s is not None]
        peak_verdict, peak_score = (max(numeric, key=lambda vs: vs[1])
                                    if numeric else (None, None))
        final_score = _score(final)

        records.append({
            "pool_address": address,
            "base_token_address": born.get("base_token_address"),
            "name": born.get("name") or "",
            "born": {
                "verdict_at": born.get("verdict_at"),
                "score": _score(born),
                "label": born.get("label"),
                "bull_reasons": born.get("bull_reasons") or [],
                "red_flags": _flags(born),
            },
            "peak": {
                "verdict_at": peak_verdict.get("verdict_at")
                if peak_verdict else None,
                "score": peak_score,
                "label": peak_verdict.get("label") if peak_verdict else None,
                "bull_reasons": (peak_verdict.get("bull_reasons") or [])
                if peak_verdict else [],
                "bear_points": (peak_verdict.get("bear_points") or [])
                if peak_verdict else [],
                "red_flags": _flags(peak_verdict) if peak_verdict else [],
            },
            "died": {
                "at": died_at.isoformat(),
                "trigger": primary,
                "detail": detail,
                "also_triggered": also,
                "verdict_at": (firing_verdict.get("verdict_at")
                               if firing_verdict else None),
                "score": (_score(firing_verdict)
                          if firing_verdict else None),
                "label": (firing_verdict.get("label")
                          if firing_verdict else None),
            },
            "final": {
                "verdict_at": final.get("verdict_at"),
                "score": final_score,
                "label": final.get("label"),
                "red_flags": _flags(final),
                "reserve_in_usd": _reserve(final),
            },
            "peak_score": peak_score,
            "final_score": final_score,
            "score_drop": (round(peak_score - final_score, 2)
                           if peak_score is not None
                           and final_score is not None else None),
            "verdict_count": len(history),
            "agent": _agent_outcome(address, history, portfolio),
        })

    records.sort(key=lambda r: r["died"]["at"], reverse=True)
    return records


def autopsy_payload(store: VerdictStore, ledger: Optional[dict] = None,
                    now: Optional[datetime] = None) -> dict:
    """The autopsy feed envelope (site/api/autopsy.json)."""
    now = now or datetime.now(timezone.utc)
    portfolio = None
    if ledger is not None:
        try:
            portfolio = derive_portfolio(ledger)
        except LedgerError:
            portfolio = None
    records = derive_autopsies(store, ledger=ledger, portfolio=portfolio)
    snapshot_at = store.snapshot_at
    payload = {
        "ok": True,
        "kind": "autopsy_feed",
        "api_version": API_VERSION,
        "generated_at": now.isoformat(),
        "snapshot_at": snapshot_at.isoformat() if snapshot_at else None,
        "empty": store.is_empty,
        "count": len(records),
        "pools_tracked": len(store.known_addresses()),
        "agent_outcomes_available": portfolio is not None,
        "death_rules": DEATH_RULES,
        "thresholds": {
            "score_collapse_delta": SCORE_COLLAPSE_DELTA,
            "dead_score_ceiling": DEAD_SCORE_CEILING,
            "alive_score": ALIVE_SCORE,
            "reserve_peak_min_usd": RESERVE_PEAK_MIN_USD,
            "reserve_floor_usd": RESERVE_FLOOR_USD,
            "reserve_collapse_max_fraction": 0.05,
        },
        "autopsies": records,
    }
    if not records:
        payload["note"] = EMPTY_NOTE
    return payload


def run_autopsy(data_dir) -> dict:
    """Load store + ledger from ``data_dir`` and derive the feed.

    A missing ledger derives the feed with agent outcomes 'unknown'; a
    corrupt ledger does the same plus a warning — the feed itself is
    verdict-derived and must not die with the ledger (the ledger's own
    error is surfaced by the agent/export path).
    """
    data_dir = Path(data_dir)
    store = VerdictStore(data_dir / "verdicts")
    warnings = list(store.warnings)
    ledger = None
    ledger_path = data_dir / "agent" / "ledger.json"
    if ledger_path.is_file():
        try:
            ledger = load_ledger(ledger_path)
        except LedgerError as exc:
            warnings.append(f"agent ledger unreadable: {exc}")
    payload = autopsy_payload(store, ledger=ledger)
    return {"payload": payload, "warnings": warnings}


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="tailscope-autopsy",
                                     description=__doc__)
    parser.add_argument("--data-dir", default="data")
    args = parser.parse_args(argv)
    result = run_autopsy(Path(args.data_dir))
    for warning in result["warnings"]:
        print(f"WARNING: {warning}", file=sys.stderr)
    payload = result["payload"]
    print(f"Autopsy feed: {payload['count']} death(s) derived from "
          f"{payload['pools_tracked']} tracked pool(s)")
    for record in payload["autopsies"]:
        print(f"  {record['name'] or record['pool_address']} — "
              f"peak {record['peak_score']} -> final "
              f"{record['final_score']} · died {record['died']['at']} "
              f"({record['died']['trigger']})")
    if not payload["autopsies"]:
        print(f"  {payload['note']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
