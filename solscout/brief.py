"""Markdown brief generator. Every number in the output carries the endpoint
that produced it; the appendix lists every API call made during the run."""

from __future__ import annotations

from typing import Iterable

from .checks import FAIL_GATE_NAMES, included_attrs
from .scout import RunResult, ScreenedPool


ATTRIBUTION = (
    "Data: CoinGecko API (https://www.coingecko.com/en/api) & GeckoTerminal. "
    "Figures as retrieved at the timestamps in the appendix."
)


def _usd(v) -> str:
    try:
        v = float(v)
    except (TypeError, ValueError):
        return "n/a"
    if v >= 1_000_000:
        return f"${v/1_000_000:,.2f}M"
    if v >= 1_000:
        return f"${v/1_000:,.1f}k"
    return f"${v:,.2f}"


def _pool_meta(s: ScreenedPool) -> str:
    a = s.pool.get("attributes", {})
    rel = s.pool.get("relationships", {})
    base_sym = (
        included_attrs(s.included, rel.get("base_token", {}).get("data", {}).get("id", "")).get(
            "symbol"
        )
        or s.label.split(" / ")[0]
    )
    dex = (
        included_attrs(s.included, rel.get("dex", {}).get("data", {}).get("id", "")).get(
            "name", "unknown dex"
        )
    )
    return base_sym, dex, a


