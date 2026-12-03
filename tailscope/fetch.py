"""GeckoTerminal public API fetch layer (stdlib urllib only, no API key).

Failure doctrine:
- HTTP 429 (rate limit) and transient 5xx / network errors: exponential
  backoff, honouring Retry-After when present.  After the retry budget is
  exhausted a clear FetchError is raised — never a silent empty result.
- Malformed JSON or a payload without a ``data`` list raises FetchError.
- An empty ``data`` list is a *valid* answer and returns [].
- Every successful raw response is cached to data/raw/<timestamp>-<name>.json
  so runs are reproducible and later units can re-score history.
"""

from __future__ import annotations

import json
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from .models import PoolSnapshot

BASE_URL = "https://api.geckoterminal.com/api/v2"
NETWORK = "solana"
ENDPOINTS = {
    "new_pools": f"/networks/{NETWORK}/new_pools",
    "trending_pools": f"/networks/{NETWORK}/trending_pools",
}
USER_AGENT = "TailScope/0.1 (+https://github.com/Rainyy99)"
DEFAULT_TIMEOUT = 30.0
MAX_RETRIES = 4          # total attempts = 1 + MAX_RETRIES
BASE_BACKOFF_S = 2.0     # 2, 4, 8, 16 ... capped
MAX_BACKOFF_S = 60.0


class FetchError(RuntimeError):
    """Raised when data cannot be fetched after all retries."""


def _backoff_seconds(attempt: int, retry_after: Optional[str]) -> float:
    if retry_after:
        try:
            return min(float(retry_after), MAX_BACKOFF_S)
        except ValueError:
            pass
    return min(BASE_BACKOFF_S * (2 ** attempt), MAX_BACKOFF_S)


