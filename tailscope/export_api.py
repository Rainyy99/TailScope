"""TailScope Verdict API — static export for static hosting.

Usage:
    python3 -m tailscope.export_api [--data-dir data] [--out site/api]

Writes a static JSON tree that GitHub Pages / Cloudflare Pages can serve
as-is (this is the form hackathon judges consume):

    <out>/api.json                    API metadata + endpoint map
    <out>/index.json                  all current verdicts (list payload)
    <out>/verdicts/<pool_address>.json   one pool's current verdict
    <out>/history/<pool_address>.json    one pool's full verdict history
    <out>/agent.json                  paper-trading agent track record
    <out>/autopsy.json                autopsy feed (verdicts that died)
    <out>/README.md                   human-readable API documentation

The export is rebuilt cleanly each run: per-pool files from an older export
whose pool is no longer in the latest snapshot are removed, so a stale file
can never masquerade as a current verdict.  An empty verdict store still
produces a valid tree (explicit empty index + metadata + README).
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

from .agent import LedgerError, empty_track_record_payload, load_ledger, \
    track_record_payload
from .api import API_VERSION, VerdictStore
from .autopsy import autopsy_payload

_SAFE_FILENAME = re.compile(r"^[A-Za-z0-9_-]+$")

README_TEMPLATE = """# TailScope Verdict API

Judgment-as-a-service for the Solana long tail: every verdict below is a
two-sided demand verdict (bull evidence AND the strongest bear case) issued
by the TailScope scoring engine over live CoinGecko / GeckoTerminal data.

**Cost: free.** All endpoints are open during judging. A paid tier via
x402/USDC micropayments is roadmap only and is NOT implemented — nothing
here requires payment, an API key, or a wallet.

## Endpoints (static JSON)

| Path | Contents |
|------|----------|
| `api.json` | API metadata, generation time, endpoint map |
| `index.json` | All current verdicts (latest snapshot), best score first |
| `verdicts/<pool_address>.json` | The current verdict for one pool |
| `history/<pool_address>.json` | Every verdict ever issued for one pool, oldest first — the living-verdict timeline |
| `agent.json` | The paper-trading agent's public track record (see below) |
| `autopsy.json` | The autopsy feed: verdicts whose pools collapsed on evidence, with what the signals said at the time (see below) |

## Verdict fields

- `pool_address`, `base_token_address`, `name` — pool identity (Solana)
- `quote_token_address`, `quote_symbol` — the quote side of the pair:
  the mint a swap into this pool sells (e.g. USDC), and its symbol.
  Present on verdicts scored since fix round 12; older stored
  verdicts may lack them (consumers fall back to SOL)
- `score` — Demand Score, 0-100
- `label` — STRONG / WATCH / WEAK / AVOID / INSUFFICIENT_DATA
- `sub_scores` — `demand_proof`, `liquidity`, `momentum_sanity` (0-100 each)
- `bull_reasons` — evidence FOR real demand
- `bear_points` — the strongest counter-arguments, from the same inputs
- `red_flags` — explicit hard warnings (may be empty)
- `data_timestamp` — when the underlying market data was fetched
- `verdict_at` — when this verdict was issued
- `age_status` — verdict freshness: fresh / aging / stale / dead. Verdicts
  decay and must be re-earned from fresh data; check this before acting.
- `reserve_in_usd`, `pool_created_at` — pool context (reserve may be null
  for brand-new pools)

Wire selection: `index.json` lists markets, not pool contracts. A pool
whose reserve is exactly $0 never enters the wire, and each
(base, quote) pair appears once — the highest-reserve pool wins (the
same pair can trade on several DEXes at once). Pools the selection
drops are not deleted: their full history stays under
`history/<pool_address>.json`. Pools with an open paper position are
re-fetched by address and re-scored every cycle (see the agent
section below), so their verdicts join the same snapshot and pass
through the same selection — the wire shows every market the bureau
currently stands behind, not only this cycle's discoveries. Token names come from GeckoTerminal;
when its metadata for a token is a bracketed placeholder (e.g.
"[invalid]"), the name's base side falls back to the token's symbol
when the payload carries one, else its truncated mint — never an
invented label.

List and history responses are envelopes: `ok`, `kind`, `api_version`,
`generated_at`, `snapshot_at` (when the served snapshot was scored), and
`count`. A single-verdict response is the same envelope without `count`,
the verdict itself under `verdict`.

Errors: this site serves the STATIC export. An unknown pool address has
no file in the export, so the static host answers with its own HTTP 404
(on GitHub Pages, an HTML error page) — the static export cannot return
a JSON error body. The JSON error body
`{"ok": false, "error": "verdict_not_found", ...}` exists only in the
dynamic API (`tailscope/api.py`) when it is run as a live service.

