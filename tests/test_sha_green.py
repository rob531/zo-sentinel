"""Tests for tools/sha_green.py -- specifically the REQUIRED-set resolver (FU-206).

These are network-free by construction: `classify_protection` is a pure function
of the branch-protection payload, which is exactly why it was split out of the
`gh api` call. CI can therefore enforce the property that matters without CI
depending on the live protection settings it is asserting about.

THE PROPERTY THESE TESTS EXIST TO PROTECT is not "the seven names are right" --
that changes, in the GitHub UI, outside this repo, which is the whole reason the
literal could not stay authoritative. It is:

    an unusable protection read must never resolve to an EMPTY required set,
    because a gate with nothing to require is a gate that can only go green.

Every assertion here has been seen to FAIL against a deliberately wrong
implementation (one doing `tuple(payload.get("contexts") or [])` with no
empty-check); an assertion never seen red is not evidence.
"""

import importlib.util
import pathlib
import sys

import pytest

_MOD_PATH = pathlib.Path(__file__).resolve().parents[1] / "tools" / "sha_green.py"
_spec = importlib.util.spec_from_file_location("sha_green", _MOD_PATH)
sha_green = importlib.util.module_from_spec(_spec)
sys.modules["sha_green"] = sha_green
_spec.loader.exec_module(sha_green)

FALLBACK = sha_green.REQUIRED_FALLBACK


def test_live_protection_is_adopted_verbatim():
    got, info = sha_green.classify_protection({"contexts": ["alpha", "beta"]})
    assert got == ("alpha", "beta")
    assert info["source"] == "branch_protection"
    assert info["trusted"] is True


def test_a_context_added_upstream_is_picked_up_and_named():
    """The bug this change fixes: a newly-required context the literal never had.

    Under the old hard-coded tuple this context would simply not be checked, and
    a sha that could not merge would be reported GREEN.
    """
    got, info = sha_green.classify_protection(
        {"contexts": list(FALLBACK) + ["licence-scan"]})
    assert "licence-scan" in got
    assert info["drift_vs_literal"]["added"] == ["licence-scan"]
    assert "DRIFT" in info["detail"]


def test_a_context_removed_upstream_is_dropped_and_named():
    got, info = sha_green.classify_protection(
        {"contexts": [c for c in FALLBACK if c != "frontend"]})
    assert "frontend" not in got
    assert info["drift_vs_literal"]["dropped"] == ["frontend"]


@pytest.mark.parametrize(
    "payload, why",
    [
        ({"contexts": []}, "empty list -- protection off, or a scoped token"),
        ({"contexts": None}, "null contexts"),
        ({"strict": False}, "contexts key absent entirely"),
        ({}, "empty object"),
        (None, "the gh api call itself failed"),
    ],
)
def test_unusable_payload_never_yields_an_empty_required_set(payload, why):
    """THE LOAD-BEARING TEST. Each of these shapes is what a broken read looks
    like, and every one must fall back rather than become a verdict."""
    got, info = sha_green.classify_protection(payload)
    assert got, f"empty required set from {why!r} -- a gate that can only go green"
    assert got == FALLBACK
    assert info["source"] == "fallback_literal"
    assert info["trusted"] is False


def test_fallback_says_the_set_may_be_stale():
    """A fallback that does not announce itself is worse than no fallback: the
    caller cannot tell a measured answer from a remembered one (R5)."""
    _, info = sha_green.classify_protection(None)
    assert "UNMEASURED" in info["detail"]


def test_trusted_flag_distinguishes_measured_from_remembered():
    _, live = sha_green.classify_protection({"contexts": ["alpha"]})
    _, stale = sha_green.classify_protection(None)
    assert live["trusted"] is not stale["trusted"]


def test_module_default_is_the_fallback_until_resolved():
    """Import-time REQUIRED must be the literal, not an empty tuple -- a caller
    that forgets to call resolve_required() should get a conservative set,
    never a permissive one."""
    assert sha_green.REQUIRED == FALLBACK
    assert sha_green.REQUIRED


# --- FU-204 (2026-12-27): a failed gh query on the PR-head redirect is UNKNOWN with a
# query-failed REASON, never a plain 'incomplete', so --self-test cannot read a transient
# gh failure as a classifier FAIL (rc=1 -> fu_verify RED -> auto-reopen).

_TIP, _HEAD = "a" * 40, "b" * 40


def _fake_gh(pulls_ok=True, head_ok=True):
    def fake(path):
        if f"commits/{_TIP}/check-runs" in path:
            return {"check_runs": [{"name": "pytest", "status": "completed",
                                    "conclusion": "success", "id": 1}]}
        if f"commits/{_TIP}/pulls" in path:
            return [{"number": 7, "merge_commit_sha": _TIP, "head": {"sha": _HEAD}}] if pulls_ok else None
        if f"commits/{_HEAD}/check-runs" in path:
            if not head_ok:
                return None
            return {"check_runs": [{"name": n, "status": "completed", "conclusion": "success",
                                    "id": i} for i, n in enumerate(sha_green.REQUIRED)]}
        raise AssertionError(path)
    return fake


def test_redirect_adopts_a_green_pr_head(monkeypatch):
    monkeypatch.setattr(sha_green, "_gh", _fake_gh())
    got = sha_green._judge("o/r", _TIP, allow_redirect=True)
    assert got["verdict"] == "GREEN" and got["pr"] == 7


@pytest.mark.parametrize("pulls_ok,head_ok", [(False, True), (True, False)])
def test_failed_redirect_query_is_named_not_incomplete(monkeypatch, pulls_ok, head_ok):
    monkeypatch.setattr(sha_green, "_gh", _fake_gh(pulls_ok=pulls_ok, head_ok=head_ok))
    got = sha_green._judge("o/r", _TIP, allow_redirect=True)
    assert got["verdict"] == "UNKNOWN"
    assert got["reason"] == "redirect_query_failed"
    assert got["reason"] in sha_green.QUERY_FAILED_REASONS


def _rejecting_gh(err):
    """A fake gh whose pulls lookup FAILS with stderr `err` (as _gh records it)."""
    base = _fake_gh()

    def fake(path):
        if f"commits/{_TIP}/pulls" in path:
            sha_green.LAST_GH_ERROR = err
            return None
        return base(path)
    return fake


@pytest.mark.parametrize("err,reason", [
    ("gh: Not Found (HTTP 404)", "redirect_query_rejected"),
    ("gh: No commit found for SHA: feat/foo (HTTP 422)", "redirect_query_rejected"),
    ("stream error: stream ID 15; CANCEL; received from peer", "redirect_query_failed"),
    ("gh: Bad Gateway (HTTP 502)", "redirect_query_failed"),
])
def test_rejected_query_is_a_defect_transient_is_unevaluable(monkeypatch, err, reason):
    # Argon review: a deterministic 404/422 must not be masked as 'could not evaluate'.
    monkeypatch.setattr(sha_green, "_gh", _rejecting_gh(err))
    got = sha_green._judge("o/r", _TIP, allow_redirect=True)
    assert got["verdict"] == "UNKNOWN" and got["reason"] == reason
