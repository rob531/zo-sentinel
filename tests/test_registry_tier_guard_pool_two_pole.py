"""r11-322 two-pole: the tower's serving allowlist follows Fly's, and the drift guard can see it
when it does not.

On 2026-12-22 Fly's SERVING_FULL_MODEL_ALLOWLIST gained v6c_x402_hybrid, but the tower copy
(tools/rescore/serving_allowlist.txt) did not. The hourly sync then picked each released x402
server's newest NON-hybrid version, so served_tier.is_hidden() said "held back" and the row was
never written: 966 registry tiers disagreed with the page. The guard could not see it: its planner
reads the same file, compare_live skipped every planner-held row, and a uniform sample of 200 holds
about one pool member.

RED on origin/main: the allowlist has no v6c_x402_hybrid; compare_live counts a held-but-served row
as 0; sample() takes no pool stratum. GREEN on the fix. Controls: a held row the site also hides is
still skipped, and an ordinary agreeing row is still 0."""
import random
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools" / "rescore"))
sys.path.insert(0, str(ROOT))

import apply_risk_tier_backfill as B  # noqa: E402
import registry_tier_drift_guard as G  # noqa: E402
import served_tier as ST  # noqa: E402

LABELS = {"overall_risk": "CRITICAL", "maintainer_trust": "MEDIUM"}
X402 = ("x402-pay", "an x402 payments server", "https://example.com/x402")


def test_tower_allowlist_serves_the_hybrid(monkeypatch):
    monkeypatch.delenv("SERVING_FULL_MODEL_ALLOWLIST", raising=False)
    assert "v6c_x402_hybrid" in (B._allowlist() or [])


def test_released_x402_row_is_planned_at_its_served_tier(monkeypatch):
    """With the hybrid as the newest allowed version the planner writes the published tier, not None."""
    target, change = B.plan_row("s1", *X402, "HIGH", "v6c_x402_hybrid", "CRITICAL", "MEDIUM")
    assert target == ST.published_tier(X402[2], X402[0], LABELS)
    assert change == ("s1", "HIGH", target)


def test_held_but_served_counts_as_planner_mismatch():
    out = G.compare_live({"s1": "CRITICAL"}, {"s1": "s1"}, {"s1": "HIGH"}, {"s1": None})
    assert out["planner_vs_live_mismatch"] == 1
    assert out["planner_examples"][0]["planner"] == "held_back"
    assert out["mismatch"] == 1


def test_control_held_and_hidden_is_still_skipped():
    out = G.compare_live({"s1": None}, {"s1": "s1"}, {"s1": "HIGH"}, {"s1": None})
    assert out == {**out, "mismatch": 0, "planner_vs_live_mismatch": 0, "hidden_skipped": 1}


def test_control_agreeing_row_and_missing_registry_row():
    out = G.compare_live({"a": "LOW", "b": "HIGH"}, {"a": "a", "b": "b"}, {"a": "LOW"}, {"a": "LOW"})
    assert out["planner_vs_live_mismatch"] == 0      # b has no registry row: not a planner verdict
    assert out["mismatch"] == 1                       # registry None != HIGH, as before


class _Cur:
    def __init__(self, uniform, registry):
        self.uniform, self.registry, self._rows = uniform, registry, []

    def execute(self, sql, params=None):
        if "TABLESAMPLE" in sql:
            self._rows = [(u,) for u in self.uniform]
        elif "ILIKE" in sql:
            self._rows = [(sid, n, d, u) for sid, (n, d, u) in self.registry.items()]
        else:
            self._rows = []

    def fetchall(self):
        return self._rows


class _Conn:
    def __init__(self, cur):
        self.cur = cur

    def cursor(self):
        return self.cur


def test_sample_draws_a_pool_stratum(monkeypatch):
    registry = {"p1": X402, "p2": ("ap2 agent", "agent payments protocol", "https://e.com/ap2"),
                "n1": ("commerce-ish", "an online shop", "https://e.com/shop")}   # superset hit, not pool
    uniform = ["u%d" % i for i in range(30)]
    seen = []
    monkeypatch.setattr(G, "live_tier_paced", lambda origin, sid: (seen.append(sid) or ("LOW", True)))
    monkeypatch.setattr(G, "canonical_map", lambda cur, ids: {s: s for s in ids})
    monkeypatch.setattr(B, "_allowlist", lambda: None)
    out = G.sample(_Conn(_Cur(uniform, registry)), 10, "https://x", pool_n=5)
    assert out["pool_checked"] == 2
    assert {"p1", "p2"} <= set(seen) and "n1" not in seen
    assert out["checked"] - out["pool_checked"] == 10


def test_pool_ids_zero_and_exact_rule():
    cur = _Cur([], {"p1": X402, "n1": ("shop", "commerce", "https://e.com")})
    assert G.pool_ids(cur, 0) == []
    assert G.pool_ids(cur, 5, rng=random.Random(1)) == ["p1"]
