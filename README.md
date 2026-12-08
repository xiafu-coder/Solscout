# SolScout — a grounded new-pool scout for Solana DEXes

SolScout is an autonomous agent that scans a **bounded, explicitly disclosed
window of the newest Solana DEX pools**, screens the most liquid top-N of them
against a transparent, user-editable ruleset, drops the obvious rug patterns,
and publishes a **brief in which every single figure is traceable to the exact
CoinGecko API call that produced it** — including a full appendix of every
request the run made. Across repeated runs it re-observes the pools it has
seen and reports **observed lifecycle changes** (liquidity drop, volume spike,
trader collapse, sell-side imbalance, disappearance) with honest wording.

Built for the **Long Tail hackathon** (CoinGecko API × Superteam, 1–15 December
2026), AI Agents track. Built from scratch during the hackathon window.

## What the discovery window really is (no overselling)

- **Discovery** = CoinGecko `megafilter` for Solana pools ≤ 24h old, newest
  first, **3 pages × 20 pools by default** (`--pages`). Pools below the
  fetched page depth are never seen by the agent — this is a design limit,
  disclosed in every brief, not hidden.
- **Deep screening** = after dedupe, pools are ranked by liquidity and only
  the **top-N most liquid** (default `--top 14`) get the per-pool API calls
  (token info, holders) and the full gate-by-gate evaluation. The rest are
  counted but not screened.
- Every brief prints the exact funnel: `pages fetched → raw pools → unique →
  deep-screened (liquidity cutoff) → NOT deep-screened`. Example from the
  real run of 2026-12-07: `3/3 pages → 60 raw → 60 unique → 14 deep-screened
  (cutoff $3.8k); 46 unique pools were NOT deep-screened`.
- Watch mode re-runs the scan on a loop; a later run can re-observe the pools
  it saw before (see **Pool lifecycle** below).

## Why grounded

Agentic crypto content usually fails at trust: you cannot tell a real number
from an invented one. SolScout takes the opposite design:

- **No free text without data.** The brief's narrative is assembled from
  structured check results; every value line ends with the endpoint that
  produced it.
- **Auditable runs.** Each run writes `reports/scout_run_<ts>.json` (seconds in
  the stamp, so re-runs never overwrite one another) with the complete call
  log (path, params, HTTP status, latency, timestamp). Run JSONs are
  gitignored locally; one **real de-identified sample** is committed at
  [`reports/audit-sample-deidentified.json`](reports/audit-sample-deidentified.json)
  (from the 2026-12-07 03:50 UTC run: 31 API calls, 14 pools screened, 9
  watchlist, 5 dropped — no secrets: the API key travels in a request header
  and is never logged; pool/token addresses are public onchain data).
- **Transparent rules.** Gates live in `solscout/ruleset.yml` in plain YAML —
  no black-box score. The brief prints the exact ruleset used and, for every
  dropped pool, the exact gate(s) it failed with its value vs. threshold.

## Quickstart

```bash
pip install -r requirements.txt
cp .env.example .env            # add your CoinGecko API key (Analyst plan:
                                # megafilter is an Analyst-exclusive endpoint)
python -m solscout.cli run      # one-shot scan → reports/brief-<ts>.md
```

Watch mode (continuous screening, e.g. every 30 minutes) and the lifecycle
inspector (offline, no API calls):

```bash
python -m solscout.cli watch --interval 1800
python -m solscout.cli lifecycle            # print pools under observation
```

Optional Telegram delivery: set `TG_BOT_TOKEN` and `TG_CHAT_ID` and add
`--telegram`. Long briefs are delivered in chunks; the last chunk carries a
compact **phone tail** — an explicit end-of-brief marker, the run reference,
the final watchlist / incomplete / dropped counts and the disclaimer — so the
series never ends on a truncated API-log line on a small screen.

Example runs:

- **Current state (2026-12-07 03:50 UTC):** 60 raw pools in the discovery
  window → 14 deep-screened → 9 watchlist, 0 incomplete, 5 dropped with exact
  reasons; 31 API calls in 10s. See
  [`reports/brief-2026-12-07-0350.md`](reports/brief-2026-12-07-0350.md).
- **Historical (2026-12-03):** 14 screened, 2 watchlist, 12 dropped. The saved
  briefs in `reports/` are **historical snapshots of the 2026-12-03 build**
  (kept on purpose, not deleted, and labeled with a banner inside each file):
  the classification logic has been hardened since — e.g. pools with
  unevaluable fail-level gates now land in INCOMPLETE instead of the
  watchlist, missing h1/h24 stats are data gaps rather than fake verdicts,
  and triggered info-level warnings are rendered as WARN. Do not compare them
  1:1 with current output.

