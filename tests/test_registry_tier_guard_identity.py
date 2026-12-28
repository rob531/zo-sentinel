"""Drift guard x server identity (migration 0018): the live sample resolves aliases first.

The live site answers get_assessment for an alias with its canonical's assessment, so the guard must
judge a sampled alias against the canonical's registry tier and planner target, or every alias would
look like drift once the identity backfill lands. The full recompute stays per row."""
import importlib.util
import os

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_p = os.path.join(_ROOT, "tools", "rescore", "registry_tier_drift_guard.py")
_spec = importlib.util.spec_from_file_location("registry_tier_drift_guard_t", _p)
G = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(G)


class FakeCur:
    def __init__(self, rows=None, fail=False):
        self.rows, self.fail, self.sql = rows or [], fail, []

    def execute(self, sql, params=None):
        self.sql.append(sql)
        if self.fail and "server_identity" in sql:
            raise RuntimeError('relation "server_identity" does not exist')

    def fetchall(self):
        return self.rows


def test_alias_is_judged_against_its_canonical():
    live = {"alias1": "HIGH", "canon1": "HIGH"}
    cmap = {"alias1": "canon1", "canon1": "canon1"}
    r = G.compare_live(live, cmap, registry={"canon1": "HIGH"}, planned={"canon1": "HIGH"})
    assert r["mismatch"] == 0 and r["planner_vs_live_mismatch"] == 0 and r["aliases_resolved"] == 1


def test_alias_with_its_own_different_tier_is_not_drift():
    # The alias row keeps its own (different) stored tier; the live page shows the canonical's.
    live = {"alias1": "HIGH"}
    r = G.compare_live(live, {"alias1": "canon1"}, registry={"canon1": "HIGH", "alias1": "LOW"},
                       planned={"canon1": "HIGH", "alias1": "LOW"})
    assert r["mismatch"] == 0 and r["planner_vs_live_mismatch"] == 0


def test_real_drift_on_the_canonical_is_still_caught():
    r = G.compare_live({"alias1": "HIGH"}, {"alias1": "canon1"}, registry={"canon1": "MEDIUM"},
                       planned={"canon1": "MEDIUM"})
    assert r["mismatch"] == 1 and r["planner_vs_live_mismatch"] == 1
    assert r["examples"][0]["canonical"] == "canon1"


def test_hidden_is_skipped_but_held_back_yet_served_is_a_planner_mismatch():
    # x: the site hides it -> skipped. y: the planner holds it back (leave untouched) while the site
    # serves LOW -> the tower and Fly allowlists differ, which is a planner/live disagreement (r11-322;
    # this test used to assert 0 here, the blind spot that let 966 released x402 rows stay stale).
    r = G.compare_live({"x": None, "y": "LOW"}, {}, registry={"y": "LOW"}, planned={"y": None})
    assert r["hidden_skipped"] == 1 and r["mismatch"] == 0 and r["planner_vs_live_mismatch"] == 1


def test_canonical_map_resolves_from_server_identity(monkeypatch):
    monkeypatch.delenv("IDENTITY_RESOLVE", raising=False)
    cur = FakeCur(rows=[("a1", "c1", "HIGH")])
    assert G.canonical_map(cur, ["a1", "b2"]) == {"a1": "c1", "b2": "b2"}
    assert any("SAVEPOINT guard_identity" == s for s in cur.sql)


def test_canonical_map_fails_open_when_table_missing(monkeypatch):
    monkeypatch.delenv("IDENTITY_RESOLVE", raising=False)
    cur = FakeCur(fail=True)
    assert G.canonical_map(cur, ["a1", "b2"]) == {"a1": "a1", "b2": "b2"}
    assert "ROLLBACK TO SAVEPOINT guard_identity" in cur.sql


def test_canonical_map_fails_open_when_table_empty(monkeypatch):
    monkeypatch.delenv("IDENTITY_RESOLVE", raising=False)
    assert G.canonical_map(FakeCur(rows=[]), ["a1"]) == {"a1": "a1"}


def test_canonical_map_honours_the_kill_switch(monkeypatch):
    monkeypatch.setenv("IDENTITY_RESOLVE", "0")
    cur = FakeCur(rows=[("a1", "c1", "HIGH")])
    assert G.canonical_map(cur, ["a1"]) == {"a1": "a1"}
    assert not cur.sql


def test_live_lookups_are_paced_and_retried(monkeypatch):
    calls, slept = [], []

    def flaky(origin, sid, timeout=15.0):
        calls.append(sid)
        if len(calls) < 3:
            raise OSError("429 / connection reset")
        return "HIGH", True
    monkeypatch.setattr(G, "live_tier", flaky)
    assert G.live_tier_paced("https://x", "s1", sleep=slept.append) == ("HIGH", True)
    assert len(calls) == 3 and slept == [G.LIVE_PACE_S, G.LIVE_PACE_S + 2, G.LIVE_PACE_S + 4]


def test_live_lookup_gives_up_after_the_retries(monkeypatch):
    def down(origin, sid, timeout=15.0):
        raise OSError("down")
    monkeypatch.setattr(G, "live_tier", down)
    import pytest
    with pytest.raises(OSError):
        G.live_tier_paced("https://x", "s1", sleep=lambda s: None)


def test_guard_full_pass_has_its_own_longer_timeout():
    import inspect
    src = inspect.getsource(G.main)
    assert "full_timeout_s" in src and "B.STATEMENT_TIMEOUT_MS" not in src
