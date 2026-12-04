# SolScout — Long Tail hackathon submission draft (AI Agents track)

Deadline: 2026-12-15 23:59 UTC (submit via https://superteam.fun/earn/hackathon/long-tail)

## Project
- Name: SolScout
- One-liner: An autonomous new-pool scout for Solana DEXes — screens the
  newest pools against a transparent 12-parameter ruleset and publishes a
  daily brief where every figure is traceable to the exact CoinGecko API call
  that produced it.

## Links for the form
- Repo: https://github.com/xiafu-coder/Solscout
- Demo video (tweet with attached video): https://x.com/____126eht/status/2128850063485231570
- Demo video (Google Drive, permanent): https://drive.google.com/file/d/1uNgvKcQXTUtlXNQOQj6gR6cJ_ZZXvYp-/view?usp=sharing
- Example daily brief: reports/ in repo (auto-generated, "autonomous run" commits)

## Description (form field)
SolScout acts on its own: every day it pulls the newest Solana DEX pools from
CoinGecko/GeckoTerminal, screens them against a transparent, editable ruleset
(liquidity, volume, age, honeypot-style sanity checks — 12 rules, each
fail/info with a reason), and publishes a daily brief in which every number
carries the endpoint that produced it, with a full API-call appendix. No
trading, no user funds. Lens fit: "does it act reliably on its own, and are
its answers grounded in data?" — yes: autonomous cron runs (commits dated
Dec 3+ prove build-window activity), grounded answers via full call log.

## Checklist before submit
- [ ] Repo pushed (done: 3 commits + daily briefs)
- [ ] Demo video permanent host (done: tweet + Drive)
- [ ] Submission form fields filled, Submitted button confirmed
- [ ] (optional, до 12.12 23:59 UTC) Analyst API access form — ключ придёт на
      email аккаунта, в чат не посылать
