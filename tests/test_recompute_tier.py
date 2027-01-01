"""Tests for tools/recompute_tier.py: parity with the app's own rule functions on a grid of label
combinations, negative controls, and broken input landing on "incomplete", never on a tier.

Offline and deterministic. Fixtures are built inline. Undo: delete this file with the tool.
"""
import itertools
import json
import os
import subprocess
import sys
import types

os.environ.setdefault("DATABASE_URL", "sqlite://")

import pytest

import rating_evidence as R
import served_tier as S
import trust_gating_override as G
from tools import recompute_tier as T

PLAIN = "https://github.com/nobody-example/some-server"
VERIFIED = "https://github.com/stripe/agent-toolkit"
SQUAT = "https://github.com/g00gle/some-server"
REPORTED = "https://github.com/" + sorted(G.REPORTED_REPOS)[0]   # read from the app's own list
# url -> the facts a record would state about it
URL_FACTS = {
    PLAIN: dict(verified_publisher=False, impersonation_flag=False, named_report=False),
    VERIFIED: dict(verified_publisher=True, impersonation_flag=False, named_report=False),
    SQUAT: dict(verified_publisher=False, impersonation_flag=True, named_report=False),
    REPORTED: dict(verified_publisher=False, impersonation_flag=False, named_report=True),
}
OVERALLS = ("LOW", "MEDIUM", "HIGH", "CRITICAL", "high", "Critical", "UNKNOWN", "INFO", "", None,
            "garbage", " HIGH", "   ", 123, 1.5, True, ["HIGH"])
MAINTS = ("UNKNOWN_AUTHOR", "INDIVIDUAL", "ESTABLISHED", "VERIFIED", "established", None, 7,
          " ESTABLISHED", "VERIFIED ")   # the app does not trim this label, so neither may the tool
AXIS_VALUES = {
    "auth_strength": ("UNKNOWN", "OAUTH", None),
    "capability_breadth": (" unknown ", "NARROW"),   # trimmed and upper-cased before the compare
    "data_sensitivity": ("UNKNOWN", "INTERNAL"),
    "network_egress": ("UNKNOWN", "external"),
    "exploit_surface": ("UNKNOWN", " LIMITED ", ""),
}


@pytest.fixture(autouse=True)
def _floors_off(monkeypatch):
    monkeypatch.delenv("VERSION_FLOORS", raising=False)


def _labels(overall, maint, **axes):
    d = dict(axes)
    if overall is not None:
        d["overall_risk"] = overall
    if maint is not None:
        d["maintainer_trust"] = maint
    return d


def test_url_fixtures_mean_what_the_facts_say():
    for url, facts in URL_FACTS.items():
        g = G.trust_gate(url, "x", {"overall_risk": "HIGH"})
        assert g["masquerade_flag"] is facts["impersonation_flag"], url
        assert bool(g["report"]) is facts["named_report"], url
        assert (g["trust_basis"] or "").startswith("verified_publisher") is facts["verified_publisher"], url


def test_parity_with_served_tier_on_label_grid():
    n = 0
    for url, overall, maint in itertools.product(URL_FACTS, OVERALLS, MAINTS):
        labels = _labels(overall, maint)
        want = S.published_tier(url, "x", labels)
        got = T.recompute({"labels": labels, "facts": dict(URL_FACTS[url])})
        assert got["status"] == T.RECOMPUTED
        assert got["tier"] == want, (url, overall, maint, got["steps"])
        n += 1
    assert n == len(URL_FACTS) * len(OVERALLS) * len(MAINTS)


