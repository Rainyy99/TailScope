# TailScope

**TailScope doesn't just score the long tail — it trades its own verdicts, in the open, and sells the verdicts to other agents.**

A living verdict engine for Solana long-tail tokens, built on CoinGecko / GeckoTerminal data.
Entry for the CoinGecko × Superteam **Long Tail** hackathon — track: **AI Agents with CoinGecko Data**.

- **Live demo:** https://rainyy99.github.io/TailScope/
- **Verdict API (static JSON, free):** [`api/index.json`](api/index.json) · docs in [`api/README.md`](api/README.md)

## The problem

Solana's long tail is flooded with manufactured signal: wash volume, counter-driven
"demand", and hype that evaporates in minutes. The raw data to tell real demand from
fake is public — almost nobody assembles it into a judgment, stakes anything on that
judgment, and publishes the outcome.

## What TailScope does

Three layers on one verdict engine:

1. **The verdict engine.** New and trending Solana pools from the GeckoTerminal API
   are scored with an operator's screening doctrine: demand proof on-chain (unique
   traders, volume per unique trader, buyer/seller balance, cross-window
   consistency), liquidity depth, and momentum sanity — minus explicit red-flag
   penalties (wash signature, single-trader pools, sell pressure, infant pumps,
   no liquidity). Output: a Demand Score 0–100 with human-readable reasons.

2. **Verdicts are alive.** Every verdict is born argued from both sides — bull
   evidence next to the strongest bear case, computed from the same inputs. It then
   decays (fresh → aging → stale → dead) and must be re-earned from fresh data.
   When a token collapses on evidence, its verdict doesn't disappear: it moves to
   the **autopsy feed** with what the signals said at the time.

3. **An agent that trades its own verdicts — on paper, in public.** The agent opens
   a paper position only on a STRONG verdict with zero red flags, and closes on
   verdict decay, new red flags, take-profit (+50%), or stop-loss (−30%). Every
   decision and outcome is in a public, append-only ledger. Real execution is never
   custodial: each token page carries an *Execute on Jupiter* deep link that the
   user signs in their own wallet. The agent never holds keys or funds.

The **Verdict API** serves every verdict, history, the agent's track record, and
the autopsy feed as static JSON (`api/`) — judgment-as-a-service that other agents
can consume today, free during judging. Paid access via x402 is a roadmap item,
deliberately not a paywall in front of judges.

## Data & freshness

- Source: GeckoTerminal public API (CoinGecko), no key required —
  `networks/solana/new_pools` + `trending_pools`.
- A scheduled cycle re-fetches, re-scores, lets the agent act, re-derives the
  autopsy feed, and re-exports the API. Every payload carries its snapshot
  timestamp; the site shows data age honestly and recomputes decay in the browser.

## Repository layout

| Path | What |
|---|---|
| `index.html`, `assets/` | The demo site (screener, two-sided verdict view, track record, autopsy) |
| `api/` | The static Verdict API export |
| `tailscope/` | Python (stdlib-only): `fetch` · `models` · `scoring` · `api` · `agent` · `autopsy` · `export_api` |
| `tests/` | 110 tests — scoring, API, site rendering (incl. XSS fixtures), agent accounting, autopsy rules |
| `data/` | Append-only evidence: raw API caches, verdict snapshots, the agent ledger |
| `AUDIT-unit*.md` | Per-unit bug audits — every unit passed its own audit before it counted as done |
| `IDEA.md` | The original locked design brief |

## Run it locally

```bash
python3 -m tailscope.run        # fetch + score (writes data/verdicts/)
python3 -m tailscope.agent      # paper-trading agent over all snapshots
python3 -m tailscope.autopsy    # derive the autopsy feed from history
python3 -m tailscope.export_api # export site/api/
python3 -m unittest discover -s tests   # 110 tests
cd site && python3 -m http.server 8000  # or serve the repo root the same way
```

## Honest limits

- Holder concentration and dev-wallet behaviour are **not** scored yet — they need
  enrichment beyond the free public endpoints; every verdict's bear case says so.
- Paper trading is by design (the hackathon's AI Agents track accepts paper
  execution on live data); prices are real GeckoTerminal pool prices, decisions
  use only the data available at each snapshot — no look-ahead.
- The autopsy feed only lists deaths our own records witnessed. Tokens that merely
  rotate out of the new/trending lists are *unknown*, never declared dead.

## License

MIT
