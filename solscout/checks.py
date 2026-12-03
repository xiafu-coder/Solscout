"""Transparent rule engine: every check returns its value, threshold and
the endpoint that produced the value. No black-box scores."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Optional

from .cg import num

FAIL = "fail"
INFO = "info"


@dataclass
class Check:
    name: str
    level: str          # FAIL or INFO
    passed: Optional[bool]  # None = data unavailable (not applicable)
    value: str
    threshold: str
    evidence: str       # CoinGecko endpoint behind the value

    @property
    def mark(self) -> str:
        if self.passed is None:
            return "n/a"
        return "PASS" if self.passed else "FAIL"

    def as_dict(self) -> dict:
        return {
            "name": self.name,
            "level": self.level,
            "passed": self.passed,
            "value": self.value,
            "threshold": self.threshold,
            "evidence": self.evidence,
        }


def _fmt_usd(v: Optional[float]) -> str:
    if v is None:
        return "n/a"
    if v >= 1000:
        return f"${v/1000:,.1f}k"
    return f"${v:,.2f}"


def pool_age_hours(pool: dict, now: Optional[datetime] = None) -> Optional[float]:
    created = pool.get("attributes", {}).get("pool_created_at")
    if not created:
        return None
    try:
        dt = datetime.fromisoformat(created.replace("Z", "+00:00"))
    except ValueError:
        return None
    now = now or datetime.now(timezone.utc)
    return max(0.0, (now - dt).total_seconds() / 3600.0)


def evaluate_pool(
    pool: dict,
    included: dict,
    rules: dict,
    extras: dict,
) -> list:
    """Run the full ruleset against one pool. Returns a list of Checks."""
    a = pool.get("attributes", {})
    rel = pool.get("relationships", {})
    checks: list = []

    base_id = rel.get("base_token", {}).get("data", {}).get("id", "")
    quote_id = rel.get("quote_token", {}).get("data", {}).get("id", "")
    base_tok = included.get(base_id, {})
    quote_tok = included.get(quote_id, {})
    dex = included.get(rel.get("dex", {}).get("data", {}).get("id", ""), {})
    token_info = extras.get("token_info") or {}
    holders = extras.get("holders")

    # --- rule: pool age ---------------------------------------------------
    age = pool_age_hours(pool)
    checks.append(
        Check(
            "pool age",
            FAIL,
            None if age is None else age <= rules["max_pool_age_hours_rule"],
            f"{age:.1f}h" if age is not None else "n/a",
            f"<= {rules['max_pool_age_hours_rule']}h",
            "megafilter pool_created_at",
        )
    )

    # --- rule: liquidity ---------------------------------------------------
    liq = num(a.get("reserve_in_usd"))
    checks.append(
        Check(
            "liquidity",
            FAIL,
            None if liq is None else liq >= rules["min_liquidity_usd"],
            _fmt_usd(liq),
            f">= {_fmt_usd(rules['min_liquidity_usd'])}",
            "megafilter reserve_in_usd",
        )
    )

    # --- rule: legit quote token ------------------------------------------
    quote_sym = quote_tok.get("attributes", {}).get("symbol") or ""
    name = a.get("name", "")
    if not quote_sym and " / " in name:
        quote_sym = name.split(" / ")[-1].split(" ")[0]
    quote_ok = any(q.upper() == quote_sym.upper() for q in rules["allowed_quote_tokens"])
    checks.append(
        Check(
            "quote token",
            FAIL,
            quote_ok,
            quote_sym or "unknown",
            f"one of {rules['allowed_quote_tokens']}",
            "megafilter include=quote_token",
        )
    )

    # --- rule: unique traders (h1) ----------------------------------------
    tx1 = a.get("transactions", {}).get("h1", {})
    traders_h1 = tx1.get("unique_traders")
    checks.append(
        Check(
            "unique traders (1h)",
            FAIL,
            None if traders_h1 is None else traders_h1 >= rules["min_unique_traders_h1"],
            str(traders_h1) if traders_h1 is not None else "n/a",
            f">= {rules['min_unique_traders_h1']}",
            "megafilter transactions.h1.unique_traders",
        )
    )

    # --- rule: transaction count (h1) --------------------------------------
    tx_count_h1 = (tx1.get("buys") or 0) + (tx1.get("sells") or 0)
    checks.append(
        Check(
            "transactions (1h)",
            FAIL,
            tx_count_h1 >= rules["min_transactions_h1"],
            str(tx_count_h1),
            f">= {rules['min_transactions_h1']}",
            "megafilter transactions.h1",
        )
    )

    # --- rule: no sell-freeze over h24 -------------------------------------
    tx24 = a.get("transactions", {}).get("h24", {})
    buys24, sells24 = tx24.get("buys") or 0, tx24.get("sells") or 0
    if sells24 == 0 and buys24 >= rules["no_sell_freeze_h24_buys_min"]:
        freeze_ok = False
        val = f"{buys24} buys / 0 sells"
    else:
        freeze_ok = True
        val = f"{buys24} buys / {sells24} sells"
    checks.append(
        Check(
            "two-sided trading (24h)",
            FAIL,
            freeze_ok,
            val,
            f"0 sells only when buys < {rules['no_sell_freeze_h24_buys_min']}",
            "megafilter transactions.h24",
        )
    )

    # --- rule: FDV / liquidity sanity --------------------------------------
    fdv = num(a.get("fdv_usd"))
    if fdv is None:
        checks.append(
            Check(
                "FDV sanity",
                INFO,
                None,
                "FDV not verified",
                f"fdv/liquidity <= {rules['max_fdv_to_liquidity_ratio']}",
                "megafilter fdv_usd",
            )
        )
    elif liq in (None, 0):
        checks.append(Check("FDV sanity", INFO, None, "no liquidity data", "—", "megafilter"))
    else:
        ratio = fdv / liq
        checks.append(
            Check(
                "FDV sanity",
                FAIL,
                ratio <= rules["max_fdv_to_liquidity_ratio"],
                f"FDV {_fmt_usd(fdv)} = {ratio:.0f}x liquidity",
                f"<= {rules['max_fdv_to_liquidity_ratio']}x",
                "megafilter fdv_usd / reserve_in_usd",
            )
        )

    # --- info: buy/sell balance --------------------------------------------
    if buys24 and sells24:
        ratio = buys24 / sells24
        lo, hi = rules["warn_buy_sell_ratio_h24_low"], rules["warn_buy_sell_ratio_h24_high"]
        checks.append(
            Check(
                "buy/sell balance (24h)",
                INFO,
                lo <= ratio <= hi,
                f"buys/sells = {ratio:.2f}",
                f"{lo}–{hi} (outside = note)",
                "megafilter transactions.h24",
            )
        )

    # --- info: volume/liquidity turnover ------------------------------------
    vol24 = num(a.get("volume_usd", {}).get("h24"))
    if liq and vol24:
        turnover = vol24 / liq
        checks.append(
            Check(
                "turnover (24h vol / liquidity)",
                INFO,
                turnover <= rules["warn_volume_to_liquidity_h24"],
                f"{turnover:.1f}x",
                f"<= {rules['warn_volume_to_liquidity_h24']}x (above = wash-trade hint)",
                "megafilter volume_usd.h24 / reserve_in_usd",
            )
        )

    # --- info: holder concentration -----------------------------------------
    holder_list = ((holders or {}).get("attributes", {}) or {}).get("holders") or []
    if holder_list:
        total_share = 0.0
        for h in holder_list[:10]:
            pct = num((h.get("attributes") or {}).get("percentage_of_supply"))
            if pct is not None:
                total_share += pct
        checks.append(
            Check(
                "top-10 holders share",
                INFO,
                total_share <= rules["max_top10_holders_pct"],
                f"{total_share:.1f}% of supply",
                f"<= {rules['max_top10_holders_pct']}% (above = note)",
                "/onchain/.../tokens/{addr}/top_holders",
            )
        )
    else:
        checks.append(
            Check(
                "top-10 holders share",
                INFO,
                None,
                "holder data not indexed yet",
                f"<= {rules['max_top10_holders_pct']}%",
                "/onchain/.../tokens/{addr}/top_holders",
            )
        )

    # --- info: social presence ----------------------------------------------
    websites = token_info.get("websites") or []
    socials = any(
        [token_info.get("twitter_handle"), token_info.get("discord_url"), websites]
    )
    checks.append(
        Check(
            "social links",
            INFO,
            None if not token_info else bool(socials),
            f"{len(websites)} site(s), twitter={'yes' if token_info.get('twitter_handle') else 'no'}",
            "presence is a positive signal, not a gate",
            "/onchain/.../tokens/{addr}/info",
        )
    )

    # --- info: token identity ------------------------------------------------
    coin_id = base_tok.get("attributes", {}).get("coingecko_coin_id")
    checks.append(
        Check(
            "CoinGecko coin mapped",
            INFO,
            bool(coin_id),
            coin_id or "not mapped yet (very new token)",
            "mapping is a positive signal",
            "megafilter include=base_token",
        )
    )

    return checks