def test_parity_of_axis_count_with_rating_evidence():
    names = list(AXIS_VALUES)
    for combo in itertools.product(*AXIS_VALUES.values()):
        for maint, kind, readable, own, silent in itertools.product(
                ("UNKNOWN_AUTHOR", "INDIVIDUAL"), T.KINDS, (True, False),
                ([], ["auth_strength"], ["auth_strength", "maintainer_trust"]), ([], ["auth_strength"])):
            labels = _labels("MEDIUM", maint, **dict(zip(names, combo)))
            ev = R.assess(labels, "Reads notes." if readable else "", "x", kind, own, silent)
            facts = dict(kind=kind, has_description=readable, own_checks=own, no_reply=silent)
            assert T.axes_checked(labels, facts) == (ev["count"], ev["of"])
            got = T.recompute({"labels": labels, "facts": facts, "unrated_display": True})
            assert (got["tier"] == T.UNRATED) is ev["too_thin"]


def test_parity_with_the_apps_unrated_line(monkeypatch):
    """Through app.rating_view.published itself, with its two database reads replaced by values."""
    RV = pytest.importorskip("app.rating_view")
    monkeypatch.setenv(R.ENV_SWITCH, "1")
    state = {}
    monkeypatch.setattr(RV, "evidence_for", lambda db, reg, labels: R.assess(
        labels, "Reads notes.", "x", state["kind"], state["own"], []))
    monkeypatch.setattr(RV, "confirmed_fault", lambda db, sid: state["fault"])
    monkeypatch.setattr(RV, "known_record", lambda db, sid, *listing: False)
    thin = dict(auth_strength="UNKNOWN", capability_breadth="NARROW", exploit_surface="LIMITED")
    full = dict(thin, data_sensitivity="INTERNAL", network_egress="EXTERNAL")
    n = 0
    for url, overall, maint, axes, kind, own, fault in itertools.product(
            URL_FACTS, ("LOW", "HIGH", "CRITICAL", "UNKNOWN", None), ("UNKNOWN_AUTHOR", "ESTABLISHED"),
            (thin, full), ("package", "unconfirmed"), ([], ["auth_strength"]), (False, True)):
        state.update(kind=kind, own=own, fault=fault)
        labels = _labels(overall, maint, **axes)
        reg = types.SimpleNamespace(url=url, server_id="s", name="x", description="Reads notes.")
        want, _ = RV.published(None, reg, labels, S.published_tier(url, "x", labels))
        facts = dict(URL_FACTS[url], confirmed_critical_advisory=fault, kind=kind, has_description=True,
                     own_checks=own)
        got = T.recompute({"labels": labels, "facts": facts}, unrated_display=True)
        assert got["tier"] == want, (url, overall, maint, kind, own, fault, got["steps"])
        n += 1
    assert n == 640


# ---- negative controls: things that must NOT move a tier

def test_control_plain_listing_is_not_capped_or_raised():
    for t in T.TIERS:
        assert T.recompute({"labels": {"overall_risk": t, "maintainer_trust": "INDIVIDUAL"}})["tier"] == t


def test_control_cap_never_raises_and_never_touches_medium_or_low():
    for t in ("LOW", "MEDIUM"):
        r = T.recompute({"labels": {"overall_risk": t}, "facts": {"verified_publisher": True}})
        assert r["tier"] == t and not any("cap" in s for s in r["steps"])


def test_control_impersonation_flag_blocks_the_cap():
    r = T.recompute({"labels": {"overall_risk": "CRITICAL", "maintainer_trust": "VERIFIED"},
                     "facts": {"impersonation_flag": True}})
    assert r["tier"] == "CRITICAL"


def test_a_report_needs_no_overall_label():
    r = T.recompute({"labels": {"overall_risk": "UNKNOWN"}, "facts": {"named_report": True}})
    assert r["status"] == T.RECOMPUTED and r["tier"] == "CRITICAL"
    r = T.recompute({"labels": {"overall_risk": "UNKNOWN"}, "facts": {"named_report": False}})
    assert r["status"] == T.RECOMPUTED and r["tier"] is None


