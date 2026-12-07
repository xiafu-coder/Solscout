"""Offline regression tests for SolScout's rule engine and reliability fixes.

Covers the findings of the 2026-12-06 external audit:
  1. included-map normalization (token attributes vs full resources),
  2. missing gate data no longer lets a pool pose as verified (INCOMPLETE),
  3. FDV gate behaves as documented (fail-level, n/a -> INCOMPLETE),
  4. 429/5xx are retried and surfaced, not silently swallowed,
  5. audit JSON filenames cannot collide within a minute.

And the findings of the 2026-12-07 external audit:
  6. missing h1/h24 transaction stats are data gaps, never fake PASS/FAIL,
  7. triggered info-level warnings are rendered as WARN in the brief,
  8. network-level errors (timeout/DNS/connection) degrade the auxiliary
     endpoints instead of crashing the scan loop (status 0 = no HTTP answer).

Run: python -m unittest discover -s tests -v   (no network, no API key)
"""

from __future__ import annotations

import json
import tempfile
import time
import unittest
from unittest import mock

from solscout.checks import FAIL, data_gaps, evaluate_pool, included_attrs
from solscout.cg import CoinGeckoClient
from solscout.scout import RunResult, save_run


RULES = {
    "network": "solana",
    "max_pool_age_hours": 24,
    "max_pool_age_hours_rule": 24,
    "min_liquidity_usd": 10000,
    "allowed_quote_tokens": ["SOL", "USDC", "USDT"],
    "min_unique_traders_h1": 10,
    "min_transactions_h1": 20,
    "no_sell_freeze_h24_buys_min": 20,
    "max_fdv_to_liquidity_ratio": 120,
    "warn_buy_sell_ratio_h24_low": 0.15,
    "warn_buy_sell_ratio_h24_high": 10.0,
    "warn_volume_to_liquidity_h24": 50.0,
    "max_top10_holders_pct": 70.0,
}


def make_pool(
    *,
    age_hours=2.0,
    liquidity="50000.0",
    fdv="150000.0",
    traders_h1=25,
    buys_h1=30,
    sells_h1=18,
    buys24=90,
    sells24=70,
    name="FOO / USDC",
    created_at=None,
):
    """A pool that passes every gate by default; kwargs punch holes in it.

    created_at defaults to `now - age_hours` so the pool-age gate can never
    time-bomb the suite: a hardcoded date would silently start failing the
    24h gate as the calendar moves past it (that is exactly what happened
    to the original hardcoded 2026-12-06 default on 2026-12-07).
    """
    if created_at is None:
        from datetime import datetime, timedelta, timezone

        dt = datetime.now(timezone.utc) - timedelta(hours=age_hours)
        created_at = dt.strftime("%Y-%m-%dT%H:%M:%SZ")
    attrs = {
        "name": name,
        "address": "PoolAddr1111111111111111111111111111111",
        "reserve_in_usd": liquidity,
        "fdv_usd": fdv,
        "pool_created_at": created_at,
        "transactions": {
            "h1": {"buys": buys_h1, "sells": sells_h1, "unique_traders": traders_h1},
            "h24": {"buys": buys24, "sells": sells24},
        },
        "volume_usd": {"h24": "22000.0"},
    }
    if liquidity is None:
        attrs["reserve_in_usd"] = None
    if fdv is None:
        attrs["fdv_usd"] = None
    return {
        "id": "solana_PoolAddr",
        "type": "pool",
        "attributes": attrs,
        "relationships": {
            "base_token": {"data": {"id": "solana_FooMint"}},
            "quote_token": {"data": {"id": "solana_USDCMint"}},
            "dex": {"data": {"id": "raydium"}},
        },
    }


def make_included_bare():
    """The shape megafilter_new_pools actually builds: id -> attributes."""
    return {
        "solana_FooMint": {"symbol": "FOO", "coingecko_coin_id": "foo-coin"},
        "solana_USDCMint": {"symbol": "USDC", "coingecko_coin_id": "usd-coin"},
        "raydium": {"name": "Raydium"},
    }