## Agent track record (`agent.json`)

The TailScope agent trades its own verdicts **on paper** at live pool
prices — verdicts proven by outcomes, in the open. It holds no keys and
signs nothing; real execution is a Jupiter deep-link the user signs in
their own wallet. Rules (also embedded in the payload as `rules`):

- Start: $10,000 paper balance, fixed $100 paper notional per position.
- OPEN when a verdict is STRONG (score ≥ 70) with zero red flags and a
  known price; at most one open position per pool.
- CLOSE when a red flag appears, the verdict decays (WEAK / AVOID /
  INSUFFICIENT_DATA or score < 50), take-profit at +50%, or stop-loss
  at −30% from the entry price.
- Every pool with an open position is re-fetched by address and
  re-scored every cycle, so held positions are marked — and can
  exit — on fresh verdicts even after they rotate out of the
  discovery feeds. A pool that cannot be fetched or scored at all
  for 3 consecutive cycles is closed as INSUFFICIENT_DATA at its
  last known price; below that threshold it stays open at its last
  known price (`price_stale: true`) — never a fake exit at an
  invented price.
- Realisability guard: a price print is honoured in full only while
  the pool's reserve is at least $1,000. Below that floor the
  realisable price — for exits and for open-position marks alike —
  is the pool's last liquid price scaled by current / last-liquid
  reserve, sliding to $0 as the pool drains: a rugged pool's dust
  print is a residual ratio, not an exit anyone could take. Guarded
  settlements record `guard_applied` with the printed price, the
  settled price and the reserve figures on the entry itself.
  Closes booked before the guard existed at below-floor prints are
  corrected by append-only `CORRECTION` entries (the originals
  stand), and the affected closed positions show
  `pnl_as_booked_usd` next to their corrected `pnl_usd`.

The payload carries `summary` (cash, equity, realised/unrealised P&L,
trades, win rate), `open_positions`, `closed_positions` (entry/exit
verdicts + P&L) and the full append-only `entries` ledger, so every
number can be re-derived by hand.

## Autopsy feed (`autopsy.json`)

Verdicts are alive: born two-sided, they decay — and when the pool
behind one rugs, drains or collapses, the verdict moves here instead of
disappearing. The feed is derived **only** from stored history (verdict
snapshots + the agent ledger); nothing is re-scored and no death is
manufactured. Two honesty rules:

- **Death needs a before.** A pool needs at least two verdicts before a
  collapse can be claimed — one snapshot is a photograph, not a collapse.
- **Rotation is not death.** A pool that merely stops appearing in the
  new/trending feeds is *unknown*, not dead, and is never listed.

A pool is pronounced dead when one of these rules fires on its own
history (the payload embeds the same list as `death_rules`, with the
thresholds under `thresholds`): the agent closed a position at a loss;
the `NO_LIQUIDITY` flag appeared (reserve $0); the label fell to AVOID /
INSUFFICIENT_DATA after the pool had been alive; the score fell ≥ 40
points from its peak to below 30; liquidity fell from a ≥ $1,000 peak to
≤ $100 and ≤ 5% of the peak; or the `SELL_PRESSURE` flag appeared as the
verdict fell to WEAK / AVOID. A flag present from the pool's first
verdict never counts — that drain predates our records.

Each record carries `born` (the first verdict), `peak` (the strongest
verdict, with the bull evidence AND the bear case as recorded at the
time — "we saw X, the bear case warned Y"), `died` (timestamp, trigger
rule, plain-language detail, any other rules that also fired), `final`
(the last known state), and `agent`: the agent's outcome — closed
trades with P&L, a still-open position, or *never traded, and why*.
A STRONG verdict vetoed by red flags that later proved right is
recorded as a **save**. An empty feed (`count: 0`) is a valid,
explicit state — it means no stored verdict has collapsed on evidence
yet.

## Data source

