"""TailScope verdict scoring engine — lapis 1 doctrine from IDEA.md.

Demand is only believed when it is *proven on-chain*: unique traders, sane
volume-per-trader, buyer/seller balance and consistency across time windows.
Every verdict is born two-sided: bull evidence and the strongest bear case
are computed from the SAME inputs, alongside an explicit red-flag list.

Design rules:
- Pure functions of the PoolSnapshot: same input -> same score (deterministic).
- No division by zero anywhere: every ratio goes through safe_div / guards.
- Missing data (e.g. reserve_in_usd=None on a brand-new pool) is scored as
  *unknown*, never silently treated as zero or as healthy.
"""

from __future__ import annotations

import math
from datetime import datetime, timezone

from .models import PoolSnapshot, Verdict

# ---------------------------------------------------------------------------
# Weights and label thresholds
# ---------------------------------------------------------------------------
W_DEMAND = 0.50
W_LIQUIDITY = 0.30
W_MOMENTUM = 0.20

LABEL_STRONG = 70.0
LABEL_WATCH = 50.0
LABEL_WEAK = 30.0

# Red-flag score penalties (applied after the weighted sub-score blend).
FLAG_PENALTIES = {
    "NO_LIQUIDITY": 25.0,
    "WASH_SIGNATURE": 25.0,
    "SELL_PRESSURE": 15.0,
    "THIN_LIQUIDITY_CHURN": 15.0,
    "INFANT_PUMP": 15.0,
    "EXTREME_PRICE_MOVE": 10.0,
    "SINGLE_TRADER": 20.0,
    "UNKNOWN_LIQUIDITY": 5.0,
}

# Verdict decay by age (IDEA.md: fresh -> aging -> stale -> dead).
# A verdict is a claim about a moment; pools mutate in minutes, so the
# claim's shelf life is short.  Thresholds:
#   fresh  < 15 minutes   — data still describes the pool
#   aging  < 2 hours      — usable, re-score soon
#   stale  < 12 hours     — historical only, must be re-earned from new data
#   dead   >= 12 hours    — expired; belongs to track record / autopsy
DECAY_FRESH_S = 15 * 60
DECAY_AGING_S = 2 * 3600
DECAY_STALE_S = 12 * 3600


def safe_div(numerator: float, denominator: float, default: float = 0.0) -> float:
    """Division that can never raise or produce inf/nan from a zero base."""
    if denominator == 0:
        return default
    result = numerator / denominator
    if math.isnan(result) or math.isinf(result):
        return default
    return result


def _clamp(value: float, lo: float = 0.0, hi: float = 100.0) -> float:
    return max(lo, min(hi, value))


def _log_scale(value: float, saturation: float) -> float:
    """0..1 log-scaled saturation curve: 0 at value<=0, ~1 at saturation."""
    if value <= 0 or saturation <= 0:
        return 0.0
    return _clamp(math.log1p(value) / math.log1p(saturation), 0.0, 1.0)


# ---------------------------------------------------------------------------
# Sub-scores
# ---------------------------------------------------------------------------

def demand_proof_score(snap: PoolSnapshot) -> float:
    """0-100. Is there *proven* demand, spread across real traders?"""
    h24 = snap.windows["h24"]
    h6 = snap.windows["h6"]

    # Breadth: unique traders over 24h, log-saturating at 2,000.
    breadth = _log_scale(h24.unique_traders, 2000) * 40.0

    # Sanity of volume per unique trader: organic flow sits in a band.
    # Pennies per trader = dust/airdrop farming; tens of thousands per
    # trader with few traders = wash signature.
    vpt = safe_div(h24.volume_usd, h24.unique_traders)
    if h24.unique_traders == 0:
        sanity = 0.0
    elif vpt < 5:
        sanity = 4.0
    elif vpt < 20:
        sanity = 10.0
    elif vpt <= 5000:
        sanity = 20.0
    elif vpt <= 20000:
        sanity = 10.0
    else:
        sanity = 2.0

    # Buyer/seller balance (h24): buyers at least matching sellers is demand.
    balance_ratio = safe_div(h24.buyers, h24.buyers + h24.sellers)
    if h24.buyers + h24.sellers == 0:
        balance = 0.0
    else:
        # 0.5 (even) -> 14, 0.65+ -> 20, 0.35 -> ~6, 0 -> 0
        balance = _clamp((balance_ratio - 0.2) / 0.45) * 20.0

    # Cross-window consistency: demand visible in several windows, and the
    # most recent hour not collapsed versus the 6h run-rate.
    active_windows = sum(
        1 for w in ("m5", "m15", "m30", "h1", "h6", "h24")
        if snap.windows[w].unique_traders > 0)
    consistency = (active_windows / 6.0) * 12.0
    h1_rate = safe_div(snap.windows["h1"].unique_traders, 1.0)
    h6_rate = safe_div(h6.unique_traders, 6.0)
    if h6_rate > 0 and h1_rate >= 0.5 * h6_rate:
        consistency += 8.0
    elif h6.unique_traders == 0:
        consistency += 0.0
    else:
        consistency += 2.0

    return _clamp(breadth + sanity + balance + consistency)


