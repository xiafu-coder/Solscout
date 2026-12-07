"""Pool lifecycle monitoring: re-observations of the same pool across runs.

The scanner discovers a bounded window of the newest Solana pools
(megafilter, age <= 24h, newest first) and deep-screens the most liquid
top-N each run. This module remembers what was observed before and turns
repeated observations into explicit, honestly-worded signals:

- Liquidity drop / volume spike / trader collapse / sell-side imbalance
  are reported as OBSERVED CHANGES between two scan snapshots of the same
  pool. No causal claims: the numbers changed, that is all we know.
- Checkpoints (1h / 6h / 24h after the pool was FIRST observed) decide
  when a comparison is made, so run-to-run noise minutes apart cannot
  fire a signal. Each checkpoint fires at most once per pool.
- "Not seen in the latest scan" is reported with every plausible cause
  (aged out of the discovery window, pushed below the scanned page depth,
  or delisted) — page-bounded discovery cannot distinguish between them.
- A pool older than the discovery window is marked aged-out (by design it
  stops appearing in discovery; this is not a disappearance signal).
- A failed/aborted run never reaches this module, so an API outage can
  never masquerade as a pool disappearing.

State lives in ``reports/lifecycle.json`` (runtime memory, gitignored):

    {pool_id: {"pool_id", "label", "address", "gecko_link",
               "first_seen_at"/"first_seen_ts"/"first_seen_run",
               "last_seen_at"/"last_seen_ts"/"last_seen_run",
               "runs_seen", "checkpoints_fired": [...],
               "aged_out_reported": bool,
               "missing_since_run": str|None,
               "observations": [{ts, epoch, run_id, liquidity_usd,
                                 volume_h24_usd, buys24, sells24,
                                 traders_h1, pool_age_hours}, ...]}}
"""

from __future__ import annotations

import json
import os
import time
from typing import Optional

DEFAULT_CHECKPOINT_HOURS = (1.0, 6.0, 24.0)
MAX_OBSERVATIONS = 12  # bounded memory per pool
DEFAULT_STATE_PATH = os.path.join("reports", "lifecycle.json")

# Observed-change thresholds (between the first and the latest observation).
LIQUIDITY_DROP_RATIO = 0.5     # latest liquidity < 50% of the first snapshot
VOLUME_SPIKE_RATIO = 5.0       # latest 24h volume >= 5x the first snapshot
TRADER_COLLAPSE_RATIO = 0.25   # latest 1h traders < 25% of the first (floor 1)
SELL_IMBALANCE_RATIO = 0.15    # buys/sells < 0.15 over the latest 24h window


def _iso(ts: float) -> str:
    return time.strftime("%Y-%m-%d %H:%M:%S UTC", time.gmtime(ts))


def load_state(path: str = DEFAULT_STATE_PATH) -> dict:
    """Load the lifecycle state; a missing/corrupt file is an empty state."""
    try:
        with open(path, "r", encoding="utf-8") as fh:
            state = json.load(fh)
        return state if isinstance(state, dict) else {}
    except (OSError, ValueError):
        return {}


def save_state(state: dict, path: str = DEFAULT_STATE_PATH) -> None:
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(state, fh, ensure_ascii=False, indent=1, sort_keys=True)


def _observation(pool: dict, run_id: str, now: float) -> dict:
    a = pool.get("attributes", {})
    tx1 = (a.get("transactions") or {}).get("h1") or {}
    tx24 = (a.get("transactions") or {}).get("h24") or {}

    def _num(v):
        try:
            return float(v)
        except (TypeError, ValueError):
            return None

    created = a.get("pool_created_at")
    age_h = None
    if created:
        from datetime import datetime, timezone

        try:
            dt = datetime.fromisoformat(str(created).replace("Z", "+00:00"))
            # Age relative to THIS observation's timestamp (the injectable
            # `now`), not the wall clock — keeps the monitor deterministic
            # and consistent with what the run actually saw.
            age_h = max(
                0.0,
                (datetime.fromtimestamp(now, tz=timezone.utc) - dt).total_seconds() / 3600.0,
            )
        except ValueError:
            age_h = None
    return {
        "ts": _iso(now),
        "epoch": now,
        "run_id": run_id,
        "liquidity_usd": _num(a.get("reserve_in_usd")),
        "volume_h24_usd": _num((a.get("volume_usd") or {}).get("h24")),
        "buys24": tx24.get("buys"),
        "sells24": tx24.get("sells"),
        "traders_h1": tx1.get("unique_traders"),
        "pool_age_hours": round(age_h, 2) if age_h is not None else None,
    }


