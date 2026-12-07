"""Orchestration: discover new pools, screen them, classify and rank."""

from __future__ import annotations

import json
import os
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Optional

from .checks import FAIL, data_gaps, evaluate_pool
from .cg import CoinGeckoClient


def load_ruleset(path: Optional[str] = None) -> dict:
    """Load the YAML ruleset without requiring PyYAML (file is simple YAML)."""
    path = path or os.path.join(os.path.dirname(__file__), "ruleset.yml")
    try:
        import yaml  # type: ignore

        with open(path, "r", encoding="utf-8") as fh:
            return yaml.safe_load(fh)
    except ImportError:
        return _load_simple_yaml(path)


def _load_simple_yaml(path: str) -> dict:
    rules: dict = {}
    with open(path, "r", encoding="utf-8") as fh:
        for raw in fh:
            line = raw.split("#", 1)[0].strip()
            if not line or ":" not in line:
                continue
            key, _, val = line.partition(":")
            val = val.strip()
            if val.startswith("[") and val.endswith("]"):
                rules[key.strip()] = [v.strip() for v in val[1:-1].split(",") if v.strip()]
            else:
                try:
                    rules[key.strip()] = float(val) if "." in val else int(val)
                except ValueError:
                    rules[key.strip()] = val
    return rules


@dataclass
class ScreenedPool:
    pool: dict
    included: dict
    checks: list
    hard_fails: list
    notes: list
    extras: dict = field(default_factory=dict)
    # Names of fail-level gates that could not be evaluated because the API
    # had no data for them (passed=None). Empty = the pool is fully verified.
    gaps: list = field(default_factory=list)

    @property
    def incomplete(self) -> bool:
        return bool(self.gaps)

    @property
    def liquidity(self) -> float:
        try:
            return float(self.pool.get("attributes", {}).get("reserve_in_usd") or 0)
        except (TypeError, ValueError):
            return 0.0

    @property
    def label(self) -> str:
        return self.pool.get("attributes", {}).get("name", "unknown pool")

    @property
    def pool_id(self) -> str:
        return self.pool.get("id", "")

    @property
    def gecko_link(self) -> str:
        addr = self.pool.get("attributes", {}).get("address", "")
        return f"https://www.geckoterminal.com/solana/pools/{addr}"

    def as_dict(self) -> dict:
        return {
            "id": self.pool_id,
            "name": self.label,
            "liquidity_usd": self.liquidity,
            "gecko_link": self.gecko_link,
            "hard_fails": [f.as_dict() for f in self.hard_fails],
            "notes": [n.as_dict() for n in self.notes],
            "checks": [c.as_dict() for c in self.checks],
        }


@dataclass
class RunResult:
    started_at: str
    finished_at: str
    rules: dict
    screened: list
    watchlist: list
    incomplete: list
    dropped: list
    api_calls: int
    # Rendered call-log lines (appendix). cli._do_run fills this from
    # client.log; default empty so tests can build RunResult directly.
    api_call_lines: list = field(default_factory=list)
    # --- honest discovery-scope counters (B1 of the 2026-12-07 spec) -------
    # The scan does NOT watch every pool: it fetches a bounded number of
    # megafilter pages, dedupes, and deep-screens only the most liquid top-N.
    # These counters make that scope explicit in every report.
    pages_requested: int = 0
    pages_fetched: int = 0
    raw_pools: int = 0
    unique_pools: int = 0
    deep_screened: int = 0
    not_screened: int = 0
    cutoff_liquidity: Optional[float] = None
    # Stable per-run identifier (also the lifecycle key for "seen in run X").
    run_id: str = ""
    # Filled by cli via lifecycle.observe_and_evaluate (kept out of scout so
    # tests can build RunResult without the lifecycle state file).
    lifecycle_signals: list = field(default_factory=list)

    def as_dict(self) -> dict:
        return {
            "started_at": self.started_at,
            "finished_at": self.finished_at,
            "run_id": self.run_id,
            "discovery": {
                "pages_requested": self.pages_requested,
                "pages_fetched": self.pages_fetched,
                "raw_pools": self.raw_pools,
                "unique_pools": self.unique_pools,
                "deep_screened": self.deep_screened,
                "not_screened": self.not_screened,
                "cutoff_liquidity_usd": self.cutoff_liquidity,
            },
            "screened_count": len(self.screened),
            "watchlist": [p.as_dict() for p in self.watchlist],
            "incomplete": [p.as_dict() for p in self.incomplete],
            "dropped": [p.as_dict() for p in self.dropped],
            "lifecycle_signals": self.lifecycle_signals,
            "api_calls": self.api_calls,
        }