def render_brief(result: RunResult) -> str:
    out: list = []
    rules = result.rules
    n_screen = len(result.screened)
    n_watch = len(result.watchlist)
    n_incomplete = len(result.incomplete)
    n_drop = len(result.dropped)
    # Info-level thresholds (never reject): the warn_* knobs + holder share.
    n_info_thresholds = len([k for k in rules if k.startswith("warn_")]) + (
        1 if "max_top10_holders_pct" in rules else 0
    )

    out.append("# SolScout daily brief — Solana new pools")
    out.append("")
    out.append(
        f"*Run {result.started_at} → {result.finished_at}"
        + (f" · `{result.run_id}`" if getattr(result, "run_id", "") else "")
        + ".*"
    )
    out.append("")
    out.append(
        f"**Discovery scope (bounded, disclosed):** megafilter — Solana pools ≤ "
        f"{rules['max_pool_age_hours']}h old, newest first, "
        f"{result.pages_fetched}/{result.pages_requested} page(s) fetched → "
        f"**{result.raw_pools}** raw pools → **{result.unique_pools}** unique after dedupe → "
        f"**{result.deep_screened}** deep-screened by liquidity (cutoff {_usd(result.cutoff_liquidity)}); "
        f"**{result.not_screened}** unique pools were NOT deep-screened this run. "
        f"Pools below the fetched page depth were never seen."
    )
    out.append("")
    out.append(
        f"**Ruleset:** {len(FAIL_GATE_NAMES)} fail-level gates (each needs data AND must pass; "
        f"names: {', '.join(FAIL_GATE_NAMES)}) + {n_info_thresholds} info-level thresholds "
        f"+ 2 informational notes that can never reject a pool. Full YAML below."
    )
    out.append("")
    out.append(
        f"**Result:** {n_screen} deep-screened — **{n_watch}** WATCHLIST (cleared every gate with "
        f"full data), **{n_incomplete}** INCOMPLETE (no gate failed, but some gate data was "
        f"missing), **{n_drop}** DROPPED. "
        f"Every figure below links to its CoinGecko endpoint (appendix)."
    )
    out.append("")
    out.append("_Not financial advice. Automated screening output._")
    out.append("")
    out.append(f"{ATTRIBUTION}")
    out.append("")

    # --- watchlist ----------------------------------------------------------
    out.append("## Watchlist — pools that cleared every gate")
    out.append("")
    if not result.watchlist:
        out.append("_No pool cleared all fail-level gates in this window._")
        out.append("")
    for rank, s in enumerate(result.watchlist, 1):
        base_sym, dex, a = _pool_meta(s)
        vol24 = a.get("volume_usd", {}).get("h24")
        tx24 = a.get("transactions", {}).get("h24", {})
        fdv = a.get("fdv_usd")
        out.append(
            f"### {rank}. {s.label} — {dex}, liquidity {_usd(s.liquidity)}"
        )
        out.append("")
        out.append(f"Pool address: `{a.get('address')}` · [GeckoTerminal]({s.gecko_link})")
        out.append("")
        out.append("| Metric | Value | Source endpoint |")
        out.append("| --- | --- | --- |")
        out.append(f"| 24h volume | {_usd(vol24)} | megafilter `volume_usd.h24` |")
        out.append(
            f"| 24h trades | {tx24.get('buys', 0)} buys / {tx24.get('sells', 0)} sells "
            f"| megafilter `transactions.h24` |"
        )
        out.append(f"| FDV | {_usd(fdv)} | megafilter `fdv_usd` |")
        out.append("")
        out.append("**Why it passed (all gates):**")
        out.append("")
        for c in s.checks:
            if c.level == "fail":
                out.append(f"- `{c.name}`: **{c.mark}** — value {c.value} (gate {c.threshold}) · _{c.evidence}_")
        # Audit fix: info-level checks must never be hidden. Previously only
        # n/a notes were rendered — an info check that TRIGGERED (passed=False,
        # e.g. abnormal buy/sell ratio, extreme turnover, holder concentration)
        # stayed invisible, so the brief could advertise a pool while hiding
        # the very warning the engine had found. Render all three groups.
        info_notes = [c for c in s.notes if c.level == "info"]
        warnings = [c for c in info_notes if c.passed is False]
        unknowns = [c for c in info_notes if c.passed is None]
        positives = [c for c in info_notes if c.passed is True]
        if warnings:
            out.append("**Notes — warnings triggered (informational, not gates):**")
            out.append("")
            for c in warnings:
                out.append(f"- `{c.name}`: **WARN** — {c.value} · _{c.evidence}_")
            out.append("")
        if unknowns:
            out.append("**Notes — data gaps (no verdict possible):**")
            out.append("")
            for c in unknowns:
                out.append(f"- `{c.name}`: {c.value} · _{c.evidence}_")
            out.append("")
        if positives:
            out.append("**Notes — positive signals:**")
            out.append("")
            for c in positives:
                out.append(f"- `{c.name}`: {c.value} · _{c.evidence}_")
            out.append("")
        out.append("")

    # --- incomplete -----------------------------------------------------------
    out.append("## Incomplete — no gate failed, but gate data was missing")
    out.append("")
    if not result.incomplete:
        out.append("_Every screened pool had full data for all fail-level gates._")
        out.append("")
    else:
        out.append(
            "_These pools failed nothing, but at least one fail-level gate could not be "
            "evaluated (the API returned no value). They are NOT verified — treat as "
            "unknown, not as pass._"
        )
        out.append("")
        for rank, s in enumerate(result.incomplete, 1):
            base_sym, dex, a = _pool_meta(s)
            out.append(
                f"### {rank}. {s.label} — {dex}, liquidity {_usd(s.liquidity)} — INCOMPLETE"
            )
            out.append("")
            out.append(f"Pool address: `{a.get('address')}` · [GeckoTerminal]({s.gecko_link})")
            out.append("")
            out.append("Missing gate data: " + ", ".join(f"`{g}`" for g in s.gaps))
            out.append("")

    # --- dropped --------------------------------------------------------------
    out.append("## Dropped by the ruleset — and exactly why")
    out.append("")
    out.append("| Pool | Liquidity | Failed gate(s) | Value vs threshold |")
    out.append("| --- | --- | --- | --- |")
    for s in result.dropped:
        reasons = "; ".join(
            f"{c.name}: {c.value} vs {c.threshold}" for c in s.hard_fails
        )
        out.append(
            f"| {s.label} | {_usd(s.liquidity)} | "
            f"{', '.join(c.name for c in s.hard_fails)} | {reasons} |"
        )
    out.append("")

    # --- lifecycle -----------------------------------------------------------
    out.append("## Pool lifecycle — observed changes across runs")
    out.append("")
    out.append(
        "*The watch loop re-observes pools it has seen before (state: "
        "`reports/lifecycle.json`, a runtime file, gitignored). A signal means two scan "
        "snapshots of the same pool differed — an observed change, NOT a prediction, "
        "NOT trading advice. Checkpoints: 1h / 6h / 24h after first observation; each "
        "fires at most once per pool. Signals: liquidity drop, volume spike, trader "
        "activity collapse, sell-side imbalance, not-seen, aged-out.*"
    )
    out.append("")
    sigs = getattr(result, "lifecycle_signals", []) or []
    if sigs:
        for s in sigs:
            cp = f" at the {s['checkpoint']} checkpoint" if s.get("checkpoint") else " (latest scan)"
            out.append(
                f"- `{s['kind']}`{cp} — **{s['label']}**: {s['detail']} · "
                f"first seen {s['first_seen_at']}, last seen {s['last_seen_at']}"
            )
        out.append("")
    else:
        out.append(
            "_No lifecycle signals this run. Signals require a pool to be re-observed "
            "after a checkpoint (1h / 6h / 24h) has passed since its first observation._"
        )
        out.append("")

    # --- ruleset ---------------------------------------------------------------
    out.append("## Ruleset used (transparent, editable in `solscout/ruleset.yml`)")
    out.append("")
    out.append("```yaml")
    for k, v in rules.items():
        out.append(f"{k}: {v}")
    out.append("```")
    out.append("")

    # --- grounding appendix ------------------------------------------------------
    out.append("## Grounding appendix — every API call this run made")
    out.append("")
    out.append(
        "The brief above is reproducible: re-run with the same parameters and "
        "compare against this call log. Nothing in the text comes from outside "
        "these responses."
    )
    out.append("")
    for rec in result.api_call_lines:
        out.append(f"- {rec}")
    out.append("")
    return "\n".join(out)


def phone_tail(result: RunResult) -> str:
    """Compact mobile footer for the Telegram delivery of the brief.

    Telegram splits the brief into ~4000-char chunks; the last chunk a phone
    reader sees usually ends mid-way through the grounding appendix — a
    truncated call log line, with the counts scrolled far above. The tail
    closes the message series: end marker, run reference, the FINAL counts,
    the disclaimer. Plain text, no tables; it is glued to the last chunk
    whole (never split) by telegram.send_brief.
    """
    run = getattr(result, "run_id", "") or ""
    head = f"Run {run} · finished {result.finished_at}" if run else (
        f"Finished {result.finished_at}"
    )
    lines = [
        "――― end of brief ―――",
        head,
        (
            f"Final counts: watchlist {len(result.watchlist)} · "
            f"incomplete {len(result.incomplete)} · dropped {len(result.dropped)}"
        ),
        "Observed changes, not predictions. Not financial advice.",
        "Full brief (tables, ruleset, grounding appendix): reports/ in the repo.",
    ]
    return "\n".join(lines)
