"""TailScope paper-trading agent — lapis 2 from IDEA.md.

The agent trades the engine's OWN verdicts, on paper, at live pool prices,
and publishes every decision.  It never holds keys, never signs anything
and never touches a wallet: real execution is a Jupiter deep-link the user
signs in their own wallet (see the site detail view).  Paper only, forever.

Rules (locked here; mirrored in the exported track record + site README):

- Capital: STARTING_BALANCE paper USD, fixed STAKE_USD per position.
- OPEN when a pool's verdict label is STRONG, its score is >=
  OPEN_MIN_SCORE, it carries ZERO red flags, and a valid price (> 0) is
  known for that snapshot.  Never open on INSUFFICIENT_DATA (its score is
  0, so the score gate already excludes it).  At most one open position
  per pool; a pool closed in a snapshot cannot re-open in that snapshot.
- CLOSE an open position, in this priority order, when the pool's verdict
  in a later snapshot shows: (1) any red flag -> "red_flags";
  (2) label WEAK / AVOID / INSUFFICIENT_DATA or score < CLOSE_SCORE_FLOOR
  -> "verdict_decay"; (3) price return >= TAKE_PROFIT_PCT -> "take_profit";
  (4) price return <= STOP_LOSS_PCT -> "stop_loss".
- Prices come ONLY from the snapshot's own data: each verdict's
  ``data_timestamp`` identifies the GeckoTerminal fetch that produced it,
  and the price is that fetch's ``base_token_price_usd`` for the pool,
  read from the raw cache (data/raw/).  A decision at snapshot T uses only
  T's data — no look-ahead.  A verdict whose fetch is not in the raw cache
  (e.g. re-scored offline) has no price and drives no decision.
- Missing / None / zero price: the pool is skipped for that snapshot.  An
  open position whose pool disappears from a snapshot (or loses its
  price) stays open, marked at its last known price with price_stale —
  never a fake exit at an invented price.

Accounting: the ledger (data/agent/ledger.json) is append-only.  Every
action is an entry; portfolio state is DERIVED by replaying entries, so
the numbers can never drift from the record:

    cash    = starting_balance - sum(open stakes) + sum(stake + pnl)
    pnl     = round(stake * (exit_price - entry_price) / entry_price, 2)
    equity  = cash + sum(open stakes marked at last known price)

All money is rounded to cents at every step; reconciliation is exact.
Ledger writes are atomic (tmp file + os.replace).  A corrupt ledger
raises LedgerError and is NEVER overwritten — the public track record
must not silently reset.  Processing is idempotent: each verdict
snapshot (identified by filename) is processed at most once, so
re-running the agent over the same store changes nothing.

Usage:
    python3 -m tailscope.agent [--data-dir data]
"""

from __future__ import annotations

import argparse
import json
import math
import os
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from .api import API_VERSION, VerdictStore
from .models import parse_iso8601

# ---------------------------------------------------------------------------
# Locked rules
# ---------------------------------------------------------------------------
STARTING_BALANCE = 10_000.00   # paper USD
STAKE_USD = 100.00             # fixed paper stake per position
OPEN_MIN_SCORE = 70.0          # STRONG label already implies >= 70; stated anyway
CLOSE_SCORE_FLOOR = 50.0       # below WATCH = the verdict has rotted
CLOSE_LABELS = ("WEAK", "AVOID", "INSUFFICIENT_DATA")
TAKE_PROFIT_PCT = 50.0         # close at +50% from entry price
STOP_LOSS_PCT = -30.0          # close at -30% from entry price

LEDGER_VERSION = 1
RULES = {
    "starting_balance_usd": STARTING_BALANCE,
    "stake_usd": STAKE_USD,
    "open": "label STRONG, score >= 70, zero red flags, valid price",
    "close_red_flags": "any red flag appears",
    "close_verdict_decay": "label WEAK/AVOID/INSUFFICIENT_DATA or score < 50",
    "take_profit_pct": TAKE_PROFIT_PCT,
    "stop_loss_pct": STOP_LOSS_PCT,
    "custody": "none — paper only; real execution is a user-signed "
               "Jupiter deep-link",
}

_RAW_STAMP = re.compile(r"^(\d{8}T\d{6}Z)")


class LedgerError(RuntimeError):
    """The on-disk ledger is unreadable or internally inconsistent."""