def liquidity_score(snap: PoolSnapshot) -> float:
    """0-100. None reserve = unknown (scored low-neutral, flagged separately)."""
    if snap.reserve_in_usd is None:
        return 30.0
    if snap.reserve_in_usd <= 0:
        return 0.0
    return _clamp(_log_scale(snap.reserve_in_usd, 250_000) * 100.0)


def momentum_sanity_score(snap: PoolSnapshot) -> float:
    """0-100. Positive-but-sane momentum scores; parabolic or collapsing
    price action is penalised — chasing a vertical candle is not demand."""
    h1 = snap.windows["h1"].price_change_pct
    h6 = snap.windows["h6"].price_change_pct
    h24 = snap.windows["h24"].price_change_pct

    def band(pct: float) -> float:
        if pct <= -50:
            return 0.0
        if pct < -10:
            return 8.0
        if pct < 0:
            return 14.0
        if pct <= 50:
            return 25.0
        if pct <= 150:
            return 18.0
        if pct <= 500:
            return 8.0
        return 2.0  # parabolic: >500% in the window

    # h24 dominates, h6 supports, h1 is noise-checked.
    return _clamp(band(h24) * 2.0 + band(h6) * 1.2 + band(h1) * 0.8)


# ---------------------------------------------------------------------------
# Red flags + two-sided evidence
# ---------------------------------------------------------------------------

def detect_red_flags(snap: PoolSnapshot, now: datetime) -> list:
    flags = []
    h24 = snap.windows["h24"]
    h1 = snap.windows["h1"]
    vpt = safe_div(h24.volume_usd, h24.unique_traders)

    if snap.reserve_in_usd is None:
        flags.append("UNKNOWN_LIQUIDITY")
    elif snap.reserve_in_usd <= 0:
        flags.append("NO_LIQUIDITY")

    if h24.unique_traders > 0 and h24.unique_traders <= 2 and (h24.buys + h24.sells) > 0:
        flags.append("SINGLE_TRADER")

    # Wash signature: serious volume concentrated in very few wallets.
    if h24.volume_usd >= 50_000 and h24.unique_traders < 100 and vpt > 1_000:
        flags.append("WASH_SIGNATURE")

    # Exit pressure: sellers dominate buyers by >2x with real participation.
    if h24.buyers > 0 and h24.sellers >= 20 and h24.sellers > 2 * h24.buyers:
        flags.append("SELL_PRESSURE")
    elif h24.buyers == 0 and h24.sellers >= 20:
        flags.append("SELL_PRESSURE")

    # Churn far beyond what the liquidity can honestly support.
    if (snap.reserve_in_usd is not None and 0 < snap.reserve_in_usd < 5_000
            and h24.volume_usd > 5 * snap.reserve_in_usd):
        flags.append("THIN_LIQUIDITY_CHURN")

    # Brand-new pool already in a vertical move.
    if snap.pool_created_at is not None:
        age_min = (now - snap.pool_created_at).total_seconds() / 60.0
        if 0 <= age_min < 30 and abs(h1.price_change_pct) > 100:
            flags.append("INFANT_PUMP")

    if abs(h24.price_change_pct) > 1000:
        flags.append("EXTREME_PRICE_MOVE")

    return flags


