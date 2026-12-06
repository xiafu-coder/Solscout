# SolScout — a grounded new-pool scout for Solana DEXes

SolScout is an autonomous agent that watches every new Solana DEX pool, screens
each one against a transparent, user-editable ruleset, drops the obvious rug
patterns, and publishes a **daily brief in which every single figure is
traceable to the exact CoinGecko API call that produced it** — including a full
appendix of every request the run made.

Built for the **Long Tail hackathon** (CoinGecko API × Superteam, 1–15 December
2026), AI Agents track. Built from scratch during the hackathon window.

## Why grounded

Agentic crypto content usually fails at trust: you cannot tell a real number
from an invented one. SolScout takes the opposite design:

- **No free text without data.** The brief's narrative is assembled from
  structured check results; every value line ends with the endpoint that
  produced it.
- **Auditable runs.** Each run writes `reports/scout_run_<ts>.json` (seconds in
  the stamp, so re-runs never overwrite one another) with the complete call
  log (path, params, HTTP status, latency, timestamp). Re-run the same
  parameters and compare.
- **Transparent rules.** Gates live in `solscout/ruleset.yml` in plain YAML —
  no black-box score. The brief prints the exact ruleset used and, for every
  dropped pool, the exact gate(s) it failed with its value vs. threshold.

## Quickstart

```bash
pip install -r requirements.txt
cp .env.example .env            # add your CoinGecko API key
python -m solscout.cli run      # one-shot scan → reports/brief-<ts>.md
```

Watch mode (continuous screening, e.g. every 30 minutes):

```bash
python -m solscout.cli watch --interval 1800
```

Optional Telegram delivery: set `TG_BOT_TOKEN` and `TG_CHAT_ID` and add
`--telegram`.

Example run (2026-12-03 02:37 UTC): 14 newest Solana pools screened in 10.6
seconds with 31 API calls → 2 watchlist pools, 12 dropped with exact reasons.
See [`reports/brief-2026-12-03-0237.md`](reports/brief-2026-12-03-0237.md) for
the real generated brief. The saved briefs in `reports/` are **historical
snapshots of the 2026-12-03 build** (kept on purpose, not deleted): the
classification logic has been hardened since — e.g. pools with unevaluable
fail-level gates now land in INCOMPLETE instead of the watchlist, missing
h1/h24 stats are data gaps rather than fake verdicts, and triggered
info-level warnings are rendered as WARN. Do not compare them 1:1 with
current output.

## Screenshots — from the real run of 2026-12-03

**1. One command, live run** — discovery, screening, watchlist/dropped counts, full audit trail:

![SolScout live run](docs/screenshots/shot-run.svg)

**2. Watchlist card** — every gate with its value, threshold and the endpoint that produced it:

![Watchlist card](docs/screenshots/shot-watchlist.svg)

**3. Dropped pools + grounding appendix** — exact failure reasons, then the complete call log:

![Dropped table and grounding appendix](docs/screenshots/shot-grounding.svg)

## How CoinGecko API is used

| Endpoint | Role in the agent |
| --- | --- |
| `GET /onchain/pools/megafilter` | Discovery of new pools: `networks=solana`, `pool_created_hour_max=24`, `sort=pool_created_at_desc`, `include=base_token,quote_token,dex,network`. This Analyst-plan endpoint is the backbone — it supplies liquidity, FDV, volume and per-window transaction stats used by most gates. |
| `GET /onchain/networks/solana/tokens/{addr}/info` | Token profile and social presence (websites, twitter, discord) — an info-level trust signal. |
| `GET /onchain/networks/solana/tokens/{addr}/top_holders` | Holder concentration (top-10 share of supply) — info-level rug-risk signal when indexed. |
| `GET /onchain/networks/solana/pools/{addr}/trades` | Trade-level evidence for the planned `--deep` mode (roadmap); **not called by the default scan**. |

