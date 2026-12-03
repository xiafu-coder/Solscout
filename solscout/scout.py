"""Orchestration: discover new pools, screen them, classify and rank."""

from __future__ import annotations

import json
import os
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Optional

from .checks import FAIL, evaluate_pool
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
    dropped: list
    api_calls: int

    def as_dict(self) -> dict:
        return {
            "started_at": self.started_at,
            "finished_at": self.finished_at,
            "screened_count": len(self.screened),
            "watchlist": [p.as_dict() for p in self.watchlist],
            "dropped": [p.as_dict() for p in self.dropped],
            "api_calls": self.api_calls,
        }


def run_scan(client: CoinGeckoClient, rules: dict, pages: int = 3, top: int = 14) -> RunResult:
    started = time.strftime("%Y-%m-%d %H:%M:%S UTC", time.gmtime())
    network = rules.get("network", "solana")

    # 1. Discovery — newest pools via the Analyst-exclusive megafilter.
    pools, included_map = client.megafilter_new_pools(
        networks=network, max_age_hours=rules["max_pool_age_hours"], pages=pages
    )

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

    # 2. Deep screening with per-pool evidence.
    screened: list = []
    for p in deep:
        rel = p.get("relationships", {})
        base_id = rel.get("base_token", {}).get("data", {}).get("id", "")
        token_addr = base_id.split("_", 1)[1] if "_" in base_id else base_id

        token_info = client.token_info(network, token_addr) or {}
        holders = client.top_holders(network, token_addr)

        extras = {"token_info": token_info, "holders": holders}
        checks = evaluate_pool(p, included_map, rules, extras)
        hard_fails = [c for c in checks if c.level == FAIL and c.passed is False]
        notes = [c for c in checks if not (c.level == FAIL and c.passed is False)]
        screened.append(ScreenedPool(p, included_map, checks, hard_fails, notes, extras))

    # 3. Classify: watchlist = zero hard fails; dropped = at least one.
    watchlist = [s for s in screened if not s.hard_fails]
    watchlist.sort(key=lambda s: s.liquidity, reverse=True)
    dropped = [s for s in screened if s.hard_fails]
    dropped.sort(key=lambda s: s.liquidity, reverse=True)

    finished = time.strftime("%Y-%m-%d %H:%M:%S UTC", time.gmtime())
    return RunResult(
        started_at=started,
        finished_at=finished,
        rules=rules,
        screened=screened,
        watchlist=watchlist,
        dropped=dropped,
        api_calls=len(client.log),
    )


def save_run(result: RunResult, out_dir: str, call_log: list) -> str:
    """Persist the run as JSON (audit trail) next to the brief."""
    os.makedirs(out_dir, exist_ok=True)
    day = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M")
    path = os.path.join(out_dir, f"scout_run_{day}.json")
    payload = result.as_dict()
    payload["api_calls"] = len(call_log)
    payload["call_log"] = [c.as_line() for c in call_log]
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(payload, fh, indent=2, ensure_ascii=False)
    return path