def observe_run(result, state: dict, run_id: str, now: Optional[float] = None) -> dict:
    """Record WATCHLIST + INCOMPLETE pools of this run into the state.

    DROPPED pools are not tracked (they already failed a gate). ``now``
    (epoch seconds) is injectable so tests are deterministic; it defaults
    to the wall clock. The caller must only invoke this AFTER a completed
    scan — an aborted run never updates the state.
    """
    now = time.time() if now is None else now
    for s in list(result.watchlist) + list(result.incomplete):
        pid = s.pool_id
        if not pid:
            continue
        a = s.pool.get("attributes", {})
        rec = state.get(pid)
        if rec is None:
            rec = {
                "pool_id": pid,
                "label": s.label,
                "address": a.get("address", ""),
                "gecko_link": s.gecko_link,
                "first_seen_at": _iso(now),
                "first_seen_ts": now,
                "first_seen_run": run_id,
                "runs_seen": 0,
                "checkpoints_fired": [],
                "aged_out_reported": False,
                "not_seen_reported_for_run": None,
                "missing_since_run": None,
                "observations": [],
            }
            state[pid] = rec
        rec["label"] = s.label
        rec["last_seen_at"] = _iso(now)
        rec["last_seen_ts"] = now
        rec["last_seen_run"] = run_id
        rec["runs_seen"] += 1
        rec["not_seen_reported_for_run"] = None  # back in sight: reset the flag
        rec["missing_since_run"] = None  # disappearance episode over
        rec["observations"].append(_observation(s.pool, run_id, now))
        del rec["observations"][:-MAX_OBSERVATIONS]
    return state


def _money(v) -> str:
    if v is None:
        return "n/a"
    if v >= 1_000_000:
        return f"${v/1_000_000:,.2f}M"
    if v >= 1_000:
        return f"${v/1_000:,.1f}k"
    return f"${v:,.2f}"


def _sig(rec: dict, checkpoint, kind: str, detail: str, run_id: str) -> dict:
    return {
        "pool_id": rec["pool_id"],
        "label": rec.get("label", rec["pool_id"]),
        "kind": kind,
        "checkpoint": checkpoint,
        "detail": detail,
        "first_seen_at": rec["first_seen_at"],
        "last_seen_at": rec["last_seen_at"],
        "run_id": run_id,
    }


def _checkpoint_signals(rec: dict, base: dict, curr: dict, cp: float, run_id: str) -> list:
    """Compare the first observation against the latest one (observed changes)."""
    out = []
    label_cp = f"{cp:g}h"

    liq0, liq1 = base.get("liquidity_usd"), curr.get("liquidity_usd")
    if liq0 and liq1 and liq1 < LIQUIDITY_DROP_RATIO * liq0:
        pct = (liq1 / liq0 - 1.0) * 100.0
        out.append(_sig(
            rec, label_cp, "liquidity_drop",
            f"liquidity {_money(liq0)} → {_money(liq1)} ({pct:+.0f}% since the first observation)",
            run_id,
        ))

    v0, v1 = base.get("volume_h24_usd"), curr.get("volume_h24_usd")
    if v0 and v1 and v1 >= VOLUME_SPIKE_RATIO * v0:
        out.append(_sig(
            rec, label_cp, "volume_spike",
            f"24h volume {_money(v0)} → {_money(v1)} (>= {VOLUME_SPIKE_RATIO:g}x the first observation)",
            run_id,
        ))

    t0, t1 = base.get("traders_h1"), curr.get("traders_h1")
    if t0 and t1 is not None and t1 < max(1, TRADER_COLLAPSE_RATIO * t0):
        out.append(_sig(
            rec, label_cp, "trader_collapse",
            f"unique traders (1h) {t0} → {t1} (< {TRADER_COLLAPSE_RATIO:g}x of the first observation)",
            run_id,
        ))

    b1, s1 = curr.get("buys24"), curr.get("sells24")
    if b1 and s1 and (b1 / s1) < SELL_IMBALANCE_RATIO:
        out.append(_sig(
            rec, label_cp, "sell_imbalance",
            f"24h buy/sell balance {b1}/{s1} (buys/sells < {SELL_IMBALANCE_RATIO})",
            run_id,
        ))
    return out


