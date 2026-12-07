"""Transparent rule engine: every check returns its value, threshold and
the endpoint that produced the value. No black-box scores."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Optional

from .cg import num

FAIL = "fail"
INFO = "info"

# The fail-level gates this engine always evaluates (one Check each, in this
# order). Terminology note (B4 of the 2026-12-07 spec): "7 fail-level gates"
# is the single number every document should use for the rejecting rules;
# the ruleset ALSO carries 4 info-level thresholds (warn_* + max_top10) and
# two unconditional informational notes (social links, coin mapping) that
# can never reject a pool. Historical materials saying "13 gates" or
# "12 parameters" predate this unification and are labeled as such.
FAIL_GATE_NAMES = (
    "pool age",
    "liquidity",
    "quote token",
    "unique traders (1h)",
    "transactions (1h)",
    "two-sided trading (24h)",
    "FDV sanity",
)


def included_attrs(included: dict, resource_id: str) -> dict:
    """Normalize a value from the megafilter `included` map.

    cg.CoinGeckoClient.megafilter_new_pools builds the map as
    {resource_id: attributes_dict}. Callers used to assume the map still held
    full JSON-API resources ({resource_id: {"attributes": ...}}) and read
    `.get("attributes")` off it, which silently returned {} — the quote-token
    check then fell back to parsing the pool name and the "CoinGecko coin
    mapped" note always said "not mapped yet". This helper accepts both
    shapes so the mapping cannot regress again.
    """
    value = included.get(resource_id) or {}
    if isinstance(value, dict) and isinstance(value.get("attributes"), dict):
        return value["attributes"]
    return value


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
    base_tok = included_attrs(included, base_id)
    quote_tok = included_attrs(included, quote_id)
    dex = included_attrs(included, rel.get("dex", {}).get("data", {}).get("id", ""))
    token_info = extras.get("token_info") or {}
    holders = extras.get("holders")
    info_status = extras.get("info_status")
    holders_status = extras.get("holders_status")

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
    quote_sym = quote_tok.get("symbol") or ""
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
    tx1 = (a.get("transactions") or {}).get("h1") or {}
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
    # Unknown-vs-zero distinction (audit fix): when the API returns no h1
    # buys/sells at all, the gate cannot be evaluated — passed=None puts the
    # pool in INCOMPLETE. A fake 0 would mislabel a data gap as a violation.
    buys1, sells1 = tx1.get("buys"), tx1.get("sells")
    if buys1 is None or sells1 is None:
        checks.append(
            Check(
                "transactions (1h)",
                FAIL,
                None,
                "h1 stats missing",
                f">= {rules['min_transactions_h1']}",
                "megafilter transactions.h1",
            )
        )
    else:
        tx_count_h1 = (buys1 or 0) + (sells1 or 0)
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
    # Same unknown-vs-zero distinction (audit fix): absent h24 stats must
    # never pose as a PASS. "0 buys / 0 sells" used to be indistinguishable
    # from "API returned nothing", so a pool with missing data cleared the
    # gate unverified. Missing data -> passed=None -> INCOMPLETE; real 0/0
    # still evaluates normally (a dead pool already fails the h1 gates).
    tx24 = (a.get("transactions") or {}).get("h24") or {}
    buys24, sells24 = tx24.get("buys"), tx24.get("sells")
    if buys24 is None or sells24 is None:
        checks.append(
            Check(
                "two-sided trading (24h)",
                FAIL,
                None,
                "h24 stats missing",
                f"0 sells only when buys < {rules['no_sell_freeze_h24_buys_min']}",
                "megafilter transactions.h24",
            )
        )
    elif sells24 == 0 and buys24 >= rules["no_sell_freeze_h24_buys_min"]:
        checks.append(
            Check(
                "two-sided trading (24h)",
                FAIL,
                False,
                f"{buys24} buys / 0 sells",
                f"0 sells only when buys < {rules['no_sell_freeze_h24_buys_min']}",
                "megafilter transactions.h24",
            )
        )
    else:
        checks.append(
            Check(
                "two-sided trading (24h)",
                FAIL,
                True,
                f"{buys24} buys / {sells24} sells",
                f"0 sells only when buys < {rules['no_sell_freeze_h24_buys_min']}",
                "megafilter transactions.h24",
            )
        )

    # --- rule: FDV / liquidity sanity --------------------------------------
    # Fail-level gate (per README). When CoinGecko has no FDV for a brand-new
    # token the gate cannot be evaluated: passed=None, which classifies the
    # pool as INCOMPLETE instead of letting it pass unverified.
    fdv = num(a.get("fdv_usd"))
    if fdv is None:
        checks.append(
            Check(
                "FDV sanity",
                FAIL,
                None,
                "FDV not verified",
                f"fdv/liquidity <= {rules['max_fdv_to_liquidity_ratio']}",
                "megafilter fdv_usd",
            )
        )
    elif liq in (None, 0):
        checks.append(
            Check("FDV sanity", FAIL, None, "no liquidity data", "—", "megafilter")
        )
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
        # Tell four cases apart (audit fix): network-level failure (status 0),
        # HTTP error, "endpoint not requested", and "requested but the token
        # is too new to be indexed yet".
        if holders_status == 0:
            gap_note = "holder data unavailable (network error)"
        elif holders_status is not None and holders_status != 200:
            gap_note = f"holder data unavailable (HTTP {holders_status})"
        elif holders_status is None:
            gap_note = "holder data not requested"
        else:
            gap_note = "holder data not indexed yet"
        checks.append(
            Check(
                "top-10 holders share",
                INFO,
                None,
                gap_note,
                f"<= {rules['max_top10_holders_pct']}%",
                "/onchain/.../tokens/{addr}/top_holders",
            )
        )

    # --- info: social presence ----------------------------------------------
    websites = token_info.get("websites") or []
    socials = any(
        [token_info.get("twitter_handle"), token_info.get("discord_url"), websites]
    )
    social_value = (
        f"{len(websites)} site(s), twitter={'yes' if token_info.get('twitter_handle') else 'no'}"
    )
    if not token_info:
        if info_status == 0:
            social_value = "token info unavailable (network error)"
        elif info_status is not None and info_status != 200:
            social_value = f"token info unavailable (HTTP {info_status})"
    checks.append(
        Check(
            "social links",
            INFO,
            None if not token_info else bool(socials),
            social_value,
            "presence is a positive signal, not a gate",
            "/onchain/.../tokens/{addr}/info",
        )
    )

    # --- info: token identity ------------------------------------------------
    coin_id = base_tok.get("coingecko_coin_id")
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


def data_gaps(checks: list) -> list:
    """Names of fail-level gates that could NOT be evaluated (passed=None).

    A pool with any entry here is reported as INCOMPLETE: it never fails a
    gate, but it also must not be presented as fully verified.
    """
    return [c.name for c in checks if c.level == FAIL and c.passed is None]