Every response is parsed into typed checks; nothing is eyeballed. CoinGecko
data is the core of the product: without it there is no discovery, no screening
and no brief.

Attribution: briefs carry an attribution line to CoinGecko API & GeckoTerminal.

## How Solana is used

Everything the agent screens is Solana onchain activity:

- Pools on Solana DEXes (PumpSwap, Raydium, Meteora, Orca and others) discovered
  via the CoinGecko onchain network `solana`.
- Token mint addresses are native Solana addresses; the brief links each pool to
  its GeckoTerminal page (`geckoterminal.com/solana/pools/<address>`).
- Transaction and trader statistics (buys/sells/unique traders per 5m→24h
  windows) come from Solana DEX trade events.

## The ruleset (transparent by design)

Fail-level gates (a pool is dropped when any fails): pool age, liquidity ≥
$10k, legit quote token (SOL/USDC/USDT), ≥10 unique traders in 1h, ≥20
transactions in 1h, two-sided trading over 24h, FDV-to-liquidity sanity.

**Classification is three-way, not two-way.** A pool reaches the watchlist
only when *every* fail-level gate had data and passed. If a fail-level gate
could not be evaluated (e.g. CoinGecko returns `fdv_usd: null` for a
brand-new token, liquidity is unreported, or the API returned no h1/h24
transaction stats at all), the pool goes to a separate **INCOMPLETE** section
of the brief: it failed nothing, but it is *not* presented as verified. Only
pools with a complete set of passing gates count as cleared.

Info-level notes (never reject, only annotate): buy/sell balance, 24h
turnover (wash-trading hint), top-10 holder share, social links, CoinGecko
coin mapping. Info notes that actually trigger (e.g. abnormal buy/sell ratio)
are rendered as **WARN** in the brief — a warning the engine found is never
hidden from the reader.

Edit `solscout/ruleset.yml` to fit your own risk appetite — the brief prints
the ruleset actually used, so reports are never ambiguous about thresholds.

## Design notes & limitations

- Honeypot checking (`no_honeypot` on megafilter) is **not supported for
  Solana** by the CoinGecko API; SolScout relies on behavioural proxies instead
  (two-sided trading, turnover, holder concentration) and says so honestly in
  its output.
- Very new tokens may have unverified FDV (`null`) and not-yet-indexed holders;
  SolScout reports these as `n/a` and classifies the pool as INCOMPLETE rather
  than guessing or letting it pass unverified. The same unknown-vs-zero rule
  applies to transaction stats: "API returned nothing" is never rendered as
  "0 buys / 0 sells".
- Transient API failures (HTTP 429/5xx) are retried with backoff (2 retries,
  logged as `retry-N` in the appendix). If an auxiliary endpoint still fails,
  the check says "unavailable (HTTP <status>)"; a timeout / connection error
  (no HTTP response at all) degrades the auxiliary endpoint to "unavailable
  (network error)" instead of crashing the scan loop — the run keeps its
  result and marks the gap. Discovery (`megafilter`) failures abort the run
  loudly instead of producing an empty brief.

## Roadmap

- Trade-level anomaly evidence via the trades endpoint (sniper-wallet patterns).
- `--deep` mode for the watchlist top-N with pool OHLCV history.
- Per-user ruleset profiles and Telegram push of new watchlist entries.

## Disclaimer

Automated screening output, not financial advice. New pools are extremely high
risk by definition; the watchlist means "cleared these gates with full data",
nothing more — INCOMPLETE pools did not even get that far.

## Tests

```bash
python -m unittest discover -s tests -v
```

The suite is fully offline (27 tests): it exercises the rule engine on
synthetic pools (including the `included`-map shapes), the three-way
classification, the unknown-vs-zero distinction for h1/h24 stats, retry
behavior on mocked 429/5xx responses, network-level degradation of auxiliary
endpoints, WARN rendering in the brief, and audit-trail filename uniqueness.

## License

MIT
