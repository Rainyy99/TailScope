# TailScope Verdict API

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