def make_included_full():
    """The shape the old buggy code assumed: id -> {attributes: ...}."""
    return {k: {"attributes": v} for k, v in make_included_bare().items()}


class IncludedMapTests(unittest.TestCase):
    def test_bare_attributes_shape_resolves_quote_symbol(self):
        included = make_included_bare()
        self.assertEqual(included_attrs(included, "solana_USDCMint")["symbol"], "USDC")

    def test_full_resource_shape_also_resolves(self):
        included = make_included_full()
        self.assertEqual(included_attrs(included, "solana_USDCMint")["symbol"], "USDC")

    def test_evaluate_pool_uses_included_quote_token(self):
        # Pool name deliberately lacks " / " so the old name-fallback could not
        # mask the broken mapping.
        pool = make_pool(name="FOO-WIN-USDC-pool")
        checks = evaluate_pool(pool, make_included_bare(), RULES, {})
        quote = next(c for c in checks if c.name == "quote token")
        self.assertEqual(quote.value, "USDC")
        self.assertTrue(quote.passed)

    def test_coin_mapped_note_uses_included_attributes(self):
        pool = make_pool()
        checks = evaluate_pool(pool, make_included_bare(), RULES, {})
        mapped = next(c for c in checks if c.name == "CoinGecko coin mapped")
        # "foo-coin" comes from the included map; the old broken mapping always
        # printed "not mapped yet" because it read .attributes off attributes.
        self.assertEqual(mapped.value, "foo-coin")


class ClassificationTests(unittest.TestCase):
    def test_fully_screened_pool_has_no_gaps(self):
        pool = make_pool()
        checks = evaluate_pool(pool, make_included_bare(), RULES, {})
        self.assertEqual(data_gaps(checks), [])

    def test_missing_liquidity_is_a_gap_not_a_pass(self):
        pool = make_pool(liquidity=None)
        checks = evaluate_pool(pool, make_included_bare(), RULES, {})
        self.assertIn("liquidity", data_gaps(checks))

    def test_missing_fdv_is_a_gap(self):
        pool = make_pool(fdv=None)
        checks = evaluate_pool(pool, make_included_bare(), RULES, {})
        self.assertIn("FDV sanity", data_gaps(checks))

    def test_missing_unique_traders_is_a_gap(self):
        pool = make_pool(traders_h1=None)
        checks = evaluate_pool(pool, make_included_bare(), RULES, {})
        self.assertIn("unique traders (1h)", data_gaps(checks))

    def test_pool_with_gaps_is_incomplete_not_watchlist(self):
        """Audit fix: a pool with unknown liquidity must not enter the
        watchlist — it goes to the INCOMPLETE bucket."""
        pool = make_pool(liquidity=None)
        checks = evaluate_pool(pool, make_included_bare(), RULES, {})
        hard_fails = [c for c in checks if c.level == FAIL and c.passed is False]
        gaps = data_gaps(checks)
        self.assertFalse(hard_fails)
        self.assertTrue(gaps)  # -> scout classifies as INCOMPLETE

    def test_bad_pool_still_dropped(self):
        pool = make_pool(liquidity="500.0")
        checks = evaluate_pool(pool, make_included_bare(), RULES, {})
        hard_fails = [c for c in checks if c.level == FAIL and c.passed is False]
        self.assertTrue(hard_fails)


class FakeResponse:
    def __init__(self, status_code, payload=None):
        self.status_code = status_code
        self._payload = payload or {}

    def json(self):
        return self._payload

    def raise_for_status(self):
        import requests

        if self.status_code >= 400:
            raise requests.HTTPError(f"HTTP {self.status_code}", response=self)


class FakeSession:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    def get(self, url, params=None, headers=None, timeout=None):
        self.calls.append(url)
        return self.responses.pop(0)