def build_evidence(snap: PoolSnapshot, flags: list, now: datetime):
    """Bull reasons and bear points, both derived from the same inputs."""
    h24 = snap.windows["h24"]
    h6 = snap.windows["h6"]
    bull, bear = [], []
    vpt = safe_div(h24.volume_usd, h24.unique_traders)

    # --- breadth of demand ---
    if h24.unique_traders >= 500:
        bull.append(f"{h24.unique_traders:,} unique traders in 24h — demand is broad, not one wallet")
    elif h24.unique_traders >= 50:
        bull.append(f"{h24.unique_traders} unique traders in 24h")
    elif h24.unique_traders > 0:
        bear.append(f"Only {h24.unique_traders} unique trader(s) in 24h — 'demand' may be a handful of wallets")
    else:
        bear.append("Zero unique traders in 24h — no demand evidence at all")

    # --- buyer/seller balance ---
    if h24.buyers + h24.sellers > 0:
        if h24.buyers > h24.sellers:
            bull.append(f"Buyers lead sellers {h24.buyers:,} : {h24.sellers:,} (24h)")
        elif h24.sellers > h24.buyers:
            bear.append(f"Sellers lead buyers {h24.sellers:,} : {h24.buyers:,} (24h) — exit pressure")
        else:
            bull.append("Buyers and sellers evenly matched (24h)")

    # --- volume quality ---
    if h24.unique_traders > 0:
        if 20 <= vpt <= 5000:
            bull.append(f"Volume per trader ${vpt:,.0f} — inside the organic band")
        elif vpt > 5000:
            bear.append(f"Volume per trader ${vpt:,.0f} is implausibly high for organic flow — wash risk")
        elif vpt < 5 and h24.volume_usd > 0:
            bear.append(f"Volume per trader only ${vpt:,.2f} — dust-sized trades, no real size behind demand")

    # --- liquidity ---
    if snap.reserve_in_usd is None:
        bear.append("Liquidity unknown — reserve not yet reported for this pool")
    elif snap.reserve_in_usd <= 0:
        bear.append("Reserve is $0 — no exit liquidity")
    elif snap.reserve_in_usd >= 50_000:
        bull.append(f"Liquidity ${snap.reserve_in_usd:,.0f} — exits are feasible")
    elif snap.reserve_in_usd < 5_000:
        bear.append(f"Liquidity only ${snap.reserve_in_usd:,.0f} — any real position moves the price")

    # --- momentum honesty ---
    if h24.price_change_pct > 150:
        bear.append(f"Price already {h24.price_change_pct:+,.0f}% in 24h — late entries chase the top")
    elif 0 < h24.price_change_pct <= 50:
        bull.append(f"Price {h24.price_change_pct:+.1f}% in 24h — positive but not parabolic")
    if h24.price_change_pct <= -50:
        bear.append(f"Price {h24.price_change_pct:+,.0f}% in 24h — demand is not holding the price")

    # --- persistence across windows ---
    active = sum(1 for w in ("m5", "m15", "m30", "h1", "h6", "h24")
                 if snap.windows[w].unique_traders > 0)
    if active >= 5:
        bull.append(f"Activity present in {active}/6 windows — not a single burst")
    elif 0 < active <= 2:
        bear.append(f"Activity in only {active}/6 windows — one burst, not sustained demand")
    if h6.unique_traders > 0 and snap.windows["h1"].unique_traders == 0:
        bear.append("No traders in the last hour despite 6h activity — momentum has stopped")

    # --- age ---
    if snap.pool_created_at is not None:
        age_min = (now - snap.pool_created_at).total_seconds() / 60.0
        if 0 <= age_min < 60:
            bear.append(f"Pool is {age_min:.0f} minutes old — no track record, highest rug window")
        elif age_min >= 24 * 60:
            bull.append(f"Pool has survived {age_min / 1440:.1f} days")

    # Red flags are the sharpest bear points; surface them first-class too.
    for flag in flags:
        bear.append(f"RED FLAG: {flag}")

    if not bull:
        bull.append("No positive demand evidence found in the data")
    if not bear:
        # A verdict is born two-sided (IDEA.md).  When no metric in this
        # snapshot argues against the pool, the honest bear case is the
        # risk the metrics cannot see yet — stated as such, never invented.
        bear.append(
            "No metric-level bear case in this snapshot — residual risk is "
            "off-metric (holder concentration, dev-wallet behaviour), which "
            "unit 1 does not enrich yet")
    return bull, bear


