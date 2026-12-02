"""Data models for TailScope.

Raw GeckoTerminal pool payloads are normalised into PoolSnapshot objects so
the scoring engine never touches raw API dicts.  All numeric fields are
parsed defensively: the API returns numbers as strings, and very new pools
may have ``reserve_in_usd`` / ``fdv_usd`` / ``market_cap_usd`` set to None.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field, asdict
from datetime import datetime, timezone
from typing import Optional

WINDOWS = ("m5", "m15", "m30", "h1", "h6", "h24")

# ---------------------------------------------------------------------------
# Pair-name sanitization (fix round 13)
#
# GeckoTerminal formats pair names itself as "BASE / QUOTE", and for
# tokens whose metadata is broken it emits a bracketed placeholder as
# the base side — observed live: "[invalid] / SOL" (pool 3wybEir6…,
# 2026-12-02), which our intake used to pass through verbatim into
# verdicts, history, exports and the front-page tape.  A placeholder
# is not a name: the card becomes unidentifiable and reads as our own
# error.  Sanitizing here, at the single point every snapshot is
# built, means verdicts, history and the tape all inherit the fix.
# ---------------------------------------------------------------------------

_BRACKETED_PLACEHOLDER = re.compile(r"^\[.*\]$")


def _is_broken_name_side(text) -> bool:
    """True for a name side that carries no identity: missing, empty,
    or a bracketed placeholder such as "[invalid]" / "[unknown]"."""
    if text is None:
        return True
    stripped = str(text).strip()
    return not stripped or bool(_BRACKETED_PLACEHOLDER.match(stripped))


def _truncated_mint(address) -> Optional[str]:
    """First 6 chars + "…" — identifiable, and never an invented name."""
    if not address:
        return None
    text = str(address)
    return text[:6] + "…" if len(text) > 6 else text


def sanitize_pair_name(raw_name, base_token_address=None,
                       quote_token_address=None, base_symbol=None,
                       quote_symbol=None, pool_address=None) -> str:
    """Return a truthful pair name for display.

    A healthy "BASE / QUOTE" name passes through untouched.  A side
    that is empty or a bracketed placeholder is replaced by, in
    order: the token symbol when the payload carries one (the
    ``included`` token table), else the truncated token mint, else
    the truncated pool address.  The fallback is deliberately NOT an
    invented label: a truncated mint identifies the exact token and
    admits, honestly, that it has no readable name on file.
    """
    name = (raw_name or "").strip()
    if " / " in name:
        base_side, quote_side = (part.strip()
                                 for part in name.rsplit(" / ", 1))
    elif "/" in name and (name.startswith("/") or name.endswith("/")
                          or " /" in name or "/ " in name):
        # Malformed pair name (e.g. " / SOL" once stripped): a slash
        # hugging one side still separates base from quote.
        base_side, quote_side = (part.strip()
                                 for part in name.rsplit("/", 1))
    else:
        base_side, quote_side = name, None

    if _is_broken_name_side(base_side):
        base_side = (
            base_symbol if not _is_broken_name_side(base_symbol) else None
        ) or _truncated_mint(base_token_address) \
            or _truncated_mint(pool_address) or "unnamed"
    if quote_side is not None and _is_broken_name_side(quote_side):
        quote_side = (
            quote_symbol if not _is_broken_name_side(quote_symbol) else None
        ) or _truncated_mint(quote_token_address)
    if quote_side:
        return f"{base_side} / {quote_side}"
    return base_side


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
                      source: str = "geckoterminal",
                      token_symbols: Optional[dict] = None) -> "PoolSnapshot":
        attrs = pool.get("attributes") or {}
        rels = pool.get("relationships") or {}

        def rel_id(key):
            node = (rels.get(key) or {}).get("data") or {}
            rid = node.get("id")
            if isinstance(rid, str) and rid.startswith("solana_"):
                return rid[len("solana_"):]
            return rid

        base_token_address = rel_id("base_token")
        quote_token_address = rel_id("quote_token")
        pool_address = attrs.get("address") or pool.get("id") or ""
        symbols = token_symbols or {}
        name = sanitize_pair_name(
            attrs.get("name"),
            base_token_address=base_token_address,
            quote_token_address=quote_token_address,
            base_symbol=symbols.get(base_token_address),
            quote_symbol=symbols.get(quote_token_address),
            pool_address=pool_address,
        )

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
            pool_address=pool_address,
            name=name,
            base_token_address=base_token_address,
            quote_token_address=quote_token_address,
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