def evaluate_signals(
    state: dict,
    run_id: str,
    checkpoint_hours=DEFAULT_CHECKPOINT_HOURS,
    max_window_hours: float = 24.0,
    now: Optional[float] = None,
) -> list:
    """Produce this run's lifecycle signals and update the state in place.

    Signals for a pool fire when a checkpoint is crossed for the first time
    (comparison: first observation vs latest) or when the pool was absent
    from the latest scan / aged out of the discovery window.
    """
    now = time.time() if now is None else now
    signals: list = []
    for pid in sorted(state):
        rec = state[pid]
        observations = rec.get("observations") or []
        if not observations:
            continue
        curr = observations[-1]

        if rec.get("last_seen_run") != run_id:
            # Pool absent from the latest scan — every cause is possible;
            # page-bounded discovery cannot tell them apart. Report the
            # disappearance ONCE per episode (when this run is the first
            # one missing it), not on every subsequent run.
            if rec.get("missing_since_run") is None:
                rec["missing_since_run"] = run_id
                signals.append(_sig(
                    rec, None, "not_seen",
                    "not seen in the latest scan — could be aged out of the "
                    "discovery window, pushed below the scanned page depth, "
                    "or delisted; verify at the GeckoTerminal link",
                    run_id,
                ))
            if (
                not rec.get("aged_out_reported")
                and curr.get("pool_age_hours") is not None
                and curr["pool_age_hours"] > max_window_hours
            ):
                signals.append(_sig(
                    rec, None, "aged_out",
                    f"pool age {curr['pool_age_hours']:.0f}h exceeds the "
                    f"{max_window_hours:g}h discovery window — it stops appearing "
                    "in discovery by design (not a disappearance signal)",
                    run_id,
                ))
                rec["aged_out_reported"] = True
            continue

        base = observations[0]
        elapsed_h = (now - rec["first_seen_ts"]) / 3600.0
        for cp in checkpoint_hours:
            if cp in rec.get("checkpoints_fired", []) or elapsed_h < cp:
                continue
            rec.setdefault("checkpoints_fired", []).append(cp)
            signals.extend(_checkpoint_signals(rec, base, curr, cp, run_id))

        if (
            not rec.get("aged_out_reported")
            and curr.get("pool_age_hours") is not None
            and curr["pool_age_hours"] > max_window_hours
        ):
            signals.append(_sig(
                rec, None, "aged_out",
                f"pool age {curr['pool_age_hours']:.0f}h exceeds the "
                f"{max_window_hours:g}h discovery window — it stops appearing "
                "in discovery by design (not a disappearance signal)",
                run_id,
            ))
            rec["aged_out_reported"] = True
    return signals


def observe_and_evaluate(
    result,
    state_path: str = DEFAULT_STATE_PATH,
    checkpoint_hours=DEFAULT_CHECKPOINT_HOURS,
    max_window_hours: float = 24.0,
    now: Optional[float] = None,
) -> list:
    """One-call wiring for the CLI: load state, observe the run, evaluate
    signals, persist the state. Returns the signal list for the brief."""
    state = load_state(state_path)
    run_id = getattr(result, "run_id", "") or "run-unknown"
    observe_run(result, state, run_id, now=now)
    signals = evaluate_signals(
        state, run_id, checkpoint_hours=checkpoint_hours,
        max_window_hours=max_window_hours, now=now,
    )
    save_state(state, state_path)
    return signals


def format_state_summary(state: dict) -> str:
    """Human-readable one-line-per-pool summary for the CLI ``lifecycle``."""
    lines = []
    for pid in sorted(state):
        rec = state[pid]
        n_obs = len(rec.get("observations") or [])
        cps = ", ".join(f"{cp:g}h" for cp in rec.get("checkpoints_fired", [])) or "none yet"
        lines.append(
            f"- {rec.get('label', pid)} — seen in {rec.get('runs_seen', 0)} run(s), "
            f"{n_obs} observation(s), checkpoints fired: {cps} · "
            f"first {rec.get('first_seen_at')} · last {rec.get('last_seen_at')}"
        )
    if not lines:
        lines.append("_No pools under observation yet._")
    return "\n".join(lines)
