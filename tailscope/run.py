"""TailScope CLI: fetch live pools, score them, persist verdicts.

Usage:
    python3 -m tailscope.run [--endpoint new_pools|trending_pools|all]
                             [--data-dir data] [--limit N] [--no-fetch]

Verdicts are appended to data/verdicts/<timestamp>.json — an append-only
history that later units (track record, autopsy) build on.  With --no-fetch
the most recent cached raw payloads in data/raw/ are re-scored instead.

Held-pool coverage (fix round 14): the discovery feeds rotate, so a
pool the paper desk holds can drop out of new/trending while still
trading.  Every live run therefore ALSO re-fetches every pool with an
open paper position, by address, outside the discovery quota, and
scores those snapshots into the same verdict file — a held pool's
verdict is indistinguishable in kind from a discovery verdict, joins
the wire under the same selection, and gives the agent the fresh
price + verdict its close triggers need.  With --no-fetch the newest
cached held-pool payloads are re-scored the same way.
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

from . import agent as agent_mod
from . import fetch as fetch_mod
from .scoring import score_pools


def persist_verdicts(verdicts, verdicts_dir: Path, stamp: datetime) -> Path:
    verdicts_dir.mkdir(parents=True, exist_ok=True)
    path = verdicts_dir / f"{stamp.strftime('%Y%m%dT%H%M%SZ')}.json"
    counter = 1
    while path.exists():
        path = verdicts_dir / f"{stamp.strftime('%Y%m%dT%H%M%SZ')}-{counter}.json"
        counter += 1
    payload = {
        "run_at": stamp.isoformat(),
        "count": len(verdicts),
        "verdicts": [v.to_dict() for v in verdicts],
    }
    path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    return path


def held_pool_addresses(data_dir: Path) -> list:
    """Pool addresses with an open paper position (the desk's held set).

    Read from the agent ledger via the agent's own loader/derivation,
    so the definition of "held" can never drift from the track record.
    No ledger yet -> no held pools.  A corrupt ledger raises
    LedgerError: the run refuses rather than silently persisting a
    discovery-only snapshot the desk would misread as coverage.
    """
    ledger_path = data_dir / "agent" / "ledger.json"
    if not ledger_path.is_file():
        return []
    ledger = agent_mod.load_ledger(ledger_path)
    portfolio = agent_mod.derive_portfolio(ledger)
    return [p["pool_address"] for p in portfolio["open_positions"]]


def load_cached_snapshots(raw_dir: Path):
    """Rebuild snapshots from the newest cached payload per endpoint."""
    snapshots = []
    seen = set()
    for endpoint in ("new_pools", "trending_pools"):
        files = sorted(raw_dir.glob(f"*-{endpoint}.json"))
        if not files:
            continue
        payload = json.loads(files[-1].read_text(encoding="utf-8"))
        fetched_at = datetime.now(timezone.utc)
        for snap in fetch_mod.pools_from_payload(
                payload, fetched_at, source=f"cache:{endpoint}"):
            if snap.pool_address not in seen:
                seen.add(snap.pool_address)
                snapshots.append(snap)
    # Held-pool caches: one live fetch writes several chunk files
    # under a single batch stamp; rebuild from the newest stamp group.
    held_files = sorted(raw_dir.glob("*-held_pools*.json"))
    if held_files:
        newest_stamp = max(p.name.split("-", 1)[0] for p in held_files)
        fetched_at = datetime.now(timezone.utc)
        for path in held_files:
            if not path.name.startswith(newest_stamp):
                continue
            payload = json.loads(path.read_text(encoding="utf-8"))
            for snap in fetch_mod.pools_from_payload(
                    payload, fetched_at, source="cache:held_pools"):
                if snap.pool_address not in seen:
                    seen.add(snap.pool_address)
                    snapshots.append(snap)
    return snapshots


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="tailscope", description=__doc__)
    parser.add_argument("--endpoint", default="all",
                        choices=["all", "new_pools", "trending_pools"])
    parser.add_argument("--data-dir", default="data")
    parser.add_argument("--limit", type=int, default=0,
                        help="print only the top N verdicts (0 = all)")
    parser.add_argument("--no-fetch", action="store_true",
                        help="re-score cached raw payloads instead of fetching")
    args = parser.parse_args(argv)

    data_dir = Path(args.data_dir)
    raw_dir = data_dir / "raw"
    verdicts_dir = data_dir / "verdicts"

    try:
        if args.no_fetch:
            snapshots = load_cached_snapshots(raw_dir)
            if not snapshots:
                print("No cached payloads found in", raw_dir, file=sys.stderr)
                return 2
        elif args.endpoint == "all":
            snapshots = fetch_mod.fetch_all(raw_dir=raw_dir)
        else:
            snapshots = fetch_mod.fetch_pools(args.endpoint, raw_dir=raw_dir)
        if not args.no_fetch:
            # Held-pool coverage: re-fetch every pool the desk holds,
            # by address, in addition to the discovery quota.  A held
            # pool that is also in the discovery fetch keeps the
            # discovery snapshot (fetch_all's precedence doctrine).
            held = held_pool_addresses(data_dir)
            if held:
                held_snaps, missing = fetch_mod.fetch_pools_by_addresses(
                    held, raw_dir=raw_dir)
                seen = {s.pool_address for s in snapshots}
                added = 0
                for snap in held_snaps:
                    if snap.pool_address not in seen:
                        seen.add(snap.pool_address)
                        snapshots.append(snap)
                        added += 1
                print(f"Held-pool coverage: {len(held)} held, "
                      f"{len(held_snaps)} fetched, {added} beyond "
                      f"discovery, {len(missing)} not returned")
    except fetch_mod.FetchError as exc:
        print(f"FETCH FAILED: {exc}", file=sys.stderr)
        return 1
    except agent_mod.LedgerError as exc:
        print(f"LEDGER ERROR: {exc}", file=sys.stderr)
        return 1

    now = datetime.now(timezone.utc)
    verdicts = score_pools(snapshots, now=now)
    out_path = persist_verdicts(verdicts, verdicts_dir, now)

    print(f"Scored {len(verdicts)} pools -> {out_path}")
    shown = verdicts[:args.limit] if args.limit else verdicts
    for v in shown:
        flags = ",".join(v.red_flags) if v.red_flags else "-"
        print(f"{v.score:6.2f}  {v.label:<17} {v.name or v.pool_address}  flags={flags}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