CoinGecko / GeckoTerminal public API (Solana `new_pools` + `trending_pools`
feeds, plus a by-address re-fetch of every pool with an open paper
position each cycle), scored by TailScope's demand-proof doctrine: unique traders,
volume-per-trader sanity, buyer/seller balance, cross-window consistency,
liquidity, and explicit wash-trading / sell-pressure red flags.
"""


def _write_json(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2), encoding="utf-8")


def _clean_pool_dir(directory: Path) -> None:
    """Remove previously exported per-pool JSON files (clean rebuild)."""
    if directory.is_dir():
        for old in directory.glob("*.json"):
            old.unlink()


def export_api(store: VerdictStore, out_dir,
               now: datetime = None) -> dict:
    """Export the store to ``out_dir``; returns a summary dict."""
    now = now or datetime.now(timezone.utc)
    out_dir = Path(out_dir)
    verdicts_dir = out_dir / "verdicts"
    history_dir = out_dir / "history"
    out_dir.mkdir(parents=True, exist_ok=True)
    _clean_pool_dir(verdicts_dir)
    _clean_pool_dir(history_dir)

    warnings = list(store.warnings)
    index_payload = store.list_payload(now=now)
    _write_json(out_dir / "index.json", index_payload)

    verdict_files = 0
    for address in store.pool_addresses():
        if not _SAFE_FILENAME.match(address):
            warnings.append(
                f"skipped per-pool file for unsafe address {address!r}")
            continue
        _write_json(verdicts_dir / f"{address}.json",
                    store.verdict_payload(address, now=now))
        verdict_files += 1

    history_files = 0
    for address in store.known_addresses():
        if not _SAFE_FILENAME.match(address):
            continue  # already warned above if it is a current pool
        payload = store.history_payload(address, now=now)
        if payload.get("ok"):
            _write_json(history_dir / f"{address}.json", payload)
            history_files += 1

    # Agent track record: derived from the append-only ledger that lives
    # next to the verdict store (<data-dir>/agent/ledger.json).  A missing
    # ledger exports an explicit empty record; a corrupt one exports an
    # explicit error payload + warning — never a silent reset.
    ledger_path = store.verdicts_dir.parent / "agent" / "ledger.json"
    agent_entries = 0
    ledger = None
    if ledger_path.is_file():
        try:
            ledger = load_ledger(ledger_path)
            agent_payload = track_record_payload(ledger, now=now)
            agent_entries = len(agent_payload["entries"])
        except LedgerError as exc:
            warnings.append(f"agent ledger unreadable: {exc}")
            agent_payload = empty_track_record_payload(
                now=now, error="agent_ledger_unreadable")
    else:
        agent_payload = empty_track_record_payload(now=now)
    _write_json(out_dir / "agent.json", agent_payload)

    # Autopsy feed: derived purely from the same stored history (+ the
    # ledger, when readable).  A missing/corrupt ledger degrades the
    # agent outcomes to 'unknown' inside the payload — the verdict
    # evidence stands on its own and the feed is never blocked by it.
    autopsy = autopsy_payload(store, ledger=ledger, now=now)
    _write_json(out_dir / "autopsy.json", autopsy)

    metadata = {
        "name": "TailScope Verdict API",
        "api_version": API_VERSION,
        "generated_at": now.isoformat(),
        "snapshot_at": index_payload["snapshot_at"],
        "empty": store.is_empty,
        "verdict_count": index_payload["count"],
        "data_source": "CoinGecko / GeckoTerminal public API (Solana)",
        "pricing": "Free during judging. x402/USDC paid tier is roadmap "
                   "only and is not implemented.",
        "endpoints": {
            "index": "index.json",
            "verdict": "verdicts/<pool_address>.json",
            "history": "history/<pool_address>.json",
            "agent": "agent.json",
            "autopsy": "autopsy.json",
        },
    }
    _write_json(out_dir / "api.json", metadata)
    (out_dir / "README.md").write_text(README_TEMPLATE, encoding="utf-8")

    return {
        "out_dir": str(out_dir),
        "verdict_count": index_payload["count"],
        "verdict_files": verdict_files,
        "history_files": history_files,
        "agent_entries": agent_entries,
        "autopsy_count": autopsy["count"],
        "empty": store.is_empty,
        "snapshot_at": index_payload["snapshot_at"],
        "warnings": warnings,
    }


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="tailscope-export-api",
                                     description=__doc__)
    parser.add_argument("--data-dir", default="data")
    parser.add_argument("--out", default="site/api")
    args = parser.parse_args(argv)

    store = VerdictStore(Path(args.data_dir) / "verdicts")
    summary = export_api(store, Path(args.out))
    for warning in summary["warnings"]:
        print(f"WARNING: {warning}", file=sys.stderr)
    print(f"Exported {summary['verdict_count']} verdicts "
          f"({summary['verdict_files']} verdict files, "
          f"{summary['history_files']} history files, "
          f"{summary['agent_entries']} agent ledger entries, "
          f"{summary['autopsy_count']} autopsies) "
          f"-> {summary['out_dir']}")
    if summary["empty"]:
        print("NOTE: verdict store is empty — exported an explicit "
              "empty index.", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