class RetryTests(unittest.TestCase):
    @mock.patch("solscout.cg.time.sleep", lambda s: None)
    def test_429_is_retried_then_succeeds(self):
        ok = FakeResponse(200, {"data": {"attributes": {}}})
        session = FakeSession([FakeResponse(429), FakeResponse(429), ok])
        client = CoinGeckoClient(api_key="test", session=session)
        data = client.get("/onchain/pools/megafilter")
        self.assertEqual(len(session.calls), 3)
        self.assertEqual([rec.status for rec in client.log], [429, 429, 200])
        self.assertIn("retry-2", client.log[-1].note)
        self.assertEqual(data["data"]["attributes"], {})

    @mock.patch("solscout.cg.time.sleep", lambda s: None)
    def test_persistent_429_raises_instead_of_hiding(self):
        session = FakeSession([FakeResponse(429)] * 3)
        client = CoinGeckoClient(api_key="test", session=session)
        with self.assertRaises(Exception):
            client.get("/onchain/pools/megafilter")

    @mock.patch("solscout.cg.time.sleep", lambda s: None)
    def test_auxiliary_endpoint_failure_keeps_status(self):
        session = FakeSession([FakeResponse(500)] * 3)
        client = CoinGeckoClient(api_key="test", session=session)
        self.assertIsNone(client.top_holders("solana", "addr"))
        self.assertEqual(client.holders_status, 500)


def make_result(pool=None):
    import solscout.scout as scout

    pool = pool or make_pool()
    checks = evaluate_pool(pool, make_included_bare(), RULES, {})
    hard_fails = [c for c in checks if c.level == FAIL and c.passed is False]
    screened = [
        scout.ScreenedPool(
            pool,
            make_included_bare(),
            checks,
            hard_fails,
            [c for c in checks if c not in hard_fails],
            {},
            data_gaps(checks),
        )
    ]
    return RunResult(
        started_at="2026-12-06 20:00:00 UTC",
        finished_at="2026-12-06 20:00:05 UTC",
        rules=RULES,
        screened=screened,
        watchlist=[s for s in screened if not s.hard_fails and not s.gaps],
        incomplete=[s for s in screened if not s.hard_fails and s.gaps],
        dropped=[s for s in screened if s.hard_fails],
        api_calls=1,
    )


class MissingTransactionsStatsTests(unittest.TestCase):
    """Audit fix: absent h1/h24 stats are data gaps, never fake verdicts.

    Before the fix the h24 gate turned a missing h24 block into
    "0 buys / 0 sells" and PASSED it, and the h1 gate turned missing data
    into a fake 0 and FAILED it — both wrong: unknown is not verified.
    """

    def _pool_without(self, window):
        pool = make_pool()
        del pool["attributes"]["transactions"][window]
        return pool

    def test_missing_h24_stats_is_a_gap_not_a_pass(self):
        pool = self._pool_without("h24")
        checks = evaluate_pool(pool, make_included_bare(), RULES, {})
        gate = next(c for c in checks if c.name == "two-sided trading (24h)")
        self.assertIsNone(gate.passed)
        self.assertEqual(gate.value, "h24 stats missing")
        self.assertIn("two-sided trading (24h)", data_gaps(checks))
        hard_fails = [c for c in checks if c.level == FAIL and c.passed is False]
        self.assertFalse(hard_fails)  # -> INCOMPLETE, never watchlist

    def test_missing_h1_stats_is_a_gap_not_a_fake_fail(self):
        pool = self._pool_without("h1")
        checks = evaluate_pool(pool, make_included_bare(), RULES, {})
        gate = next(c for c in checks if c.name == "transactions (1h)")
        self.assertIsNone(gate.passed)
        self.assertIn("transactions (1h)", data_gaps(checks))

    def test_missing_whole_transactions_block_is_all_gaps(self):
        pool = make_pool()
        del pool["attributes"]["transactions"]
        checks = evaluate_pool(pool, make_included_bare(), RULES, {})
        self.assertIn("transactions (1h)", data_gaps(checks))
        self.assertIn("two-sided trading (24h)", data_gaps(checks))

    def test_real_zero_h24_still_evaluates_normally(self):
        pool = make_pool(buys24=0, sells24=0)
        checks = evaluate_pool(pool, make_included_bare(), RULES, {})
        gate = next(c for c in checks if c.name == "two-sided trading (24h)")
        self.assertTrue(gate.passed)
        self.assertEqual(gate.value, "0 buys / 0 sells")

    def test_real_sell_freeze_still_fails(self):
        pool = make_pool(buys24=90, sells24=0)
        checks = evaluate_pool(pool, make_included_bare(), RULES, {})
        gate = next(c for c in checks if c.name == "two-sided trading (24h)")
        self.assertFalse(gate.passed)

    def test_pool_with_missing_h24_is_incomplete_not_watchlist(self):
        pool = self._pool_without("h24")
        checks = evaluate_pool(pool, make_included_bare(), RULES, {})
        hard_fails = [c for c in checks if c.level == FAIL and c.passed is False]
        self.assertFalse(hard_fails)
        self.assertTrue(data_gaps(checks))


