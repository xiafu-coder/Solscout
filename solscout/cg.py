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

# HTTP statuses that are transient (rate limit / server trouble) and are worth
# a retry instead of failing the run or silently reporting "data unavailable".
RETRYABLE_STATUSES = {429, 500, 502, 503, 504}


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
    # last HTTP status seen per auxiliary endpoint kind ("info" / "holders"),
    # so callers can tell "API error" apart from "data not indexed yet".
    info_status: Optional[int] = None
    holders_status: Optional[int] = None
    # Pages actually read by the last megafilter discovery (may stop early when
    # a page returns < 20 items). Reported by run_scan so the brief can
    # disclose the bounded discovery scope honestly.
    pages_fetched_last: int = 0

    @classmethod
    def from_env(cls) -> "CoinGeckoClient":
        key = os.environ.get("CG_API_KEY", "")
        if not key:
            raise SystemExit(
                "CG_API_KEY is not set. Copy .env.example to .env and add your key."
            )
        return cls(api_key=key)

    def get(
        self,
        path: str,
        params: Optional[dict] = None,
        note: str = "",
        retries: int = 2,
    ) -> Any:
        """GET with the call log always appended, and retry on 429/5xx.

        Every attempt is logged (note gets a "retry-N" suffix), so the brief's
        grounding appendix shows if data came from a retried request. After the
        final attempt raise_for_status() propagates the error to the caller —
        429/5xx are never swallowed as if the data did not exist.
        """
        url = f"{self.base_url}{path}"
        attempt = 0
        while True:
            t0 = time.monotonic()
            resp = self.session.get(
                url,
                params=params or {},
                headers={"x-cg-pro-api-key": self.api_key, "accept": "application/json"},
                timeout=self.timeout,
            )
            elapsed = int((time.monotonic() - t0) * 1000)
            full_note = note if not attempt else f"{note} (retry-{attempt})"
            self.log.append(
                CallRecord(
                    path=path,
                    params=dict(params or {}),
                    status=resp.status_code,
                    elapsed_ms=elapsed,
                    fetched_at=time.strftime("%Y-%m-%d %H:%M:%S UTC", time.gmtime()),
                    note=full_note,
                )
            )
            if resp.status_code in RETRYABLE_STATUSES and attempt < retries:
                attempt += 1
                time.sleep(2 ** attempt)  # 2s, then 4s
                continue
            break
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
        pages_fetched = 0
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
            pages_fetched = page
            for item in data.get("included", []) or []:
                included_map.setdefault(item.get("id"), item.get("attributes", {}))
            if len(batch) < 20:
                break
        # Honest-scope counter: how many pages this discovery actually read
        # (may stop early when a page returns < 20 items). run_scan reports it.
        self.pages_fetched_last = pages_fetched
        return pools, included_map

    def token_info(self, network: str, token_address: str) -> Optional[dict]:
        """Token profile & socials. Returns None when the endpoint fails, but
        records the HTTP status in self.info_status so the caller can report
        "API unavailable (HTTP 429)" instead of "not indexed yet"."""
        self.info_status = None
        try:
            data = self.get(
                f"/onchain/networks/{network}/tokens/{token_address}/info",
                note="token profile & socials",
            ).get("data", {})
            self.info_status = 200
            return data
        except requests.RequestException as exc:
            # Audit fix: timeouts / DNS / connection errors used to crash the
            # whole scan loop (only HTTPError was caught). HTTPError carries a
            # response; network-level failures do not — status 0 marks "the
            # request never produced an HTTP response".
            self.info_status = (
                exc.response.status_code if exc.response is not None else 0
            )
            return None

    def top_holders(self, network: str, token_address: str, limit: int = 10) -> Optional[dict]:
        """Holder concentration. None on failure, with the HTTP status kept in
        self.holders_status (see token_info)."""
        self.holders_status = None
        try:
            data = self.get(
                f"/onchain/networks/{network}/tokens/{token_address}/top_holders",
                params={"limit": limit},
                note="holder concentration",
            ).get("data", {})
            self.holders_status = 200
            return data
        except requests.RequestException as exc:
            # See token_info: catch network-level failures too, never let a
            # timeout kill the scan. status 0 = no HTTP response at all.
            self.holders_status = (
                exc.response.status_code if exc.response is not None else 0
            )
            return None

    def pool_trades(self, network: str, pool_address: str, limit: int = 20) -> Optional[list]:
        """Recent trades sample. ROADMAP ONLY: not called by the default scan
        (kept for the planned --deep mode; see README roadmap)."""
        try:
            return self.get(
                f"/onchain/networks/{network}/pools/{pool_address}/trades",
                params={"limit": limit},
                note="recent trades sample",
            ).get("data", [])
        except requests.RequestException:
            return None


def num(value: Any) -> Optional[float]:
    """Parse CoinGecko's string numbers; return None for null/invalid."""
    if value in (None, ""):
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None