## Screenshots — from the real run of 2026-12-08 00:22 UTC

The panels below are **vector illustrations of the real terminal output** of
that run (not raw screenshots); every figure comes from the committed brief
[`reports/brief-2026-12-08-0022.md`](reports/brief-2026-12-08-0022.md). PNG
derivatives (2×, crisper on some mobile renderers) are generated from the SVG
sources locally with one command: `pip install cairosvg && python
docs/screenshots/export_png.py` — the script covers both this set and the
historical 2026-12-03 files. The auto-regeneration CI workflow
(`.github/workflows/export-png-screenshots.yml`) is prepared but NOT
installed: the available integration token lacks the GitHub `workflows`
scope and can only write UTF-8 text, so the repo commits the SVG sources and
produces the binary `.png` files on demand instead of storing them.

**1. One command, live run** — 60 raw pools → 14 deep-screened → 3 watchlist /
11 dropped, with the full audit trail:

![SolScout live run — 2026-12-08](docs/screenshots/run-20261208/shot-run.svg)

**2. Watchlist card** — INU / SOL: every gate with its value, threshold and
the endpoint that produced it; triggered warnings now carry the visible
`WARN` marker (v0.4.2 renderer):

![Watchlist card — 2026-12-08](docs/screenshots/run-20261208/shot-watchlist.svg)

**3. Dropped pools + grounding appendix** — exact failure reasons, then the
complete API call log:

![Dropped table and grounding appendix — 2026-12-08](docs/screenshots/run-20261208/shot-grounding.svg)

## Historical screenshots — 2026-12-03 build

The 2026-12-03 illustrations are kept for the record. The classification
logic has been hardened since (strict INCOMPLETE classification, missing
stats treated as data gaps, visible WARN markers), so the older panels are
not directly comparable with current output. The saved briefs
[`reports/brief-2026-12-03-0214.md`](reports/brief-2026-12-03-0214.md) and
[`reports/brief-2026-12-03-0237.md`](reports/brief-2026-12-03-0237.md) belong
to the same historical build.

**Watchlist card (2026-12-03)** — *historical output before strict INCOMPLETE
classification: the FDV `n/a` entry shown here would no longer reach the
watchlist today; it lands in INCOMPLETE instead:*

![Watchlist card — 2026-12-03](docs/screenshots/shot-watchlist.svg)

<details>
<summary>More historical panels (2026-12-03)</summary>

![SolScout live run — 2026-12-03](docs/screenshots/shot-run.svg)

![Dropped table and grounding appendix — 2026-12-03](docs/screenshots/shot-grounding.svg)

</details>

## Demo video (≤ 3 minutes) and script

- X (tweet with attached video): <https://x.com/____126eht/status/2128850063485231570>
- Google Drive (permanent): <https://drive.google.com/file/d/1uNgvKcQXTUtlXNQOQj6gR6cJ_ZZXvYp-/view?usp=sharing>

The video follows the agent's actual workflow:

1. **Bounded discovery** — `python -m solscout.cli run` prints the funnel
   (pages fetched → raw → unique → deep-screened with the liquidity cutoff).
2. **Top-N selection** — why only the most liquid 14 get the deep dive.
3. **Gate-by-gate evidence** — a watchlist card: every fail-level gate with
   its value, threshold and the CoinGecko endpoint behind it.
4. **Three-way classification** — WATCHLIST vs INCOMPLETE (no gate failed,
   gate data missing → not verified) vs DROPPED with exact reasons.
5. **Audit trail** — the grounding appendix: every API call with path, params,
   status, latency, timestamp; the run JSON on disk.
6. **Lifecycle across runs** — `python -m solscout.cli lifecycle`; a later
   watch run re-observes a pool and reports an observed change (e.g. liquidity
   drop at the 1h checkpoint) with honest wording.

Autonomous daily runs are real: the repo's git history carries
"autonomous run" commits (see `reports/`), pushed by a scheduled job.

## How CoinGecko API is used

| Endpoint | Role in the agent |
| --- | --- |
| `GET /onchain/pools/megafilter` | Discovery of new pools: `networks=solana`, `pool_created_hour_max=24`, `sort=pool_created_at_desc`, `include=base_token,quote_token,dex,network`. This **Analyst-plan** endpoint is the backbone — it supplies liquidity, FDV, volume and per-window transaction stats used by most gates. Without an Analyst key this discovery path is not available (the other onchain endpoints have cheaper plans). |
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

