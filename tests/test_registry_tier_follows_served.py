"""REGISTRY-TIER-RESYNC (2026-12-13): mcp_server_registry.risk_tier is a cache of the SERVED tier.

The bug these lock out: the registry writer stamped tiers from one pinned model_version (v3.0) with its
own rule and no trust cap, while the page derived its tier from the newest model_version + trust_gate.
63,155 rows disagreed. Both paths now call served_tier; these tests pin that.
"""
import importlib.util
import inspect
import os

import served_tier as ST

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_p = os.path.join(_ROOT, "tools", "rescore", "apply_risk_tier_backfill.py")
_spec = importlib.util.spec_from_file_location("rescore_tier_backfill", _p)
B = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(B)


def row(sid="s1", name="demo/server", desc="reads files", url="https://github.com/demo/server",
        current="unassessed", mv="v5_lifecycle_20261024", overall="HIGH", maint=None):
    return (sid, name, desc, url, current, mv, overall, maint)


# ---------------------------------------------------------------- the derivation itself
def test_published_tier_is_raw_label_for_unverified_publisher():
    assert ST.published_tier("https://github.com/some-rando/tool", "tool", {"overall_risk": "CRITICAL"}) == "CRITICAL"


def test_verified_publisher_is_capped_to_medium_in_both_paths():
    labels = {"overall_risk": "CRITICAL"}
    assert ST.published_tier("https://github.com/azure/azure-mcp", "Azure MCP", labels) == "MEDIUM"
    t, ch = B.plan_row(*row(url="https://github.com/azure/azure-mcp", name="Azure MCP", overall="CRITICAL",
                            current="CRITICAL"))
    assert t == "MEDIUM" and ch == ("s1", "CRITICAL", "MEDIUM")


def test_no_score_means_unassessed():
    assert ST.registry_target(None, {}, "u", "n", "d") == ST.UNASSESSED
    t, ch = B.plan_row(*row(mv=None, overall=None, current="HIGH"))
    assert ch == ("s1", "HIGH", "unassessed")


def test_unrecognised_label_is_not_a_tier():
    assert ST.published_tier("https://github.com/a/b", "b", {"overall_risk": "banana"}) is None
    assert ST.registry_target("v5", {"overall_risk": "banana"}, "https://github.com/a/b", "b", "") == ST.UNASSESSED


def test_newest_version_wins_over_a_pinned_one():
    # the 12-08 regression: registry held the v3.0 tier while the page served the newer v5 label
    t, ch = B.plan_row(*row(current="MEDIUM", mv="v5_lifecycle_20261024", overall="HIGH"))
    assert ch == ("s1", "MEDIUM", "HIGH")


def test_no_escalation_override():
    # the page has no escalated-CRITICAL override, so the cache must not have one either
    assert ST.registry_target("v5", {"overall_risk": "HIGH"}, "https://github.com/x/y", "y", "") == "HIGH"


# ---------------------------------------------------------------- held-back payments pool
def test_held_back_pool_is_never_touched():
    t, ch = B.plan_row(*row(name="x402-weather", desc="pay per call", current="HIGH", overall="LOW"))
    assert t is None and ch is None


def test_hybrid_released_payment_server_follows_its_served_tier():
    t, ch = B.plan_row(*row(name="x402-weather", desc="pay per call", current="unassessed",
                            mv="v6c_x402_hybrid", overall="HIGH"))
    assert ch == ("s1", "unassessed", "HIGH")


def test_held_back_regex_unchanged_from_the_page():
    assert ST.held_back("x402-weather", "pay per call", None)
    assert ST.held_back("shop", "Agentic commerce checkout", None)
    assert not ST.held_back("filesystem", "read files", None)


# ---------------------------------------------------------------- idempotence + rollback
def test_second_run_writes_zero_rows():
    rows = [row("a", current="MEDIUM", overall="HIGH"), row("b", current="HIGH", overall="HIGH"),
            row("c", current="unassessed", mv=None, overall=None),
            row("d", current="high", overall="HIGH"),                     # lowercase IS a change
            row("e", name="x402 pay", current="LOW", overall="CRITICAL")]  # held back
    changes, st = B.plan(rows)
    assert [c[0] for c in changes] == ["a", "d"]
    assert st["held_back_untouched"] == 1 and st["unchanged"] == 2
    applied = {sid: new for sid, _, new in changes}
    rows2 = [r[:4] + (applied.get(r[0], r[4]),) + r[5:] for r in rows]
    changes2, _ = B.plan(rows2)
    assert changes2 == []


