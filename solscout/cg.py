"""Thin CoinGecko Pro API client with a full call log for grounding.

Every request is recorded (path, params, HTTP status, elapsed time, timestamp)
so the generated brief can prove where each number came from.
"""

from __future__ import annotations

import os
import time
from dataclasses import dataclass, field
from typing import Any, Optional

import requests

BASE_URL = os.environ.get("CG_BASE_URL", "https://pro-api.coingecko.com/api/v3")


@dataclass
class CallRecord:
    path: str
    params: dict
    status: int
    elapsed_ms: int
    fetched_at: str
    note: str = ""

    def as_line(self) -> str:
        params = "&".join(f"{k}={v}" for k, v in self.params.items())
        query = f"?{params}" if params else ""
        tail = f" — {self.note}" if self.note else ""
        return (
            f"`GET {self.path}{query}` → HTTP {self.status} "
            f"({self.elapsed_ms} ms, {self.fetched_at}){tail}"
        )


@dataclass
class CoinGeckoClient:
    api_key: str
    base_url: str = BASE_URL
    timeout: int = 30
    session: requests.Session = field(default_factory=requests.Session, repr=False)
    log: list = field(default_factory=list, repr=False)

    @classmethod
    def from_env(cls) -> "CoinGeckoClient":
        key = os.environ.get("CG_API_KEY", "")
        if not key:
            raise SystemExit(
                "CG_API_KEY is not set. Copy .env.example to .env and add your key."
            )
        return cls(api_key=key)

    def get(self, path: str, params: Optional[dict] = None, note: str = "") -> Any:
        url = f"{self.base_url}{path}"
        t0 = time.monotonic()
        resp = self.session.get(
            url,
            params=params or {},
            headers={"x-cg-pro-api-key": self.api_key, "accept": "application/json"},
            timeout=self.timeout,
        )
        elapsed = int((time.monotonic() - t0) * 1000)
        self.log.append(
            CallRecord(
                path=path,
                params=dict(params or {}),
                status=resp.status_code,
                elapsed_ms=elapsed,
                fetched_at=time.strftime("%Y-%m-%d %H:%M:%S UTC", time.gmtime()),
                note=note,
            )
        )
        resp.raise_for_status()
        return resp.json()

    # ---- endpoints used by the scout -------------------------------------

    def megafilter_new_pools(
        self,
        networks: str = "solana",
        max_age_hours: int = 24,
        pages: int = 3,
    ) -> tuple:
        """Newest pools on a network via the Analyst-exclusive megafilter.

        Returns (pools, included_map) where included_map maps resource ids
        like "solana_<address>" / "raydium" to their attributes.
        """
        pools: list = []
        included_map: dict = {}
        for page in range(1, pages + 1):
            data = self.get(
                "/onchain/pools/megafilter",
                params={
                    "networks": networks,
                    "pool_created_hour_max": max_age_hours,
                    "sort": "pool_created_at_desc",
                    "include": "base_token,quote_token,dex,network",
                    "page": page,
                },
                note=f"discovery page {page}",
            )
            batch = data.get("data", [])
            pools.extend(batch)
            for item in data.get("included", []) or []:
                included_map.setdefault(item.get("id"), item.get("attributes", {}))
            if len(batch) < 20:
                break
        return pools, included_map

    def token_info(self, network: str, token_address: str) -> Optional[dict]:
        try:
            return self.get(
                f"/onchain/networks/{network}/tokens/{token_address}/info",
                note="token profile & socials",
            ).get("data", {})
        except requests.HTTPError:
            return None

    def top_holders(self, network: str, token_address: str, limit: int = 10) -> Optional[dict]:
        try:
            return self.get(
                f"/onchain/networks/{network}/tokens/{token_address}/top_holders",
                params={"limit": limit},
                note="holder concentration",
            ).get("data", {})
        except requests.HTTPError:
            return None

    def pool_trades(self, network: str, pool_address: str, limit: int = 20) -> Optional[list]:
        try:
            return self.get(
                f"/onchain/networks/{network}/pools/{pool_address}/trades",
                params={"limit": limit},
                note="recent trades sample",
            ).get("data", [])
        except requests.HTTPError:
            return None


def num(value: Any) -> Optional[float]:
    """Parse CoinGecko's string numbers; return None for null/invalid."""
    if value in (None, ""):
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None
