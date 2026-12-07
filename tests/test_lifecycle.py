"""Offline tests for the pool lifecycle monitor and the honest discovery
scope (B1/B2/B4 of the 2026-12-07 spec). No network, no API key.

Run: python -m unittest discover -s tests -v
"""

from __future__ import annotations

import json
import os
import tempfile
import unittest

from solscout import lifecycle
from solscout.brief import render_brief
from solscout.checks import FAIL_GATE_NAMES, evaluate_pool
from solscout.scout import RunResult, ScreenedPool, run_scan

from test_checks import RULES, make_included_bare, make_pool


def screened_pool(age_hours=2.0, **pool_kwargs) -> ScreenedPool:
    """A ScreenedPool that passed everything (default make_pool) or the
    punched-hole variant; checks are precomputed for realism.

    created_at is anchored to T0 (the synthetic 'now' used across these
    tests) minus age_hours, so pool age stays deterministic no matter what
    the wall clock says. An explicit created_at kwarg still wins.
    """
    created = pool_kwargs.pop("created_at", None)
    if created is None:
        from datetime import datetime, timedelta, timezone

        created = (
            datetime.fromtimestamp(T0, tz=timezone.utc) - timedelta(hours=age_hours)
        ).strftime("%Y-%m-%dT%H:%M:%SZ")
    pool = make_pool(created_at=created, **pool_kwargs)
    checks = evaluate_pool(pool, make_included_bare(), RULES, {})
    hard_fails = [c for c in checks if c.level == "fail" and c.passed is False]
    notes = [c for c in checks if not (c.level == "fail" and c.passed is False)]
    from solscout.checks import data_gaps

    return ScreenedPool(pool, make_included_bare(), checks, hard_fails, notes, {}, data_gaps(checks))


def make_result(watchlist=(), incomplete=(), dropped=(), run_id="run-1") -> RunResult:
    return RunResult(
        started_at="2026-12-07 03:00:00 UTC",
        finished_at="2026-12-07 03:00:10 UTC",
        rules=dict(RULES),
        screened=list(watchlist) + list(incomplete) + list(dropped),
        watchlist=list(watchlist),
        incomplete=list(incomplete),
        dropped=list(dropped),
        api_calls=0,
        run_id=run_id,
    )


T0 = 1_800_000_000.0  # fixed epoch for deterministic checkpoints


class DiscoveryCounterTests(unittest.TestCase):
    """B1: the report must disclose the bounded discovery scope."""

    class FakeClient:
        """Duck-typed client: 25 pools on page 1 (dedupe to 23), 20 on page 2."""

        def __init__(self):
            self.log = []
            self.pages_fetched_last = 2
            self.info_status = None
            self.holders_status = None

        def megafilter_new_pools(self, networks, max_age_hours, pages):
            pools = []
            for i in range(25):
                p = make_pool(name=f"P{i} / USDC")
                p["id"] = f"solana_Pool{i}"
                pools.append(p)
            # 2 duplicates + a cheap pool that must fall out of top-N
            dup1, dup2 = make_pool(name="Dup / USDC"), make_pool(name="Dup / USDC")
            dup1["id"] = dup2["id"] = "solana_Dup"
            cheap = make_pool(name="Cheap / USDC", liquidity="500.0")
            cheap["id"] = "solana_Cheap"
            pools += [dup1, dup2, cheap]
            return pools, make_included_bare()

        def token_info(self, network, addr):
            self.log.append("info")
            self.info_status = 200
            return {}

        def top_holders(self, network, addr):
            self.log.append("holders")
            self.holders_status = 200
            return None

    def test_run_scan_reports_bounded_scope(self):
        client = self.FakeClient()
        # 28 raw -> 26 unique (dupes collapse); top-3 deep-screened.
        result = run_scan(client, dict(RULES), pages=2, top=3)
        self.assertEqual(result.pages_requested, 2)
        self.assertEqual(result.pages_fetched, 2)
        self.assertGreaterEqual(result.raw_pools, result.unique_pools)
        self.assertEqual(result.deep_screened, min(3, result.unique_pools))
        self.assertEqual(
            result.not_screened, result.unique_pools - result.deep_screened
        )
        self.assertTrue(result.run_id.startswith("run-"))
        d = result.as_dict()["discovery"]
        self.assertEqual(d["deep_screened"], result.deep_screened)

    def test_run_scan_dedupes_and_cuts_off_by_liquidity(self):
        class DistinctClient(self.FakeClient):
            def megafilter_new_pools(self, networks, max_age_hours, pages):
                pools = []
                for i in range(5):
                    p = make_pool(name=f"P{i} / USDC", liquidity=str(50_000 - i * 10_000))
                    p["id"] = f"solana_Pool{i}"
                    pools.append(p)
                return pools, make_included_bare()

        result = run_scan(DistinctClient(), dict(RULES), pages=2, top=3)
        self.assertEqual(result.raw_pools, 5)
        self.assertEqual(result.unique_pools, 5)
        self.assertEqual(result.deep_screened, 3)
        self.assertEqual(result.not_screened, 2)
        self.assertEqual(result.cutoff_liquidity, 30_000.0)  # 50k,40k,30k kept

    def test_brief_renders_scope_counters_and_gate_terminology(self):
        client = self.FakeClient.__new__(self.FakeClient)
        client.__init__()
        result = run_scan(client, dict(RULES), pages=2, top=3)
        text = render_brief(result)
        self.assertIn("Discovery scope (bounded, disclosed)", text)
        self.assertIn("NOT deep-screened", text)
        self.assertIn("7 fail-level gates", text)
        self.assertIn("Pool lifecycle", text)
        # The old oversell must never come back:
        self.assertNotIn("watches every new", text.lower())
        self.assertNotIn("-parameter ruleset", text)