def _money(value: float) -> float:
    """Round to cents — the only way money is ever stored or summed."""
    return round(float(value), 2)


def _to_float(value) -> Optional[float]:
    if value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _valid_price(value) -> Optional[float]:
    """A usable price is a finite number > 0; anything else is 'no price'."""
    price = _to_float(value)
    if price is None or not math.isfinite(price) or price <= 0:
        return None
    return price


# ---------------------------------------------------------------------------
# Price index: (fetch stamp, pool address) -> price, from the raw cache
# ---------------------------------------------------------------------------

def load_price_index(raw_dir) -> dict:
    """Index GeckoTerminal raw caches by fetch stamp + pool address.

    The stamp is the filename prefix written by fetch.cache_raw
    (``<YYYYMMDDTHHMMSSZ>-<endpoint>.json``); it equals the
    ``data_timestamp`` of every verdict scored from that fetch.  Corrupt
    or shapeless cache files contribute no prices (they are skipped, not
    fatal — a missing price only ever *skips* a decision).
    """
    index: dict = {}
    raw_dir = Path(raw_dir)
    if not raw_dir.is_dir():
        return index
    for path in sorted(raw_dir.glob("*.json")):
        match = _RAW_STAMP.match(path.name)
        if not match:
            continue
        stamp = match.group(1)
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError):
            continue
        data = payload.get("data") if isinstance(payload, dict) else None
        if not isinstance(data, list):
            continue
        for pool in data:
            if not isinstance(pool, dict):
                continue
            attrs = pool.get("attributes") or {}
            address = attrs.get("address") or pool.get("id") or ""
            if not address:
                continue
            # First writer wins — matches fetch_all's new-before-trending
            # precedence for pools present in both feeds of one fetch.
            index.setdefault((stamp, address),
                             _to_float(attrs.get("base_token_price_usd")))
    return index


def price_for(price_index: dict, verdict: dict) -> Optional[float]:
    """The price of a verdict's pool *in that verdict's own snapshot*.

    None when the fetch is not cached or the price is missing/None/<=0 —
    the caller must treat None as 'no decision possible', never as 0.
    """
    fetched = parse_iso8601(verdict.get("data_timestamp"))
    if fetched is None:
        return None
    stamp = fetched.strftime("%Y%m%dT%H%M%SZ")
    return _valid_price(price_index.get((stamp, verdict.get("pool_address"))))


# ---------------------------------------------------------------------------
# Ledger: append-only actions; portfolio is derived, never stored as truth
# ---------------------------------------------------------------------------

def fresh_ledger() -> dict:
    return {
        "version": LEDGER_VERSION,
        "kind": "tailscope_agent_ledger",
        "starting_balance_usd": STARTING_BALANCE,
        "stake_usd": STAKE_USD,
        "processed_snapshots": [],
        "last_prices": {},   # pool -> {"price", "at", "stale"} observation cache
        "entries": [],
    }


def load_ledger(path) -> dict:
    """Load the ledger; a missing file means a fresh ledger.

    A corrupt or malformed file raises LedgerError — silently resetting
    the public track record would be a lie, so we refuse instead.
    """
    path = Path(path)
    if not path.is_file():
        return fresh_ledger()
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise LedgerError(f"ledger {path} is unreadable: {exc}") from exc
    if not isinstance(doc, dict) or not isinstance(doc.get("entries"), list) \
            or not isinstance(doc.get("processed_snapshots"), list):
        raise LedgerError(f"ledger {path} is malformed: missing entries/"
                          "processed_snapshots lists")
    for i, entry in enumerate(doc["entries"]):
        if not isinstance(entry, dict) \
                or entry.get("action") not in ("OPEN", "CLOSE") \
                or not entry.get("pool_address") \
                or _valid_price(entry.get("price")) is None \
                or _to_float(entry.get("stake_usd")) is None \
                or (entry["action"] == "CLOSE"
                    and _to_float(entry.get("pnl_usd")) is None):
            raise LedgerError(f"ledger {path} is malformed: entry {i} "
                              "fails validation")
    for key, default in fresh_ledger().items():
        doc.setdefault(key, default)
    return doc


