# SolScout — Long Tail hackathon submission draft (AI Agents track)

Deadline: 2026-12-15 23:59 UTC (submit via https://superteam.fun/earn/hackathon/long-tail)

## Project
- Name: SolScout
- One-liner: An autonomous new-pool scout for Solana DEXes — scans a bounded,
  disclosed window of the newest pools, deep-screens the most liquid top-N
  against a transparent ruleset (7 fail-level gates + info signals), and
  publishes a brief where every figure is traceable to the exact CoinGecko
  API call that produced it.

## Links for the form
- Repo: https://github.com/xiafu-coder/Solscout
- Demo video (tweet with attached video): https://x.com/____126eht/status/2128850063485231570
- Demo video (Google Drive, permanent): https://drive.google.com/file/d/1uNgvKcQXTUtlXNQOQj6gR6cJ_ZZXvYp-/view?usp=sharing
- Example daily brief: reports/ in repo (auto-generated, "autonomous run" commits)

## Description (form field)
SolScout acts on its own: every day it scans a bounded window of the newest
Solana DEX pools from CoinGecko/GeckoTerminal, deep-screens the most liquid
top-N against a transparent, editable ruleset (7 fail-level gates — liquidity,
age, quote token, traders, two-sided trading, FDV sanity — each fail/info with
a reason), re-observes pools across runs and reports observed lifecycle
changes (liquidity drop, volume spike, disappearance) with honest wording,
and publishes a brief in which every number carries the endpoint that produced
it, with a full API-call appendix. No trading, no user funds. Lens fit: "does
it act reliably on its own, and are its answers grounded in data?" — yes:
autonomous cron runs (commits dated Dec 3+ prove build-window activity),
grounded answers via full call log.

## Checklist before submit
- [ ] Repo pushed (done: 3 commits + daily briefs)
- [ ] Demo video permanent host (done: tweet + Drive)
- [ ] Submission form fields filled, Submitted button confirmed
- [ ] (optional, до 12.12 23:59 UTC) Analyst API access form — ключ придёт на
      email аккаунта, в чат не посылать