class NetworkErrorTests(unittest.TestCase):
    """Audit fix: timeouts / connection errors must degrade an auxiliary
    endpoint to None + status marker, not crash the whole scan loop.
    Status 0 = the request never produced an HTTP response."""

    def _client_that_raises(self, exc):
        session = FakeSession([])
        session.get = mock.Mock(side_effect=exc)
        return CoinGeckoClient(api_key="test", session=session)

    def test_timeout_in_top_holders_returns_none_with_status_0(self):
        import requests

        client = self._client_that_raises(requests.Timeout("slow"))
        self.assertIsNone(client.top_holders("solana", "addr"))
        self.assertEqual(client.holders_status, 0)

    def test_connection_error_in_token_info_returns_none_with_status_0(self):
        import requests

        client = self._client_that_raises(requests.ConnectionError("boom"))
        self.assertIsNone(client.token_info("solana", "addr"))
        self.assertEqual(client.info_status, 0)

    def test_http_error_still_keeps_real_status(self):
        session = FakeSession([FakeResponse(503)] * 3)
        client = CoinGeckoClient(api_key="test", session=session)
        self.assertIsNone(client.token_info("solana", "addr"))
        self.assertEqual(client.info_status, 503)

    def test_network_failure_shown_as_network_error_in_check(self):
        pool = make_pool()
        extras = {"token_info": {}, "holders": None, "info_status": 0, "holders_status": 0}
        checks = evaluate_pool(pool, make_included_bare(), RULES, extras)
        holders = next(c for c in checks if c.name == "top-10 holders share")
        self.assertIn("network error", holders.value)
        social = next(c for c in checks if c.name == "social links")
        self.assertIn("network error", social.value)


class BriefWarningTests(unittest.TestCase):
    """Audit fix: an info check with passed=False used to be invisible in the
    rendered brief. A triggered warning must show up as WARN."""

    def _brief_for(self, pool):
        from solscout.brief import render_brief

        return render_brief(make_result(pool))

    def test_triggered_buy_sell_warning_is_rendered(self):
        pool = make_pool(buys24=120, sells24=3)  # ratio 40, threshold high=10
        checks = evaluate_pool(pool, make_included_bare(), RULES, {})
        triggered = [c for c in checks if c.level == "info" and c.passed is False]
        self.assertTrue(triggered)  # sanity: the engine really triggered it
        text = self._brief_for(pool)
        self.assertIn("WARN", text)
        self.assertIn("buy/sell balance (24h)", text)

    def test_na_notes_still_rendered(self):
        text = self._brief_for(make_pool())
        self.assertIn("n/a", text)
        self.assertIn("top-10 holders share", text)


class SaveRunTests(unittest.TestCase):
    def test_audit_json_filename_has_seconds(self):
        with tempfile.TemporaryDirectory() as tmp:
            p1 = save_run(make_result(), tmp, [])
            time.sleep(1.1)
            p2 = save_run(make_result(), tmp, [])
            self.assertNotEqual(p1, p2)
            with open(p1, "r", encoding="utf-8") as fh:
                payload = json.load(fh)
            self.assertIn("incomplete", payload)

    def test_brief_markdown_renders_incomplete_section(self):
        from solscout.brief import render_brief

        text = render_brief(make_result())
        self.assertIn("Incomplete", text)
        self.assertIn("INCOMPLETE", text)


if __name__ == "__main__":
    unittest.main()