def test_rollback_sql_restores_only_rows_still_holding_our_value():
    sql = B.rollback_sql([("a'b", "MEDIUM", "HIGH"), ("c", None, "unassessed")])
    assert "SET risk_tier = 'MEDIUM' WHERE server_id = 'a''b' AND risk_tier IS NOT DISTINCT FROM 'HIGH'" in sql
    assert "SET risk_tier = NULL WHERE server_id = 'c'" in sql
    assert sql.startswith("-- rollback") and "COMMIT;" in sql


def test_model_version_argument_is_ignored():
    a = B.parse_args(["--dsn-file", "x", "--model-version", "v3.0_40974559"])
    assert a.model_version == "v3.0_40974559" and not a.apply
    assert "model_version = %s" not in B._SELECT      # no pinned-version filter in the read


# ---------------------------------------------------------------- one derivation, both paths
def test_public_page_uses_the_shared_derivation():
    from app import public_pages as P
    src = inspect.getsource(P.load_public_view)
    assert "_served.published_tier(" in src
    assert "published_overall_risk" not in src          # no second copy of the rule on the page
    assert P.HELD_BACK_RE is ST.HELD_BACK_RE and P.HYBRID_MODEL_VERSIONS is ST.HYBRID_MODEL_VERSIONS


def test_weekly_rescore_runs_this_backfill():
    src = open(os.path.join(_ROOT, "tools", "rescore", "weekly_rescore_lib", "complete.py"), encoding="utf-8").read()
    assert 'HERE / "apply_risk_tier_backfill.py"' in src


def test_served_tier_module_ships_in_the_image():
    df = open(os.path.join(_ROOT, "Dockerfile"), encoding="utf-8").read()
    assert " served_tier.py " in df


# ---------------------------------------------------------------- Argon QA-20261213T181233Z-20520 conditions
def test_lowercase_registry_value_is_rewritten_because_readers_compare_literally():
    # sitemap_shards uses upper(risk_tier) but other readers use IN ('LOW','MEDIUM') literally
    t, ch = B.plan_row(*row(current="medium", overall="MEDIUM"))
    assert ch == ("s1", "medium", "MEDIUM")


def test_newest_version_pick_has_the_same_deterministic_tie_break_on_both_paths():
    import verdict_breakdown_api as V
    src = inspect.getsource(V._latest_model_version)
    assert "scored_at.desc().nulls_last()" in src and "model_version.desc()" in src
    assert "scored_at DESC NULLS LAST, s.model_version DESC" in B._SELECT


def test_held_back_server_with_no_servable_score_is_left_untouched_like_the_page():
    # Live: an x402 pool server whose only score is off the serving allowlist is shown as
    # under_recalibration (held_back is checked before status), so the sync must not touch it.
    target, change = B.plan_row("x1", "x402-pay-gateway", "x402 payments", "https://github.com/a/x402-pay",
                                "HIGH", None, None, None)
    assert target is None and change is None
def test_allowlist_is_one_checked_in_setting_env_overrides(tmp_path, monkeypatch):
    f = tmp_path / "a.txt"
    f.write_text("# c\nv3.0_x\n\nv5_y  # note\nv3.0_x\n", encoding="utf-8")
    assert B._allowlist_from_file(f) == ["v3.0_x", "v5_y"]
    assert B._allowlist_from_file(tmp_path / "missing.txt") is None
    monkeypatch.delenv("SERVING_FULL_MODEL_ALLOWLIST", raising=False)
    assert B._allowlist() == B._allowlist_from_file()
    assert {"v3.0_40974559", "v3.4_4971edc314ed", "v5_lifecycle_20261024", "v6c_x402_hybrid"} == set(B._allowlist())
    monkeypatch.setenv("SERVING_FULL_MODEL_ALLOWLIST", "v9_z")
    assert B._allowlist() == ["v9_z"]


def test_allowlist_file_never_changes_what_fly_serves(monkeypatch):
    # The Fly app's serving read uses serving_model_allowlist() (env only). The checked-in file is read
    # only by the tower tools, so with the env unset Fly stays unfiltered whatever the file says.
    from serving_model_allowlist import serving_model_allowlist
    monkeypatch.delenv("SERVING_FULL_MODEL_ALLOWLIST", raising=False)
    assert B._allowlist_from_file() is not None
    assert serving_model_allowlist() is None
    src = open(os.path.join(_ROOT, "serving_model_allowlist.py"), encoding="utf-8").read()
    assert "serving_allowlist.txt" not in src