def test_control_unrated_bar_off_by_default_and_not_applied_at_sixty_percent():
    thin = {"labels": {"overall_risk": "MEDIUM"}, "facts": {"axes_checked": 1, "axes_that_apply": 6}}
    assert T.recompute(thin)["tier"] == "MEDIUM"
    assert T.recompute(thin, unrated_display=True)["tier"] == T.UNRATED
    at_bar = {"labels": {"overall_risk": "MEDIUM"}, "facts": {"axes_checked": 3, "axes_that_apply": 5}}
    assert T.recompute(at_bar, unrated_display=True)["tier"] == "MEDIUM"
    kept = {"labels": {"overall_risk": "MEDIUM"},
            "facts": {"axes_checked": 1, "axes_that_apply": 6, "confirmed_critical_advisory": True}}
    assert T.recompute(kept, unrated_display=True)["tier"] == "MEDIUM"


@pytest.mark.parametrize("tier", ["HIGH", "CRITICAL"])
def test_a_warning_is_never_withheld(tier):
    thin = {"labels": {"overall_risk": tier}, "facts": {"axes_checked": 0, "axes_that_apply": 6}}
    assert T.recompute(thin, unrated_display=True)["tier"] == tier
    assert T.recompute({**thin, "labels": {"overall_risk": "LOW"}}, unrated_display=True)["tier"] == T.UNRATED


# ---- broken input lands on incomplete, never on a tier

@pytest.mark.parametrize("record", [
    None, "HIGH", 7, [], {}, {"labels": "HIGH"}, {"labels": ["HIGH"]},
    {"labels": {"overall_risk": "HIGH"}, "facts": "none"},
    {"labels": {"overall_risk": "HIGH"}, "facts": {"verified_publisher": "yes"}},
    {"labels": {"overall_risk": "HIGH"}, "facts": {"named_report": 1}},
    {"labels": {"overall_risk": "HIGH"}, "unrated_display": "on"},
    {"labels": {"overall_risk": "HIGH"}, "unrated_display": True},                      # no counts
    {"labels": {"overall_risk": "HIGH"}, "unrated_display": True, "facts": {"axes_checked": 7, "axes_that_apply": 6}},
    {"labels": {"overall_risk": "HIGH"}, "unrated_display": True, "facts": {"axes_checked": 0, "axes_that_apply": 0}},
    {"labels": {"overall_risk": "HIGH"}, "unrated_display": True, "facts": {"axes_checked": True, "axes_that_apply": 6}},
    {"labels": {"overall_risk": "HIGH"}, "unrated_display": True, "facts": {"kind": "spaceship", "has_description": True}},
    {"labels": {"overall_risk": "HIGH"}, "unrated_display": True, "facts": {"kind": "open"}},
    {"labels": {"overall_risk": "HIGH"}, "unrated_display": True,
     "facts": {"kind": "open", "has_description": True, "own_checks": ["made_up_axis"]}},
    {"labels": {"overall_risk": "HIGH"}, "served_tier": 3},
])
def test_broken_record_is_incomplete_with_no_tier(record):
    r = T.recompute(record)
    assert r["status"] == T.INCOMPLETE and r["tier"] is None and r["comparison"] == T.NOT_COMPARED
    assert r["reason"]


def test_comparison_with_served_tier():
    base = {"labels": {"overall_risk": "CRITICAL"}, "facts": {"verified_publisher": True}}
    assert T.recompute(dict(base, served_tier="MEDIUM"))["comparison"] == T.SAME
    assert T.recompute(dict(base, served_tier="CRITICAL"))["comparison"] == T.DIFFERENT
    assert T.recompute(base)["comparison"] == T.NOT_COMPARED
    none = {"labels": {"overall_risk": "UNKNOWN"}, "served_tier": None}
    assert T.recompute(none)["comparison"] == T.SAME


def test_report_file_and_wording(tmp_path):
    src, out = tmp_path / "records.txt", tmp_path / "report.out"
    src.write_text("\n".join([
        json.dumps({"id": "a", "labels": {"overall_risk": "HIGH"}, "served_tier": "HIGH"}),
        "{not json",
        json.dumps({"id": "c", "labels": {"overall_risk": "LOW"}, "served_tier": "HIGH"}),
    ]))
    assert T.main(["--in", str(src), "--out", str(out), "--date", "2026-12-23"]) == 0
    rep = json.loads(out.read_text())
    assert rep["counts"] == {"records": 3, "recomputed": 2, "incomplete": 1, "same": 1, "different": 1,
                             "not_compared": 1}
    assert rep["generated_on"] == "2026-12-23" and "2026-12-23" in rep["summary"]
    assert "no listing was re-read" in rep["limits"]
    text = json.dumps(rep).lower()
    for word in ("malicious", "safe", "trusted", "verified ok", "all clear", "pass"):
        assert word not in text.replace("verified list", ""), word


