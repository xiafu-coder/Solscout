# Changelog

All notable changes. Dates are UTC. Honesty-first reporting: only changes
that actually landed and passed the offline suite are listed, and every
claim links to a reproducible artifact.

## 0.4.1 — 2026-12-07 — phone tail for the Telegram delivery

- **The Telegram series now ends properly on a phone.** Long briefs are
  chunked at 4000 chars; the last chunk used to end mid-way through the
  grounding appendix (a truncated API-log line, with the counts scrolled far
  above). `brief.phone_tail()` renders a compact mobile footer — an explicit
  end-of-brief marker, run id + finished time, the FINAL watchlist /
  incomplete / dropped counts, and the disclaimer — and `telegram.send_brief`
  glues it to the last chunk whole (its own final message when it does not
  fit under the 4096-char Telegram cap; never split across messages).
- Wiring: `python -m solscout.cli run --telegram` / `watch --telegram` pass
  `tail=phone_tail(result)` automatically; behavior without the tail
  argument is unchanged (regression-tested).
- Tests: 43 → 51, all offline (no network, no keys, no bot token):
  tail content/compactness/missing-run-id, glue-vs-own-message chunking,
  4096 limit, unchanged no-tail behavior, empty body, unconfigured no-send.

## 0.4.0 — 2026-12-07 — honest scope, lifecycle monitoring, unified gate count

Engineering upgrade per the 2026-12-07 contest-quality spec. No product
pivot: still a grounded, read-only new-pool scout (no trading, no wallets).

- **Discovery scope disclosed (was oversold before).** The old README claimed
  the agent "watches every new Solana DEX pool"; in reality discovery is a
  bounded megafilter window (3 pages × 20 pools, newest first) and deep
  screening covers only the most liquid top-14. The README now states this on
  the first line, and every brief prints the exact funnel: pages fetched →
  raw pools → unique → deep-screened (liquidity cutoff) → NOT deep-screened.
  Real-run example committed: `reports/brief-2026-12-07-0350.md`
  (3/3 pages → 60 raw → 60 unique → 14 deep-screened, cutoff $3.8k, 46 not
  screened). The megafilter page count is tracked by the client
  (`pages_fetched_last`) and reported even when discovery stops early.
- **Gate-count terminology unified (was 13 vs 12 vs 7+4 across documents).**
  One canonical number now: **7 fail-level gates**, pinned in code as
  `checks.FAIL_GATE_NAMES` and printed in every brief, plus 4 info-level
  thresholds and 2 informational notes. Historical materials saying "13
  gates" / "12 parameters" are labeled as historical (banners added to the
  2026-12-03 briefs; SVG illustrations kept as-is with captions).
- **Pool lifecycle monitoring (new, `solscout/lifecycle.py`).** WATCHLIST and
  INCOMPLETE pools are re-observed across watch runs into a bounded history
  (`reports/lifecycle.json`, gitignored, provenance fields kept). Signals
  fire at 1h/6h/24h checkpoints (once per pool each): liquidity drop (−50%+),
  volume spike (5×+), trader collapse (<25%), sell-side imbalance
  (buys/sells < 0.15). Absence is reported once per disappearance episode
  with all plausible causes (aged out / below page depth / delisted);
  pools older than the window are marked aged-out *by design*; aborted runs
  never update the state. All signals are phrased as observed changes — not
  predictions, not trading advice. New CLI: `python -m solscout.cli lifecycle`.
- **PNG export path for the three SVG illustrations** (2× scale):
  `docs/screenshots/export_png.py` converts SVG → PNG locally (repairing the
  one unclosed `<text>` spacer per file in memory — the historical files are
  never modified). SVGs remain the committed source and are embedded directly
  in the README. The auto-regeneration CI workflow
  (`.github/workflows/export-png-screenshots.yml`) is prepared but NOT
  installed: the available integration token lacks the GitHub `workflows`
  scope, so PNG files are generated on demand instead of being committed.
  The watchlist illustration carries the required caption: *historical
  2026-12-03 output — before strict INCOMPLETE classification*.
- **Real de-identified audit JSON sample attached**
  (`reports/audit-sample-deidentified.json`, from the 2026-12-07 03:50 UTC
  run — 31 API calls, 14 pools, 9 watchlist / 5 dropped; secrets checked:
  the key travels in a header and is never logged). Run JSONs remain
  gitignored locally; a current-state brief is committed next to it.
- **Demo links + 3-minute script** added to the README (X tweet + permanent
  Google Drive), following the real workflow: bounded discovery → top-N →
  gate-by-gate evidence → three-way classification → audit trail → lifecycle.