# ---------------------------------------------------------------------------
# Decay
# ---------------------------------------------------------------------------

def decay_status(verdict_at: datetime, now: datetime) -> str:
    """fresh -> aging -> stale -> dead, purely by verdict age."""
    age_s = (now - verdict_at).total_seconds()
    if age_s < DECAY_FRESH_S:
        return "fresh"
    if age_s < DECAY_AGING_S:
        return "aging"
    if age_s < DECAY_STALE_S:
        return "stale"
    return "dead"


def refresh_decay(verdict: Verdict, now: datetime) -> Verdict:
    """Recompute a verdict's decay status at `now` (does not mutate)."""
    from dataclasses import replace
    issued = datetime.fromisoformat(verdict.verdict_at)
    return replace(verdict, age_status=decay_status(issued, now))


# ---------------------------------------------------------------------------
# Main entry
# ---------------------------------------------------------------------------

def quote_symbol_of(name: Optional[str]) -> Optional[str]:
    """The quote side of a GeckoTerminal pair name ("STONK / USDC"
    -> "USDC"). The raw payload carries no token-symbol table (no
    `included` section), so the pair name — which GeckoTerminal
    itself formats as "BASE / QUOTE" — is the symbol source. A name
    without the separator yields None rather than a guess."""
    if not name or " / " not in name:
        return None
    symbol = name.rsplit(" / ", 1)[-1].strip()
    return symbol or None


def score_pool(snap: PoolSnapshot, now: datetime = None) -> Verdict:
    """Score one pool snapshot into a two-sided living verdict."""
    now = now or datetime.now(timezone.utc)
    h24 = snap.windows["h24"]

    flags = detect_red_flags(snap, now)
    bull, bear = build_evidence(snap, flags, now)

    sub = {
        "demand_proof": round(demand_proof_score(snap), 2),
        "liquidity": round(liquidity_score(snap), 2),
        "momentum_sanity": round(momentum_sanity_score(snap), 2),
    }
    blended = (W_DEMAND * sub["demand_proof"]
               + W_LIQUIDITY * sub["liquidity"]
               + W_MOMENTUM * sub["momentum_sanity"])
    penalty = sum(FLAG_PENALTIES.get(f, 0.0) for f in flags)
    score = _clamp(blended - penalty)

    if h24.unique_traders == 0 and h24.volume_usd == 0:
        label = "INSUFFICIENT_DATA"
        score = 0.0
    elif score >= LABEL_STRONG:
        label = "STRONG"
    elif score >= LABEL_WATCH:
        label = "WATCH"
    elif score >= LABEL_WEAK:
        label = "WEAK"
    else:
        label = "AVOID"

    return Verdict(
        pool_address=snap.pool_address,
        base_token_address=snap.base_token_address,
        name=snap.name,
        score=round(score, 2),
        label=label,
        sub_scores=sub,
        bull_reasons=bull,
        bear_points=bear,
        red_flags=flags,
        data_timestamp=snap.fetched_at.isoformat(),
        verdict_at=now.isoformat(),
        pool_created_at=snap.pool_created_at.isoformat() if snap.pool_created_at else None,
        reserve_in_usd=snap.reserve_in_usd,
        age_status=decay_status(now, now),
        quote_token_address=snap.quote_token_address,
        quote_symbol=quote_symbol_of(snap.name),
    )


def score_pools(snapshots, now: datetime = None) -> list:
    """Score many snapshots; result sorted by score, best first."""
    now = now or datetime.now(timezone.utc)
    verdicts = [score_pool(s, now=now) for s in snapshots]
    verdicts.sort(key=lambda v: v.score, reverse=True)
    return verdicts