def test_empty_input_is_not_an_all_clear(tmp_path):
    rep = T.build_report([], False, "nowhere", "2026-12-23")
    assert rep["counts"]["records"] == 0 and "says nothing about any rating" in rep["summary"]
    src, out = tmp_path / "e.txt", tmp_path / "o.out"
    src.write_text("[]")
    assert T.main(["--in", str(src), "--out", str(out)]) == 0
    assert T.main(["--in", str(tmp_path / "missing"), "--out", str(out)]) == 2


def test_vectors_are_deterministic_and_agree_with_recompute(tmp_path):
    a, b = T.vectors(), T.vectors()
    assert a == b and len(a) == 384
    assert all(T.recompute(v["record"])["tier"] == v["tier"] for v in a)
    assert {v["tier"] for v in a} == {None, "LOW", "MEDIUM", "HIGH", "CRITICAL", "UNRATED"}
    assert T.main(["--vectors", str(tmp_path / "v.out")]) == 0


def test_program_is_dependency_free():
    """Runs as a bare script with site-packages and the repo off the path, and imports only stdlib."""
    path = T.__file__
    code = ("import sys, runpy; before=set(sys.modules); m=runpy.run_path(%r); "
            "new={n.split('.')[0] for n in set(sys.modules)-before}; "
            "bad=new-set(sys.stdlib_module_names)-{'<run_path>'}; print(sorted(bad)); "
            "print(m['recompute']({'labels':{'overall_risk':'HIGH'}})['tier'])" % path)
    p = subprocess.run([sys.executable, "-I", "-S", "-c", code], capture_output=True, text=True, cwd="/")
    assert p.returncode == 0, p.stderr
    assert p.stdout.split("\n")[:2] == ["[]", "HIGH"]


# ---- added in review

@pytest.mark.parametrize("record", [
    {"labels": {"overall_risk": "CRITICAL"}, "facts": {"named_reprot": True}},           # misspelt fact
    {"labels": {"overall_risk": "HIGH"}, "facts": {"impersonation": True, "verified_publisher": True}},
    {"labels": {"overall_risk": "HIGH"}, "unrated_dispaly": True, "facts": {"axes_checked": 0, "axes_that_apply": 6}},
    {"labels": {"overall_risk": "HIGH"}, "served": "LOW"},
])
def test_misspelt_key_is_incomplete_not_silently_ignored(record):
    r = T.recompute(record)
    assert r["status"] == T.INCOMPLETE and r["tier"] is None and "not a known" in r["reason"]


def test_repeated_json_key_is_incomplete_not_last_one_wins():
    for text in ('{"labels": {"overall_risk": "CRITICAL"}, "labels": {"overall_risk": "LOW"}}',
                 '[{"labels": {"overall_risk": "CRITICAL", "overall_risk": "LOW"}}]',
                 '{"labels": {"overall_risk": "CRITICAL"}, "facts": {"named_report": true, "named_report": false}}'):
        records, _ = T.read_records(text)
        rep = T.build_report(records, False, "s", "2026-12-23")
        assert rep["counts"]["incomplete"] == 1 and rep["counts"]["recomputed"] == 0, text
        assert rep["results"][0]["tier"] is None


def test_deeply_nested_input_does_not_crash():
    for text in ("[" * 200000, '{"labels": ' * 100000, "x\n" + "[" * 200000):
        records, bad = T.read_records(text)
        rep = T.build_report(records, False, "s", "2026-12-23")
        assert rep["counts"]["records"] >= 1 and rep["counts"]["recomputed"] == 0