def save_ledger(path, ledger: dict) -> None:
    """Atomic write: tmp file in the same directory + os.replace."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(ledger, indent=2), encoding="utf-8")
    os.replace(tmp, path)


def derive_portfolio(ledger: dict) -> dict:
    """Replay ledger entries into portfolio state.  Pure function.

    Raises LedgerError on an illegal state transition (double-open, close
    without open, unknown action) — that means the record itself is
    inconsistent and no number derived from it can be trusted.
    """
    starting = _money(ledger.get("starting_balance_usd", STARTING_BALANCE))
    cash = starting
    open_positions: dict = {}
    closed: list = []
    realised = 0.0
    for entry in ledger.get("entries", []):
        action = entry.get("action")
        address = entry.get("pool_address")
        if action == "OPEN":
            if address in open_positions:
                raise LedgerError(f"double OPEN for {address}")
            stake = _money(entry["stake_usd"])
            cash = _money(cash - stake)
            open_positions[address] = {
                "pool_address": address,
                "base_token_address": entry.get("base_token_address"),
                "name": entry.get("name") or "",
                "entry_price": entry["price"],
                "entry_at": entry["at"],
                "stake_usd": stake,
                "entry_score": entry.get("score"),
                "entry_label": entry.get("label"),
            }
        elif action == "CLOSE":
            if address not in open_positions:
                raise LedgerError(f"CLOSE without OPEN for {address}")
            pos = open_positions.pop(address)
            pnl = _money(entry["pnl_usd"])
            realised = _money(realised + pnl)
            cash = _money(cash + pos["stake_usd"] + pnl)
            closed.append({
                **pos,
                "exit_price": entry["price"],
                "exit_at": entry["at"],
                "exit_score": entry.get("score"),
                "exit_label": entry.get("label"),
                "exit_reason": entry.get("reason"),
                "return_pct": entry.get("return_pct"),
                "pnl_usd": pnl,
            })
        else:
            raise LedgerError(f"unknown ledger action {action!r}")

    last_prices = ledger.get("last_prices") or {}
    open_list = []
    unrealised = 0.0
    equity_marks = 0.0
    for address in sorted(open_positions):
        pos = dict(open_positions[address])
        mark = last_prices.get(address) or {}
        last_price = _valid_price(mark.get("price"))
        if last_price is None:
            last_price = pos["entry_price"]  # never marked since entry
        pos["last_price"] = last_price
        pos["last_price_at"] = mark.get("at")
        pos["price_stale"] = bool(mark.get("stale", False))
        pos["unrealised_pnl_usd"] = _money(
            pos["stake_usd"] * (last_price - pos["entry_price"]) / pos["entry_price"])
        unrealised = _money(unrealised + pos["unrealised_pnl_usd"])
        equity_marks = _money(equity_marks + pos["stake_usd"] + pos["unrealised_pnl_usd"])
        open_list.append(pos)
    closed.sort(key=lambda c: c["exit_at"] or "")
    return {
        "starting_balance_usd": starting,
        "cash_usd": cash,
        "realised_pnl_usd": realised,
        "unrealised_pnl_usd": unrealised,
        "equity_usd": _money(cash + equity_marks),
        "open_positions": open_list,
        "closed_positions": closed,
    }


# ---------------------------------------------------------------------------
# Decision engine: fold verdict snapshots into ledger entries
# ---------------------------------------------------------------------------

def _dedup_verdicts(verdicts: list) -> list:
    """One verdict per pool per snapshot; first (best-scored) wins."""
    seen = set()
    out = []
    for verdict in verdicts:
        address = verdict.get("pool_address")
        if not address or address in seen:
            continue
        seen.add(address)
        out.append(verdict)
    return out


def process_snapshots(store: VerdictStore, price_index: dict,
                      ledger: dict) -> list:
    """Process every unprocessed snapshot in chronological order.

    Mutates ``ledger`` (entries, processed list, last-price cache) and
    returns the list of NEW entries appended.  Snapshots already in the
    ledger's processed list are skipped wholesale — that is what makes
    re-running the agent idempotent.
    """
    portfolio = derive_portfolio(ledger)
    cash = portfolio["cash_usd"]
    open_map = {p["pool_address"]: p for p in portfolio["open_positions"]}
    processed = set(ledger["processed_snapshots"])
    last_prices = ledger.setdefault("last_prices", {})
    new_entries: list = []

    def record(entry: dict) -> None:
        entry = {"seq": len(ledger["entries"]) + len(new_entries) + 1, **entry}
        new_entries.append(entry)

    # VerdictStore is the canonical reader of the snapshot directory; its
    # snapshot list is chronological and already skips corrupt files.
    for snapshot in store._snapshots:
        snap_id = snapshot["path"].name
        if snap_id in processed:
            continue
        run_at = snapshot["run_at"]
        at = run_at.isoformat() if run_at else snap_id
        verdicts = _dedup_verdicts(snapshot["verdicts"])
        view = {v["pool_address"]: v for v in verdicts}
        closed_here = set()

        # -- closes first: verdicts that rotted free their stake --------
        for address in sorted(open_map):
            pos = open_map[address]
            verdict = view.get(address)
            if verdict is None:
                # Pool vanished from this snapshot: hold, mark stale.
                if address in last_prices:
                    last_prices[address]["stale"] = True
                continue
            price = price_for(price_index, verdict)
            if price is None:
                if address in last_prices:
                    last_prices[address]["stale"] = True
                continue
            last_prices[address] = {"price": price, "at": at, "stale": False}
            score = verdict.get("score")
            label = verdict.get("label")
            flags = verdict.get("red_flags") or []
            return_pct = (price - pos["entry_price"]) / pos["entry_price"] * 100.0
            reason = None
            if flags:
                reason = "red_flags"
            elif label in CLOSE_LABELS or not isinstance(score, (int, float)) \
                    or score < CLOSE_SCORE_FLOOR:
                reason = "verdict_decay"
            elif return_pct >= TAKE_PROFIT_PCT:
                reason = "take_profit"
            elif return_pct <= STOP_LOSS_PCT:
                reason = "stop_loss"
            if reason is None:
                continue
            pnl = _money(pos["stake_usd"] * (price - pos["entry_price"])
                         / pos["entry_price"])
            record({
                "action": "CLOSE", "at": at, "snapshot": snap_id,
                "pool_address": address,
                "base_token_address": pos["base_token_address"],
                "name": pos["name"], "price": price,
                "stake_usd": pos["stake_usd"], "pnl_usd": pnl,
                "return_pct": round(return_pct, 2),
                "score": score, "label": label, "reason": reason,
            })
            cash = _money(cash + pos["stake_usd"] + pnl)
            closed_here.add(address)
            del open_map[address]

        # -- opens: strongest clean verdicts first -----------------------
        candidates = []
        for verdict in verdicts:
            address = verdict["pool_address"]
            if address in open_map or address in closed_here:
                continue
            score = verdict.get("score")
            if verdict.get("label") != "STRONG":
                continue
            if not isinstance(score, (int, float)) or score < OPEN_MIN_SCORE:
                continue
            if verdict.get("red_flags"):
                continue
            price = price_for(price_index, verdict)
            if price is None:
                continue
            candidates.append((score, address, verdict, price))
        candidates.sort(key=lambda c: (-c[0], c[1]))
        for score, address, verdict, price in candidates:
            if cash < STAKE_USD:
                break  # fixed stake: no partial positions, ever
            record({
                "action": "OPEN", "at": at, "snapshot": snap_id,
                "pool_address": address,
                "base_token_address": verdict.get("base_token_address"),
                "name": verdict.get("name") or "", "price": price,
                "stake_usd": STAKE_USD, "score": score,
                "label": verdict.get("label"), "reason": "strong_clean_verdict",
            })
            cash = _money(cash - STAKE_USD)
            open_map[address] = {
                "pool_address": address,
                "base_token_address": verdict.get("base_token_address"),
                "name": verdict.get("name") or "",
                "entry_price": price, "entry_at": at,
                "stake_usd": STAKE_USD,
                "entry_score": score, "entry_label": verdict.get("label"),
            }
            last_prices[address] = {"price": price, "at": at, "stale": False}

        processed.add(snap_id)

    ledger["entries"].extend(new_entries)
    ledger["processed_snapshots"] = sorted(processed)
    return new_entries


def run_agent(data_dir) -> dict:
    """Load store + prices + ledger, process new snapshots, persist.

    Returns a summary dict (new entries, portfolio).  Raises LedgerError
    on a corrupt ledger — the caller must surface that, not reset it.
    """
    data_dir = Path(data_dir)
    store = VerdictStore(data_dir / "verdicts")
    price_index = load_price_index(data_dir / "raw")
    ledger_path = data_dir / "agent" / "ledger.json"
    ledger = load_ledger(ledger_path)
    new_entries = process_snapshots(store, price_index, ledger)
    if new_entries or not ledger_path.is_file():
        save_ledger(ledger_path, ledger)
    return {
        "ledger_path": str(ledger_path),
        "snapshots_processed_total": len(ledger["processed_snapshots"]),
        "new_entries": new_entries,
        "warnings": list(store.warnings),
        "portfolio": derive_portfolio(ledger),
        "ledger": ledger,
    }


# ---------------------------------------------------------------------------
# Track-record export payload (site/api/agent.json)
# ---------------------------------------------------------------------------

def track_record_payload(ledger: dict, now: datetime = None) -> dict:
    """The public track record: every action, both position lists, stats."""
    now = now or datetime.now(timezone.utc)
    portfolio = derive_portfolio(ledger)
    closed = portfolio["closed_positions"]
    wins = sum(1 for c in closed if c["pnl_usd"] > 0)
    losses = sum(1 for c in closed if c["pnl_usd"] < 0)
    return {
        "ok": True,
        "kind": "agent_track_record",
        "api_version": API_VERSION,
        "generated_at": now.isoformat(),
        "paper": True,
        "custody": "none — the agent holds no keys and signs nothing; "
                   "real execution is a user-signed Jupiter deep-link",
        "rules": dict(RULES),
        "summary": {
            "starting_balance_usd": portfolio["starting_balance_usd"],
            "cash_usd": portfolio["cash_usd"],
            "equity_usd": portfolio["equity_usd"],
            "realised_pnl_usd": portfolio["realised_pnl_usd"],
            "unrealised_pnl_usd": portfolio["unrealised_pnl_usd"],
            "trades": len(closed),
            "wins": wins,
            "losses": losses,
            "win_rate_pct": (round(wins / len(closed) * 100.0, 2)
                             if closed else None),
            "open_positions": len(portfolio["open_positions"]),
        },
        "open_positions": portfolio["open_positions"],
        "closed_positions": closed,
        "entries": ledger.get("entries", []),
    }


def empty_track_record_payload(now: datetime = None,
                               error: Optional[str] = None) -> dict:
    """Explicit payload for 'agent has not run' / 'ledger unreadable'."""
    now = now or datetime.now(timezone.utc)
    payload = {
        "ok": error is None,
        "kind": "agent_track_record",
        "api_version": API_VERSION,
        "generated_at": now.isoformat(),
        "paper": True,
        "custody": RULES["custody"],
        "rules": dict(RULES),
        "summary": {
            "starting_balance_usd": STARTING_BALANCE,
            "cash_usd": STARTING_BALANCE,
            "equity_usd": STARTING_BALANCE,
            "realised_pnl_usd": 0.0,
            "unrealised_pnl_usd": 0.0,
            "trades": 0, "wins": 0, "losses": 0,
            "win_rate_pct": None, "open_positions": 0,
        },
        "open_positions": [],
        "closed_positions": [],
        "entries": [],
    }
    if error:
        payload["error"] = error
    return payload


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="tailscope-agent", description=__doc__)
    parser.add_argument("--data-dir", default="data")
    args = parser.parse_args(argv)
    try:
        result = run_agent(Path(args.data_dir))
    except LedgerError as exc:
        print(f"LEDGER ERROR: {exc}", file=sys.stderr)
        return 1
    for warning in result["warnings"]:
        print(f"WARNING: {warning}", file=sys.stderr)
    portfolio = result["portfolio"]
    print(f"Agent: {len(result['new_entries'])} new action(s) this run; "
          f"{result['snapshots_processed_total']} snapshot(s) processed total")
    for entry in result["new_entries"]:
        line = (f"  {entry['action']:<5} {entry['name'] or entry['pool_address']} "
                f"@ {entry['price']:.6g}  ({entry['reason']}")
        if entry["action"] == "CLOSE":
            line += f", P&L {entry['pnl_usd']:+.2f}"
        print(line + ")")
    print(f"Portfolio: cash ${portfolio['cash_usd']:,.2f} · "
          f"equity ${portfolio['equity_usd']:,.2f} · "
          f"realised P&L ${portfolio['realised_pnl_usd']:+,.2f} · "
          f"{len(portfolio['open_positions'])} open / "
          f"{len(portfolio['closed_positions'])} closed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