class GateNamesTests(unittest.TestCase):
    """B4: one canonical count — 7 fail-level gates, stable names."""

    def test_engine_emits_exactly_the_documented_fail_gates(self):
        checks = evaluate_pool(make_pool(), make_included_bare(), RULES, {})
        fail_names = [c.name for c in checks if c.level == "fail"]
        self.assertEqual(fail_names, list(FAIL_GATE_NAMES))
        self.assertEqual(len(FAIL_GATE_NAMES), 7)

    def test_ruleset_yaml_matches_gate_count(self):
        # The shipped ruleset must carry one threshold per fail gate
        # (7 fail-level thresholds) + 4 info-level thresholds.
        import solscout.scout as scout

        rules = scout.load_ruleset()  # packaged ruleset.yml
        fail_keys = [
            "max_pool_age_hours_rule", "min_liquidity_usd", "allowed_quote_tokens",
            "min_unique_traders_h1", "min_transactions_h1",
            "no_sell_freeze_h24_buys_min", "max_fdv_to_liquidity_ratio",
        ]
        for k in fail_keys:
            self.assertIn(k, rules)
        info_keys = [k for k in rules if k.startswith("warn_")] + ["max_top10_holders_pct"]
        self.assertEqual(len(info_keys), 4)


class LifecycleStateTests(unittest.TestCase):
    def _write_state(self, state, path):
        lifecycle.save_state(state, path)

    def test_first_run_records_provenance_no_signals(self):
        sp = screened_pool()
        state = {}
        lifecycle.observe_run(make_result([sp], run_id="run-1"), state, "run-1", now=T0)
        self.assertEqual(len(state), 1)
        rec = state["solana_PoolAddr"]
        self.assertEqual(rec["first_seen_run"], "run-1")
        self.assertEqual(rec["runs_seen"], 1)
        self.assertEqual(rec["observations"][0]["liquidity_usd"], 50000.0)
        self.assertIn("gecko_link", rec)
        sigs = lifecycle.evaluate_signals(state, "run-1", now=T0)
        self.assertEqual(sigs, [])

    def test_checkpoint_below_threshold_no_signal(self):
        sp = screened_pool()
        state = {}
        lifecycle.observe_run(make_result([sp]), state, "run-1", now=T0)
        # 30 minutes later, liquidity unchanged -> 1h checkpoint not crossed
        sp2 = screened_pool()
        lifecycle.observe_run(make_result([sp2], run_id="run-2"), state, "run-2", now=T0 + 1800)
        sigs = lifecycle.evaluate_signals(state, "run-2", now=T0 + 1800)
        self.assertEqual(sigs, [])
        self.assertEqual(state["solana_PoolAddr"]["checkpoints_fired"], [])

    def test_liquidity_drop_fires_once_at_1h_checkpoint(self):
        sp = screened_pool()  # liquidity 50k
        state = {}
        lifecycle.observe_run(make_result([sp]), state, "run-1", now=T0)
        sp2 = screened_pool(liquidity="15000.0")  # -70%
        lifecycle.observe_run(make_result([sp2], run_id="run-2"), state, "run-2", now=T0 + 7200)
        sigs = lifecycle.evaluate_signals(state, "run-2", now=T0 + 7200)
        drops = [s for s in sigs if s["kind"] == "liquidity_drop"]
        self.assertEqual(len(drops), 1)
        self.assertEqual(drops[0]["checkpoint"], "1h")
        self.assertIn("-70%", drops[0]["detail"])
        self.assertIn("since the first observation", drops[0]["detail"])
        # Re-evaluating the same run must not duplicate the signal
        sigs2 = lifecycle.evaluate_signals(state, "run-2", now=T0 + 7200)
        self.assertEqual([s for s in sigs2 if s["kind"] == "liquidity_drop"], [])

    def test_volume_spike_and_trader_collapse_fire(self):
        sp = screened_pool()  # volume 22k, traders 25
        state = {}
        lifecycle.observe_run(make_result([sp]), state, "run-1", now=T0)
        # volume 6x, traders 40 -> 5 (12.5% of base)
        sp2 = screened_pool(traders_h1=5)
        sp2.pool["attributes"]["volume_usd"]["h24"] = "150000.0"
        lifecycle.observe_run(make_result([sp2], run_id="run-2"), state, "run-2", now=T0 + 7_000)
        sigs = lifecycle.evaluate_signals(state, "run-2", now=T0 + 7_000)
        kinds = {s["kind"] for s in sigs}
        self.assertIn("volume_spike", kinds)
        self.assertIn("trader_collapse", kinds)

    def test_sell_imbalance_fires(self):
        sp = screened_pool()
        state = {}
        lifecycle.observe_run(make_result([sp]), state, "run-1", now=T0)
        sp2 = screened_pool(buys24=20, sells24=300)  # ratio 0.067 < 0.15
        lifecycle.observe_run(make_result([sp2], run_id="run-2"), state, "run-2", now=T0 + 7_000)
        sigs = lifecycle.evaluate_signals(state, "run-2", now=T0 + 7_000)
        self.assertIn("sell_imbalance", {s["kind"] for s in sigs})

    def test_not_seen_reported_once_per_episode(self):
        sp = screened_pool()
        state = {}
        lifecycle.observe_run(make_result([sp]), state, "run-1", now=T0)
        # run-2 without the pool
        sigs = lifecycle.evaluate_signals(state, "run-2", now=T0 + 60)
        self.assertIn("not_seen", {s["kind"] for s in sigs})
        # run-3 still without it -> no new not_seen signal
        sigs3 = lifecycle.evaluate_signals(state, "run-3", now=T0 + 120)
        self.assertNotIn("not_seen", {s["kind"] for s in sigs3})
        # pool returns in run-4, disappears in run-5 -> reported again
        lifecycle.observe_run(make_result([screened_pool()], run_id="run-4"), state, "run-4", now=T0 + 180)
        lifecycle.evaluate_signals(state, "run-4", now=T0 + 180)
        sigs5 = lifecycle.evaluate_signals(state, "run-5", now=T0 + 240)
        self.assertIn("not_seen", {s["kind"] for s in sigs5})

    def test_aged_out_fires_once_and_wording_is_honest(self):
        sp = screened_pool(age_hours=30)  # 30h old at T0
        state = {}
        lifecycle.observe_run(make_result([sp]), state, "run-1", now=T0)
        sigs = lifecycle.evaluate_signals(state, "run-1", now=T0)
        aged = [s for s in sigs if s["kind"] == "aged_out"]
        self.assertEqual(len(aged), 1)
        self.assertIn("by design", aged[0]["detail"])
        self.assertIn("not a disappearance", aged[0]["detail"])
        sigs2 = lifecycle.evaluate_signals(state, "run-2", now=T0 + 60)
        self.assertNotIn("aged_out", {s["kind"] for s in sigs2})

    def test_state_round_trip_and_corrupt_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "lifecycle.json")
            state = {}
            lifecycle.observe_run(make_result([screened_pool()]), state, "run-1", now=T0)
            lifecycle.save_state(state, path)
            loaded = lifecycle.load_state(path)
            self.assertIn("solana_PoolAddr", loaded)
            self.assertEqual(loaded["solana_PoolAddr"]["first_seen_run"], "run-1")
            with open(path, "w", encoding="utf-8") as fh:
                fh.write("{broken json")
            self.assertEqual(lifecycle.load_state(path), {})

    def test_observations_bounded(self):
        sp = screened_pool()
        state = {}
        for i in range(20):
            lifecycle.observe_run(
                make_result([screened_pool()], run_id=f"run-{i}"), state, f"run-{i}",
                now=T0 + i * 60,
            )
        self.assertLessEqual(
            len(state["solana_PoolAddr"]["observations"]), lifecycle.MAX_OBSERVATIONS
        )

    def test_observe_and_evaluate_cli_wiring(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "lifecycle.json")
            result = make_result([screened_pool()], run_id="run-1")
            sigs = lifecycle.observe_and_evaluate(result, path, now=T0)
            self.assertEqual(sigs, [])
            self.assertTrue(os.path.exists(path))
            # second run within checkpoint: no signals, state persists
            result2 = make_result([screened_pool()], run_id="run-2")
            sigs2 = lifecycle.observe_and_evaluate(result2, path, now=T0 + 600)
            self.assertEqual(sigs2, [])
            state = lifecycle.load_state(path)
            self.assertEqual(state["solana_PoolAddr"]["runs_seen"], 2)

    def test_brief_renders_lifecycle_signals_honestly(self):
        result = make_result([screened_pool()], run_id="run-1")
        result.lifecycle_signals = [{
            "pool_id": "solana_PoolAddr", "label": "FOO / USDC",
            "kind": "liquidity_drop", "checkpoint": "1h",
            "detail": "liquidity $50.0k → $15.0k (-70% since the first observation)",
            "first_seen_at": "2026-12-07 03:00:00 UTC",
            "last_seen_at": "2026-12-07 04:00:00 UTC",
            "run_id": "run-2",
        }]
        text = render_brief(result)
        self.assertIn("Pool lifecycle — observed changes across runs", text)
        self.assertIn("`liquidity_drop` at the 1h checkpoint", text)
        self.assertIn("NOT trading advice", text)


if __name__ == "__main__":
    unittest.main()