def fetch_json(url: str, timeout: float = DEFAULT_TIMEOUT,
               max_retries: int = MAX_RETRIES,
               sleep=time.sleep) -> dict:
    """GET a JSON document with backoff on 429 / 5xx / network errors."""
    last_error = None
    for attempt in range(max_retries + 1):
        req = urllib.request.Request(
            url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                body = resp.read().decode("utf-8", errors="replace")
            try:
                return json.loads(body)
            except json.JSONDecodeError as exc:
                raise FetchError(f"Malformed JSON from {url}: {exc}") from exc
        except urllib.error.HTTPError as exc:
            last_error = exc
            if exc.code == 429 or 500 <= exc.code < 600:
                if attempt < max_retries:
                    sleep(_backoff_seconds(attempt, exc.headers.get("Retry-After")))
                    continue
            raise FetchError(
                f"HTTP {exc.code} from {url} after {attempt + 1} attempt(s)") from exc
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            last_error = exc
            if attempt < max_retries:
                sleep(_backoff_seconds(attempt, None))
                continue
            raise FetchError(
                f"Network error fetching {url} after {attempt + 1} attempt(s): "
                f"{exc}") from exc
    raise FetchError(f"Failed to fetch {url}: {last_error}")


def cache_raw(payload: dict, name: str, raw_dir: Path,
              fetched_at: datetime) -> Path:
    """Persist a raw API payload to data/raw/<timestamp>-<name>.json."""
    raw_dir.mkdir(parents=True, exist_ok=True)
    stamp = fetched_at.strftime("%Y%m%dT%H%M%SZ")
    path = raw_dir / f"{stamp}-{name}.json"
    counter = 1
    while path.exists():  # two fetches in the same second must not overwrite
        path = raw_dir / f"{stamp}-{name}-{counter}.json"
        counter += 1
    path.write_text(json.dumps(payload), encoding="utf-8")
    return path


def _token_symbols_from_payload(payload: dict) -> dict:
    """mint -> symbol from the payload's ``included`` token table.

    List responses do not always carry ``included`` (the 2026-12-02
    captures have none); when they do, the symbols let name
    sanitization prefer a real symbol over a truncated mint for
    placeholder-named tokens (fix round 13).
    """
    symbols = {}
    included = payload.get("included")
    if not isinstance(included, list):
        return symbols
    for entry in included:
        if not isinstance(entry, dict) or entry.get("type") != "token":
            continue
        rid = entry.get("id")
        symbol = (entry.get("attributes") or {}).get("symbol")
        if isinstance(rid, str) and rid.startswith("solana_"):
            rid = rid[len("solana_"):]
        if rid and symbol:
            symbols[rid] = symbol
    return symbols


def pools_from_payload(payload: dict, fetched_at: datetime,
                       source: str) -> list:
    """Normalise a GeckoTerminal list payload into PoolSnapshots."""
    data = payload.get("data")
    if data is None:
        raise FetchError("Payload has no 'data' field")
    if not isinstance(data, list):
        raise FetchError("Payload 'data' is not a list")
    token_symbols = _token_symbols_from_payload(payload)
    snapshots = []
    for pool in data:
        if not isinstance(pool, dict):
            continue
        snapshots.append(PoolSnapshot.from_api_pool(
            pool, fetched_at, source, token_symbols=token_symbols))
    return snapshots


def fetch_pools(endpoint: str = "new_pools", raw_dir: Optional[Path] = None,
                timeout: float = DEFAULT_TIMEOUT) -> list:
    """Fetch one endpoint, cache the raw payload, return PoolSnapshots."""
    if endpoint not in ENDPOINTS:
        raise ValueError(f"Unknown endpoint {endpoint!r}; choose from {sorted(ENDPOINTS)}")
    url = BASE_URL + ENDPOINTS[endpoint]
    fetched_at = datetime.now(timezone.utc)
    payload = fetch_json(url, timeout=timeout)
    if raw_dir is not None:
        cache_raw(payload, endpoint, Path(raw_dir), fetched_at)
    return pools_from_payload(payload, fetched_at, source=f"geckoterminal:{endpoint}")


def fetch_all(raw_dir: Optional[Path] = None) -> list:
    """Fetch new + trending pools, de-duplicated by pool address
    (first occurrence wins, so new_pools data takes precedence)."""
    seen = {}
    for endpoint in ("new_pools", "trending_pools"):
        for snap in fetch_pools(endpoint, raw_dir=raw_dir):
            seen.setdefault(snap.pool_address, snap)
    return list(seen.values())


# ---------------------------------------------------------------------------
# Held-pool coverage (fix round 14)
#
# The discovery feeds rotate: a pool the paper desk holds can vanish
# from new/trending while remaining perfectly alive on-chain.  Before
# this fix such a pool was never re-fetched, never re-scored and never
# repriced — its position froze at the entry price forever, because
# every close trigger needs either a fresh price or a fresh verdict.
# The desk therefore re-fetches every pool it holds, by address, on
# every cycle, through GeckoTerminal's pool-by-address endpoints:
# the multi-pool endpoint in chunks (one call per 30 addresses),
# falling back to the single-pool endpoint per address when a chunk
# request fails.  Pools GeckoTerminal does not return are reported
# as missing — the agent counts consecutive misses and, at the
# threshold, closes the position as INSUFFICIENT_DATA (see
# tailscope.agent).  A cycle in which NOT ONE held pool could be
# fetched is treated as an outage and raises FetchError: ageing every
# held position toward a forced close because the API is sick would
# be a lie in the track record.
# ---------------------------------------------------------------------------

POOL_PATH = f"/networks/{NETWORK}/pools"
MULTI_CHUNK = 30           # multi-pool endpoint address cap


def _merge_included(payloads: list) -> list:
    included = []
    for payload in payloads:
        extra = payload.get("included")
        if isinstance(extra, list):
            included.extend(e for e in extra if isinstance(e, dict))
    return included


def fetch_pools_by_addresses(addresses, raw_dir: Optional[Path] = None,
                             timeout: float = DEFAULT_TIMEOUT):
    """Fetch specific pools by address; returns (snapshots, missing).

    ``snapshots`` are PoolSnapshots for the pools GeckoTerminal
    returned (de-duplicated, restricted to the requested set);
    ``missing`` lists the requested addresses it did not return, in
    request order.  Successful responses are cached under the name
    ``held_pools`` with one shared batch timestamp, so the agent's
    price index resolves held verdicts exactly like discovery ones.
    Raises FetchError when addresses were requested but not one pool
    could be fetched (outage doctrine, above).
    """
    unique = list(dict.fromkeys(a for a in addresses if a))
    if not unique:
        return [], []
    fetched_at = datetime.now(timezone.utc)
    snapshots: list = []
    for start in range(0, len(unique), MULTI_CHUNK):
        chunk = unique[start:start + MULTI_CHUNK]
        url = BASE_URL + POOL_PATH + "/multi/" + ",".join(chunk)
        try:
            payload = fetch_json(url, timeout=timeout)
        except FetchError:
            payload = None
        if payload is not None:
            if raw_dir is not None:
                cache_raw(payload, "held_pools", Path(raw_dir), fetched_at)
            snapshots.extend(pools_from_payload(
                payload, fetched_at, source="geckoterminal:held_pools"))
            continue
        # Chunk-level failure: fall back to per-address fetches so one
        # bad chunk cannot mark thirty healthy pools missing.
        singles = []
        for address in chunk:
            try:
                singles.append(fetch_json(
                    BASE_URL + POOL_PATH + "/" + address, timeout=timeout))
            except FetchError:
                continue
        pool_dicts = []
        for single in singles:
            data = single.get("data")
            if isinstance(data, dict):
                pool_dicts.append(data)
            elif isinstance(data, list):
                pool_dicts.extend(p for p in data if isinstance(p, dict))
        if pool_dicts:
            wrapped = {"data": pool_dicts}
            included = _merge_included(singles)
            if included:
                wrapped["included"] = included
            if raw_dir is not None:
                cache_raw(wrapped, "held_pools", Path(raw_dir), fetched_at)
            snapshots.extend(pools_from_payload(
                wrapped, fetched_at, source="geckoterminal:held_pools"))
    requested = set(unique)
    seen = set()
    kept = []
    for snap in snapshots:
        if snap.pool_address in requested and snap.pool_address not in seen:
            seen.add(snap.pool_address)
            kept.append(snap)
    missing = [a for a in unique if a not in seen]
    if not kept:
        raise FetchError(
            f"Held-pool fetch returned none of {len(unique)} pool(s); "
            "treating as an outage, not as missing pools")
    return kept, missing