**7 fail-level gates** — a pool is dropped when any fails, and each gate needs
data (an unevaluable gate sends the pool to INCOMPLETE, never to the watchlist):
pool age, liquidity ≥ $10k, legit quote token (SOL/USDC/USDT), ≥10 unique
traders in 1h, ≥20 transactions in 1h, two-sided trading over 24h, FDV-to-
liquidity sanity. The names are pinned in code (`checks.FAIL_GATE_NAMES`) and
printed in every brief, so the count cannot drift between documents.

On top of the gates: **4 info-level thresholds** (two buy/sell-balance knobs,
24h turnover wash-trade hint, top-10 holder share) that never reject — they
only annotate, and triggered ones render as **WARN** — and **2 informational
notes** (social links, CoinGecko coin mapping). Historical materials saying
"13 gates" or "12 parameters" predate this unification and are labeled as such.

**Classification is three-way, not two-way.** A pool reaches the watchlist
only when *every* fail-level gate had data and passed. If a fail-level gate
could not be evaluated (e.g. CoinGecko returns `fdv_usd: null` for a
brand-new token, liquidity is unreported, or the API returned no h1/h24
transaction stats at all), the pool goes to a separate **INCOMPLETE** section
of the brief: it failed nothing, but it is *not* presented as verified. Only
pools with a complete set of passing gates count as cleared.

Edit `solscout/ruleset.yml` to fit your own risk appetite — the brief prints
the ruleset actually used, so reports are never ambiguous about thresholds.

## Pool lifecycle — re-observations across runs

Watch mode re-observes pools it has seen before and turns repeated
observations into explicit, honestly-worded signals:

- **What is tracked:** WATCHLIST and INCOMPLETE pools, keyed by pool id.
  Each run appends one observation per pool (liquidity, 24h volume, buys/
  sells, 1h traders, pool age) to a bounded history (last 12) in
  `reports/lifecycle.json` — a runtime file, gitignored. Every record keeps
  provenance: first-seen/last-seen timestamps and run ids.
- **When signals fire:** at checkpoints **1h / 6h / 24h** after the pool was
  first observed (each fires at most once per pool). A checkpoint compares the
  first observation against the latest one: liquidity drop (−50%+), volume
  spike (5×+), trader activity collapse (<25% of the first observation),
  sell-side imbalance (buys/sells < 0.15).
- **Observed change, not a prediction.** A signal means two scan snapshots of
  the same pool differed — no causal claims, no trading advice.
- **Absence is reported honestly:** a pool missing from a later scan is
  reported once per disappearance episode with *all* plausible causes (aged
  out of the discovery window, pushed below the scanned page depth, or
  delisted) — page-bounded discovery cannot tell them apart. A pool older
  than the 24h window is marked aged-out *by design*, which is not a
  disappearance signal. And an aborted run never updates the state, so an API
  outage can never masquerade as a pool vanishing.

```bash
python -m solscout.cli lifecycle   # inspect the current state (no API calls)
```

## Design notes & limitations

- Honeypot checking (`no_honeypot` on megafilter) is **not supported for
  Solana** by the CoinGecko API; SolScout relies on behavioural proxies instead
  (two-sided trading, turnover, holder concentration) and says so honestly in
  its output.
- Discovery is page-bounded (see the top of this README): pools below the
  fetched depth, or pushed below it between runs, are indistinguishable from
  delisted ones — the lifecycle report words this honestly instead of
  claiming a pool "disappeared".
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
- The `megafilter` endpoint requires the **Analyst plan**; the runner uses a
  provided Analyst key. Nothing in the agent requires paid infrastructure
  beyond that key.

## Roadmap

- Trade-level anomaly evidence via the trades endpoint (sniper-wallet patterns).
- `--deep` mode for the watchlist top-N with pool OHLCV history.
- Per-user ruleset profiles and Telegram push of new watchlist entries.

## Disclaimer

Automated screening output, not financial advice. New pools are extremely high
risk by definition; the watchlist means "cleared these gates with full data",
nothing more — INCOMPLETE pools did not even get that far, and lifecycle
signals are observed changes, not predictions.

## Tests

```bash
python -m unittest discover -s tests -v
```

The suite is fully offline (51 tests): it exercises the rule engine on
synthetic pools (including the `included`-map shapes), the three-way
classification, the unknown-vs-zero distinction for h1/h24 stats, retry
behavior on mocked 429/5xx responses, network-level degradation of auxiliary
endpoints, WARN rendering in the brief, audit-trail filename uniqueness, the
honest discovery counters and gate terminology, the lifecycle monitor
(checkpoint signals, one-shot-per-episode absence reporting, aged-out
wording, state round-trips), and the Telegram phone-tail delivery (chunk
glue-vs-own-message, 4096-char cap, unchanged no-tail behavior). Pool
fixtures are anchored to the test clock, so the suite cannot time-bomb when
the calendar moves.

## License

MIT
