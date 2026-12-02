"""Data models for TailScope.

Raw GeckoTerminal pool payloads are normalised into PoolSnapshot objects so
the scoring engine never touches raw API dicts.  All numeric fields are
parsed defensively: the API returns numbers as strings, and very new pools
may have ``reserve_in_usd`` / ``fdv_usd`` / ``market_cap_usd`` set to None.
"""

from __future__ import annotations

from dataclasses import dataclass, field, asdict
from datetime import datetime, timezone
from typing import Optional

WINDOWS = ("m5", "m15", "m30", "h1", "h6", "h24")


def _to_float(value) -> Optional[float]:
    """Best-effort float conversion; returns None for missing/garbage."""
    if value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _to_int(value) -> int:
    """Best-effort int conversion; missing/garbage counts become 0."""
    if value is None:
        return 0
    try:
        return int(value)
    except (TypeError, ValueError):
        try:
            return int(float(value))
        except (TypeError, ValueError):
            return 0


def parse_iso8601(value) -> Optional[datetime]:
    """Parse an ISO-8601 timestamp (handles trailing 'Z'); None on failure."""
    if not value or not isinstance(value, str):
        return None
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(text)
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


@dataclass
class WindowStats:
    """Transaction / volume stats for one lookback window."""

    buys: int = 0
    sells: int = 0
    buyers: int = 0
    sellers: int = 0
    unique_traders: int = 0
    volume_usd: float = 0.0
    price_change_pct: float = 0.0


@dataclass
class PoolSnapshot:
    """One pool at one moment, normalised from a GeckoTerminal payload."""

    pool_address: str
    name: str
    base_token_address: Optional[str]
    quote_token_address: Optional[str]
    dex_id: Optional[str]
    pool_created_at: Optional[datetime]
    reserve_in_usd: Optional[float]  # None = unknown (very new pool)
    fdv_usd: Optional[float]
    base_token_price_usd: Optional[float]
    windows: dict = field(default_factory=dict)  # window name -> WindowStats
    fetched_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    source: str = "geckoterminal"

    @classmethod
    def from_api_pool(cls, pool: dict, fetched_at: Optional[datetime] = None,
                      source: str = "geckoterminal") -> "PoolSnapshot":
        attrs = pool.get("attributes") or {}
        rels = pool.get("relationships") or {}

        def rel_id(key):
            node = (rels.get(key) or {}).get("data") or {}
            rid = node.get("id")
            if isinstance(rid, str) and rid.startswith("solana_"):
                return rid[len("solana_"):]
            return rid

        tx = attrs.get("transactions") or {}
        vol = attrs.get("volume_usd") or {}
        pc = attrs.get("price_change_percentage") or {}
        windows = {}
        for w in WINDOWS:
            tw = tx.get(w) or {}
            windows[w] = WindowStats(
                buys=_to_int(tw.get("buys")),
                sells=_to_int(tw.get("sells")),
                buyers=_to_int(tw.get("buyers")),
                sellers=_to_int(tw.get("sellers")),
                unique_traders=_to_int(tw.get("unique_traders")),
                volume_usd=_to_float(vol.get(w)) or 0.0,
                price_change_pct=_to_float(pc.get(w)) or 0.0,
            )

        return cls(
            pool_address=attrs.get("address") or pool.get("id") or "",
            name=attrs.get("name") or "",
            base_token_address=rel_id("base_token"),
            quote_token_address=rel_id("quote_token"),
            dex_id=rel_id("dex"),
            pool_created_at=parse_iso8601(attrs.get("pool_created_at")),
            reserve_in_usd=_to_float(attrs.get("reserve_in_usd")),
            fdv_usd=_to_float(attrs.get("fdv_usd")),
            base_token_price_usd=_to_float(attrs.get("base_token_price_usd")),
            windows=windows,
            fetched_at=fetched_at or datetime.now(timezone.utc),
            source=source,
        )


@dataclass
class Verdict:
    """A scored, two-sided verdict on one pool.  This is the living object:
    born with bull evidence + bear case, it decays with age and its history
    is persisted append-only so later units can build the track record and
    autopsy views on top of it."""

    pool_address: str
    base_token_address: Optional[str]
    name: str
    score: float                      # 0-100 Demand Score
    label: str                        # STRONG / WATCH / WEAK / AVOID / INSUFFICIENT_DATA
    sub_scores: dict                  # demand_proof / liquidity / momentum_sanity (0-100)
    bull_reasons: list                # evidence FOR demand
    bear_points: list                 # strongest counter-arguments (same inputs)
    red_flags: list                   # explicit hard warnings
    data_timestamp: str               # ISO time the underlying data was fetched
    verdict_at: str                   # ISO time this verdict was issued
    pool_created_at: Optional[str]
    reserve_in_usd: Optional[float]
    age_status: str = "fresh"         # fresh / aging / stale / dead (by verdict age)
    # Quote side of the pair (fix round 12): the mint a self-execute
    # swap must SELL. PoolSnapshot always carried it from
    # GeckoTerminal; the Verdict used to drop it, which left every
    # export quote-blind and forced the front end to assume SOL.
    # Optional + defaulted: verdicts stored before this field existed
    # simply lack it, and consumers fall back (see app.js jupiterUrl).
    quote_token_address: Optional[str] = None
    quote_symbol: Optional[str] = None  # quote side of the pair name, e.g. "USDC"

    def to_dict(self) -> dict:
        return asdict(self)
