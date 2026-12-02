"""TailScope Verdict API — serving layer over the unit-1 verdict store.

Unit 1 persists scored verdicts append-only to ``data/verdicts/<ts>.json``
(one file per scoring run).  This module reads that store and serves it:

- ``list_verdicts``   — latest snapshot, filterable by min score / label
- ``get_verdict``     — one pool's current verdict by pool address
- ``history``         — every verdict ever issued for one pool, chronological
                        (the living-verdict timeline)

Faithfulness rule: served verdicts are the stored scoring output verbatim —
scores, labels, sub-scores, reasons and flags are NEVER recomputed here.
The single exception is ``age_status``: it is a clock, not a score, so it is
refreshed at serve time via :func:`tailscope.scoring.decay_status` (the same
function unit 1 uses), and each payload also carries the verdict's original
``data_timestamp`` plus the snapshot time, so consumers always see freshness.

Failure behaviour: a missing/empty store yields explicit empty payloads; a
corrupt snapshot file is skipped and named in ``store.warnings``; an unknown
pool address yields an explicit not-found payload.  Nothing here raises on
bad store contents.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from .models import parse_iso8601
from .scoring import decay_status

API_VERSION = "1"


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _iso(dt: Optional[datetime]) -> Optional[str]:
    return dt.isoformat() if dt else None


def _serve_verdict(stored: dict, now: datetime) -> dict:
    """Return a serve-ready copy of a stored verdict dict.

    All scoring fields pass through untouched; only ``age_status`` is
    refreshed against ``now`` (decay is time, not re-scoring).  If the
    stored ``verdict_at`` cannot be parsed, the stored status is kept.
    """
    served = dict(stored)
    issued = parse_iso8601(stored.get("verdict_at"))
    if issued is not None:
        served["age_status"] = decay_status(issued, now)
    return served


class VerdictStore:
    """Read-only view over the append-only verdict snapshot directory."""

    def __init__(self, verdicts_dir, now: Optional[datetime] = None):
        self.verdicts_dir = Path(verdicts_dir)
        self.now = now or _now()
        self.warnings: list = []
        # snapshots: list of {"run_at": datetime|None, "path": Path,
        #                     "verdicts": [dict, ...]} sorted oldest -> newest
        self._snapshots = self._load_snapshots()

    # -- loading ---------------------------------------------------------

    def _load_snapshots(self) -> list:
        if not self.verdicts_dir.is_dir():
            return []
        snapshots = []
        for path in sorted(self.verdicts_dir.glob("*.json")):
            try:
                payload = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
                self.warnings.append(f"skipped corrupt snapshot {path.name}: {exc}")
                continue
            if not isinstance(payload, dict) or not isinstance(
                    payload.get("verdicts"), list):
                self.warnings.append(
                    f"skipped malformed snapshot {path.name}: no 'verdicts' list")
                continue
            verdicts = [v for v in payload["verdicts"]
                        if isinstance(v, dict) and v.get("pool_address")]
            dropped = len(payload["verdicts"]) - len(verdicts)
            if dropped:
                self.warnings.append(
                    f"snapshot {path.name}: dropped {dropped} verdict(s) "
                    "without a pool_address")
            snapshots.append({
                "run_at": parse_iso8601(payload.get("run_at")),
                "path": path,
                "verdicts": verdicts,
            })
        # Chronological by the run_at recorded inside each file (fall back
        # to filename order, which the glob already gave us).
        snapshots.sort(key=lambda s: (s["run_at"] is None, s["run_at"]))
        return snapshots

    # -- store state -----------------------------------------------------

    @property
    def is_empty(self) -> bool:
        return not self._snapshots

    @property
    def snapshot_at(self) -> Optional[datetime]:
        """Run time of the newest snapshot, or None for an empty store."""
        if not self._snapshots:
            return None
        return self._snapshots[-1]["run_at"]

    def _latest_verdicts(self) -> list:
        """Newest snapshot's verdicts, deduplicated by pool address.

        Unit 1 already dedups, but the same pool can arrive from both the
        new-pools and trending sources; the API guarantees one entry per
        pool regardless of what a snapshot contains.  First occurrence
        wins (snapshots are stored best-first by score).
        """
        if not self._snapshots:
            return []
        seen = set()
        unique = []
        for verdict in self._snapshots[-1]["verdicts"]:
            address = verdict["pool_address"]
            if address in seen:
                continue
            seen.add(address)
            unique.append(verdict)
        return unique

    # -- queries ---------------------------------------------------------

    def list_verdicts(self, min_score: Optional[float] = None,
                      label: Optional[str] = None,
                      now: Optional[datetime] = None) -> list:
        """Current verdicts (stored dicts, decay refreshed), best first."""
        now = now or self.now
        out = []
        for verdict in self._latest_verdicts():
            if min_score is not None:
                score = verdict.get("score")
                if not isinstance(score, (int, float)) or score < min_score:
                    continue
            if label is not None and verdict.get("label") != label:
                continue
            out.append(_serve_verdict(verdict, now))
        return out

    def get_verdict(self, pool_address: str,
                    now: Optional[datetime] = None) -> Optional[dict]:
        """One pool's current verdict, or None if the pool is unknown."""
        now = now or self.now
        for verdict in self._latest_verdicts():
            if verdict["pool_address"] == pool_address:
                return _serve_verdict(verdict, now)
        return None

    def history(self, pool_address: str,
                now: Optional[datetime] = None) -> list:
        """Every verdict for one pool across all snapshots, oldest first."""
        now = now or self.now
        entries = []
        for snapshot in self._snapshots:
            for verdict in snapshot["verdicts"]:
                if verdict["pool_address"] == pool_address:
                    served = _serve_verdict(verdict, now)
                    served["snapshot_at"] = _iso(snapshot["run_at"])
                    entries.append(served)
        entries.sort(key=lambda v: v.get("verdict_at") or "")
        return entries

    def pool_addresses(self) -> list:
        """Pool addresses in the latest snapshot (export helper)."""
        return [v["pool_address"] for v in self._latest_verdicts()]

    def known_addresses(self) -> list:
        """Every pool address that appears in any snapshot."""
        seen = set()
        ordered = []
        for snapshot in self._snapshots:
            for verdict in snapshot["verdicts"]:
                address = verdict["pool_address"]
                if address not in seen:
                    seen.add(address)
                    ordered.append(address)
        return ordered

    # -- payload envelopes -------------------------------------------------

    def _envelope(self, kind: str, now: datetime) -> dict:
        return {
            "ok": True,
            "kind": kind,
            "api_version": API_VERSION,
            "generated_at": _iso(now),
            "snapshot_at": _iso(self.snapshot_at),
            "empty": self.is_empty,
        }

    def list_payload(self, min_score: Optional[float] = None,
                     label: Optional[str] = None,
                     now: Optional[datetime] = None) -> dict:
        now = now or self.now
        verdicts = self.list_verdicts(min_score=min_score, label=label, now=now)
        payload = self._envelope("verdict_list", now)
        payload["filters"] = {"min_score": min_score, "label": label}
        payload["count"] = len(verdicts)
        payload["verdicts"] = verdicts
        return payload

    def verdict_payload(self, pool_address: str,
                        now: Optional[datetime] = None) -> dict:
        now = now or self.now
        verdict = self.get_verdict(pool_address, now=now)
        if verdict is None:
            return self.not_found_payload(pool_address, now=now)
        payload = self._envelope("verdict", now)
        payload["verdict"] = verdict
        return payload

    def history_payload(self, pool_address: str,
                        now: Optional[datetime] = None) -> dict:
        now = now or self.now
        entries = self.history(pool_address, now=now)
        if not entries:
            return self.not_found_payload(pool_address, now=now)
        payload = self._envelope("verdict_history", now)
        payload["pool_address"] = pool_address
        payload["count"] = len(entries)
        payload["history"] = entries
        return payload

    def not_found_payload(self, pool_address: str,
                          now: Optional[datetime] = None) -> dict:
        now = now or self.now
        return {
            "ok": False,
            "error": "verdict_not_found",
            "pool_address": pool_address,
            "api_version": API_VERSION,
            "generated_at": _iso(now),
            "snapshot_at": _iso(self.snapshot_at),
            "empty": self.is_empty,
        }
