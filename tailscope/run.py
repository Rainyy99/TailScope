"""TailScope CLI: fetch live pools, score them, persist verdicts.

Usage:
    python3 -m tailscope.run [--endpoint new_pools|trending_pools|all]
                             [--data-dir data] [--limit N] [--no-fetch]

Verdicts are appended to data/verdicts/<timestamp>.json — an append-only
history that later units (track record, autopsy) build on.  With --no-fetch
the most recent cached raw payloads in data/raw/ are re-scored instead.
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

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
    except fetch_mod.FetchError as exc:
        print(f"FETCH FAILED: {exc}", file=sys.stderr)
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