def run_scan(client: CoinGeckoClient, rules: dict, pages: int = 3, top: int = 14) -> RunResult:
    started = time.strftime("%Y-%m-%d %H:%M:%S UTC", time.gmtime())
    run_id = "run-" + started.replace(":", "").replace(" ", "-").replace("UTC", "")[:15]
    network = rules.get("network", "solana")

    # 1. Discovery — newest pools via the Analyst-exclusive megafilter.
    #    BOUNDED window: `pages` pages x 20 pools, newest first. Pools below
    #    the fetched page depth are never seen; this is disclosed, not hidden.
    pools, included_map = client.megafilter_new_pools(
        networks=network, max_age_hours=rules["max_pool_age_hours"], pages=pages
    )
    pages_fetched = int(getattr(client, "pages_fetched_last", 0) or pages)

    # Dedupe by pool id, then keep the most liquid `top` pools for deep screening
    # (every pool still gets counted; deep dive costs API calls).
    seen, unique = set(), []
    for p in pools:
        pid = p.get("id")
        if pid and pid not in seen:
            seen.add(pid)
            unique.append(p)
    unique.sort(key=lambda p: float(p.get("attributes", {}).get("reserve_in_usd") or 0), reverse=True)
    deep = unique[:top]
    # Liquidity cutoff: the shallowest pool that still got the deep dive.
    cutoff = float(deep[-1].get("attributes", {}).get("reserve_in_usd") or 0) if deep else None

    # 2. Deep screening with per-pool evidence.
    screened: list = []
    for p in deep:
        rel = p.get("relationships", {})
        base_id = rel.get("base_token", {}).get("data", {}).get("id", "")
        token_addr = base_id.split("_", 1)[1] if "_" in base_id else base_id

        token_info = client.token_info(network, token_addr) or {}
        holders = client.top_holders(network, token_addr)

        extras = {
            "token_info": token_info,
            "holders": holders,
            "info_status": client.info_status,
            "holders_status": client.holders_status,
        }
        checks = evaluate_pool(p, included_map, rules, extras)
        hard_fails = [c for c in checks if c.level == FAIL and c.passed is False]
        notes = [c for c in checks if not (c.level == FAIL and c.passed is False)]
        screened.append(
            ScreenedPool(p, included_map, checks, hard_fails, notes, extras, data_gaps(checks))
        )

    # 3. Classify: a pool is only "verified" when every fail-level gate had
    # data and passed. Missing gate data (n/a) puts it in INCOMPLETE — it must
    # not be presented as having cleared all gates.
    watchlist = [s for s in screened if not s.hard_fails and not s.gaps]
    incomplete = [s for s in screened if not s.hard_fails and s.gaps]
    dropped = [s for s in screened if s.hard_fails]
    for group in (watchlist, incomplete, dropped):
        group.sort(key=lambda s: s.liquidity, reverse=True)

    finished = time.strftime("%Y-%m-%d %H:%M:%S UTC", time.gmtime())
    return RunResult(
        started_at=started,
        finished_at=finished,
        rules=rules,
        screened=screened,
        watchlist=watchlist,
        incomplete=incomplete,
        dropped=dropped,
        api_calls=len(client.log),
        pages_requested=pages,
        pages_fetched=pages_fetched,
        raw_pools=len(pools),
        unique_pools=len(unique),
        deep_screened=len(deep),
        not_screened=len(unique) - len(deep),
        cutoff_liquidity=cutoff,
        run_id=run_id,
    )


def save_run(result: RunResult, out_dir: str, call_log: list) -> str:
    """Persist the run as JSON (audit trail) next to the brief.

    The filename carries seconds, so two runs started within the same minute
    can never overwrite each other's audit trail (briefs already used
    second-resolution stamps).
    """
    os.makedirs(out_dir, exist_ok=True)
    day = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    path = os.path.join(out_dir, f"scout_run_{day}.json")
    payload = result.as_dict()
    payload["api_calls"] = len(call_log)
    payload["call_log"] = [c.as_line() for c in call_log]
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(payload, fh, indent=2, ensure_ascii=False)
    return path
