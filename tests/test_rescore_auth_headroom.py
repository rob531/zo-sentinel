"""Wave 20261222-084115 died at the pod's `git clone`, and nobody noticed for 3h.

The rebuilt tower's `gh` login issues 8h self-refreshing tokens. The driver read
the live one at ~08:41Z; `gh` rotated it at 08:49:02Z; the pod cloned at 08:55Z
and got "Invalid username or token" x5 -> SCORE_FAIL. Its fail() could not push
a `-fail` branch with the same dead credential, so the watch loop saw no results
branch and burned the whole 174m deadline (~$1) against a pod that had quit.

Two guards, each tested on both poles:
  1. pre-fire: refuse to rent when the credential cannot outlive deadline+margin
     (nothing rented, run stays resumable) -- and do NOT refuse when it can.
  2. watch: the pod's own SCORE_FAIL marker ends the watch after a grace, and the
     instance is DESTROYED -- and a healthy pod log never trips it.
"""
from __future__ import annotations

import importlib.util
import io
import sys
import types
import urllib.error
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

MODULE_PATH = Path(__file__).resolve().parents[1] / "tools" / "rescore" / "weekly_rescore.py"
NOW = datetime(2026, 12, 22, 8, 41, 0, tzinfo=timezone.utc)


@pytest.fixture(scope="module")
def wr():
    spec = importlib.util.spec_from_file_location("weekly_rescore", MODULE_PATH)
    mod = importlib.util.module_from_spec(spec)
    sys.modules["weekly_rescore"] = mod
    spec.loader.exec_module(mod)
    return mod


class _Run:
    def __init__(self, **state):
        self.state = {"run_id": "T", "phases": {}, **state}
        self.dir = None

    def save(self):
        pass

    def done(self, phase):
        return self.state["phases"].get(phase) == "done"

    def mark(self, phase, status="done", **kw):
        self.state["phases"][phase] = status
        self.state.update(kw)


@pytest.fixture
def quiet(wr, monkeypatch):
    events = []
    monkeypatch.setattr(wr, "ledger", lambda ev, rid, **kw: events.append((ev, kw)))
    monkeypatch.setattr(wr, "log", lambda msg: None)
    monkeypatch.setattr(wr, "_eff_deadline", lambda run, args: 174)
    return events


def _expiry(wr, monkeypatch, status, exp=None):
    monkeypatch.setattr(wr, "_github_auth_expiry", lambda pat: (status, exp))


# ---------------------------------------------------------------- pre-fire guard
def test_short_headroom_refuses_before_renting(wr, monkeypatch, quiet):
    """POLE A: the 12-22 shape -- 8 minutes left vs 204 needed -> refuse, $0."""
    _expiry(wr, monkeypatch, "expiring", NOW + timedelta(minutes=8))
    run = _Run()
    with pytest.raises(SystemExit) as e:
        wr._auth_headroom_guard(run, None, "k", now=NOW)
    assert "nothing rented" in str(e.value)
    assert quiet and quiet[0][0] == "auth_headroom_short"
    assert "fire" not in run.state["phases"]          # stays resumable


def test_ample_headroom_proceeds(wr, monkeypatch, quiet):
    """POLE B: a freshly refreshed 8h credential must NOT block the wave."""
    _expiry(wr, monkeypatch, "expiring", NOW + timedelta(hours=8))
    run = _Run()
    wr._auth_headroom_guard(run, None, "k", now=NOW)   # no raise
    assert run.state["auth_expires_at"].startswith("2026-12-22T16:41")
    assert not quiet


def test_boundary_is_deadline_plus_margin(wr, monkeypatch, quiet):
    need = 174 + wr.AUTH_HEADROOM_MARGIN_MIN
    _expiry(wr, monkeypatch, "expiring", NOW + timedelta(minutes=need))
    wr._auth_headroom_guard(_Run(), None, "k", now=NOW)        # exactly enough: ok
    _expiry(wr, monkeypatch, "expiring", NOW + timedelta(minutes=need - 1))
    with pytest.raises(SystemExit):
        wr._auth_headroom_guard(_Run(), None, "k", now=NOW)


def test_rejected_credential_refuses(wr, monkeypatch, quiet):
    _expiry(wr, monkeypatch, "rejected")
    with pytest.raises(SystemExit):
        wr._auth_headroom_guard(_Run(), None, "k", now=NOW)


@pytest.mark.parametrize("status", ["non_expiring", "unknown"])
def test_non_expiring_and_unknown_do_not_block(wr, monkeypatch, quiet, status):
    """A GitHub API blip must not become a new way to skip a week."""
    _expiry(wr, monkeypatch, status)
    wr._auth_headroom_guard(_Run(), None, "k", now=NOW)


# ------------------------------------------------------- expiry header parsing
class _Resp:
    def __init__(self, headers):
        self.headers = headers

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def test_header_is_parsed_as_utc(wr, monkeypatch):
    hdr = {"github-authentication-token-expiration": "2026-12-22 16:49:02 UTC"}
    monkeypatch.setattr("urllib.request.urlopen", lambda req, timeout: _Resp(hdr))
    status, exp = wr._github_auth_expiry("k")
    assert status == "expiring"
    assert exp == datetime(2026, 12, 22, 16, 49, 2, tzinfo=timezone.utc)


def test_absent_header_is_non_expiring(wr, monkeypatch):
    monkeypatch.setattr("urllib.request.urlopen", lambda req, timeout: _Resp({}))
    assert wr._github_auth_expiry("k") == ("non_expiring", None)


def test_401_is_rejected_other_errors_unknown(wr, monkeypatch):
    def raise_code(code):
        def f(req, timeout):
            raise urllib.error.HTTPError("u", code, "x", {}, io.BytesIO())
        return f
    monkeypatch.setattr("urllib.request.urlopen", raise_code(401))
    assert wr._github_auth_expiry("k")[0] == "rejected"
    monkeypatch.setattr("urllib.request.urlopen", raise_code(503))
    assert wr._github_auth_expiry("k")[0] == "unknown"


# ------------------------------------------------------ SCORE_FAIL in the watch
FAIL_LOG = (
    "[score-onstart] clone attempt 5/5 FAILED rc=0; git said:\n"
    "    | fatal: Authentication failed for 'https://github.com/x/y.git/'\n"
    "[score-onstart] FATAL: clone (5 attempts, see git output above)\n"
    "===== SCORE_FAIL =====\n"
)
OK_LOG = "inputs.jsonl:  30%|###   | 8600/28601 [09:12<21:44,  7.14it/s]\n"


def _fake_vast(monkeypatch, wr, text):
    monkeypatch.setattr(wr, "secret", lambda name: "k")
    fake = type("V", (), {"logs": lambda self, *a, **k: text})
    monkeypatch.setitem(sys.modules, "vastai_sdk",
                        types.SimpleNamespace(VastAI=lambda **k: fake()))


def test_pod_progress_records_the_fatal_line(wr, monkeypatch, quiet):
    _fake_vast(monkeypatch, wr, FAIL_LOG)
    run = _Run(instance_id=1)
    wr._pod_progress(run)
    assert run.state["_pod_score_fail_at"]
    assert "FATAL: clone" in run.state["_pod_fail_line"]


def test_healthy_pod_log_never_sets_the_flag(wr, monkeypatch, quiet):
    _fake_vast(monkeypatch, wr, OK_LOG)
    run = _Run(instance_id=1)
    assert wr._pod_progress(run) == "8600/28601"
    assert "_pod_score_fail_at" not in run.state


def _drive_watch(wr, monkeypatch, tmp_path, fail_age_secs):
    """Run ph_watch_collect with every external call stubbed; return (run, destroyed)."""
    destroyed = []
    monkeypatch.setattr(wr, "secret", lambda name: "k")
    monkeypatch.setattr(wr, "_billed_dph", lambda run, args: 0.33)
    monkeypatch.setattr(wr, "_results_state", lambda run, pat: "")
    monkeypatch.setattr(wr, "_instance_probe",
                        lambda run: {"present": True, "actual_status": "running"})
    monkeypatch.setattr(wr, "_eff_cap_usd", lambda run, args: None)
    monkeypatch.setattr(wr, "_eff_cost_cap", lambda run, args: 99.0)
    monkeypatch.setattr(wr, "_watch_basis", lambda run, probe: "")
    monkeypatch.setattr(wr, "_pull_instance_logs", lambda run: None)
    monkeypatch.setattr(wr, "_destroy", lambda run, reason: destroyed.append(reason))
    monkeypatch.setattr(wr.subprocess, "run",
                        lambda *a, **k: types.SimpleNamespace(returncode=1, stdout="", stderr=""))
    sleeps = []

    def fake_sleep(s):
        sleeps.append(s)
        if len(sleeps) > 3:
            raise RuntimeError("watch did not stop")
    monkeypatch.setattr(wr.time, "sleep", fake_sleep)
    fired = datetime.now(timezone.utc) - timedelta(minutes=12)
    run = _Run(fired_at=fired.isoformat(), results_branch="rb", instance_id=1,
               status_seen=["running"],
               _pod_score_fail_at=wr.time.time() - fail_age_secs, _pod_fail_line="FATAL: clone")
    run.dir = tmp_path
    args = types.SimpleNamespace(poll_secs=1, wedge_grace_min=25)
    return run, destroyed, args


def test_watch_ends_on_score_fail_and_destroys(wr, monkeypatch, quiet, tmp_path):
    """POLE A: marker seen > grace ago, no branch -> pod_score_fail, instance destroyed."""
    run, destroyed, args = _drive_watch(wr, monkeypatch, tmp_path, wr.POD_FAIL_GRACE_SECS + 5)
    with pytest.raises(SystemExit) as e:
        wr.ph_watch_collect(run, args)
    assert run.state["result"] == "pod_score_fail"
    assert destroyed == ["pod_score_fail"]           # no GPU left billing
    assert "did not produce results" in str(e.value)
    assert ("pod_score_fail" in [ev for ev, _ in quiet])


def test_watch_waits_inside_grace_for_fail_branch(wr, monkeypatch, quiet, tmp_path):
    """POLE B: marker just seen -> keep polling (fail() may still push `-fail`)."""
    run, destroyed, args = _drive_watch(wr, monkeypatch, tmp_path, 0)
    with pytest.raises(RuntimeError, match="did not stop"):
        wr.ph_watch_collect(run, args)
    assert "result" not in run.state and not destroyed


# ------------------------------------------- wait-for-refresh instead of skipping
# The 12-22 re-fire never ran, and a fixed 07:00Z fire lands in the 204m-of-480m
# refuse window ~42% of weeks. Short headroom must DELAY the fire, not skip it.
def _wait_rig(wr, monkeypatch, status, exp):
    monkeypatch.setattr(wr, "secret", lambda name: "k")
    _expiry(wr, monkeypatch, status, exp)
    slept, refreshed = [], []
    return slept, refreshed, dict(now=NOW, sleep=slept.append,
                                  refresh=lambda: refreshed.append(1) or 0)


def test_short_headroom_waits_past_expiry_then_refreshes(wr, monkeypatch, quiet):
    """POLE A: 185m left (13:25Z shape) -> sleep until expiry+grace, force a refresh."""
    slept, refreshed, kw = _wait_rig(wr, monkeypatch, "expiring", NOW + timedelta(minutes=185))
    assert wr._await_auth_refresh(_Run(), None, **kw) is True
    assert slept == [185 * 60 + wr.AUTH_REFRESH_GRACE_S]
    assert refreshed == [1]
    assert quiet[0][0] == "auth_wait_refresh"


def test_ample_headroom_does_not_wait(wr, monkeypatch, quiet):
    """POLE B: a fresh 8h credential fires immediately -- no sleep, no refresh."""
    slept, refreshed, kw = _wait_rig(wr, monkeypatch, "expiring", NOW + timedelta(hours=8))
    assert wr._await_auth_refresh(_Run(), None, **kw) is False
    assert slept == [] and refreshed == [] and not quiet


def test_wait_boundary_matches_guard(wr, monkeypatch, quiet):
    need = 174 + wr.AUTH_HEADROOM_MARGIN_MIN
    _, _, kw = _wait_rig(wr, monkeypatch, "expiring", NOW + timedelta(minutes=need))
    assert wr._await_auth_refresh(_Run(), None, **kw) is False
    _, _, kw = _wait_rig(wr, monkeypatch, "expiring", NOW + timedelta(minutes=need - 1))
    assert wr._await_auth_refresh(_Run(), None, **kw) is True


def test_already_expired_waits_only_grace(wr, monkeypatch, quiet):
    slept, _, kw = _wait_rig(wr, monkeypatch, "expiring", NOW - timedelta(minutes=5))
    assert wr._await_auth_refresh(_Run(), None, **kw) is True
    assert slept == [wr.AUTH_REFRESH_GRACE_S]


@pytest.mark.parametrize("status", ["non_expiring", "unknown", "rejected"])
def test_non_expiring_unknown_rejected_do_not_wait(wr, monkeypatch, quiet, status):
    """rejected is left to the guard (refuses, $0); waiting would only hide it."""
    slept, refreshed, kw = _wait_rig(wr, monkeypatch, status, None)
    assert wr._await_auth_refresh(_Run(), None, **kw) is False
    assert slept == [] and refreshed == []


def test_ph_fire_waits_before_choosing_an_offer(wr, monkeypatch):
    """Order matters: an offer picked before a 3h wait is stale, and the wait must
    precede any rental."""
    calls = []
    monkeypatch.setattr(wr, "_await_auth_refresh",
                        lambda run, args: calls.append("wait") or False)

    class _Boom(Exception):
        pass

    fake = types.ModuleType("vastai_sdk")

    class VastAI:
        def __init__(self, api_key):
            calls.append("vast")
            raise _Boom()
    fake.VastAI = VastAI
    monkeypatch.setitem(sys.modules, "vastai_sdk", fake)
    monkeypatch.setattr(wr, "secret", lambda name: "k")
    with pytest.raises(_Boom):
        wr.ph_fire(_Run(), None)
    assert calls == ["wait", "vast"]


# ------------------------------------- local gh expiry when GitHub won't answer
GH_STATUS = ("github.com\n  - Token: gho_***\n  - Expiring token that gh refreshes automatically\n"
             "  - Token expires: 2026-12-23T16:30:52Z (in about 3 hours)\n"
             "  - Refresh token expires: 2027-06-23T08:30:52Z (in about 6 months)\n")


def _gh_rig(monkeypatch, wr, token, status_out):
    def fake_run(cmd, **kw):
        out = token if cmd[:3] == ["gh", "auth", "token"] else status_out
        return types.SimpleNamespace(returncode=0, stdout=out, stderr="")
    monkeypatch.setattr(wr.subprocess, "run", fake_run)

    def f(req, timeout):
        raise urllib.error.HTTPError("u", 403, "rate limit", {}, io.BytesIO())
    monkeypatch.setattr("urllib.request.urlopen", f)


def test_rate_limited_reads_gh_local_expiry(wr, monkeypatch):
    """POLE A: 403 rate limit + pat IS gh's credential -> expiry read locally."""
    _gh_rig(monkeypatch, wr, "k", GH_STATUS)
    assert wr._github_auth_expiry("k") == (
        "expiring", datetime(2026, 12, 23, 16, 30, 52, tzinfo=timezone.utc))


def test_rate_limited_other_credential_stays_unknown(wr, monkeypatch):
    """POLE B: a pat that is NOT gh's credential must not borrow gh's expiry."""
    _gh_rig(monkeypatch, wr, "other", GH_STATUS)
    assert wr._github_auth_expiry("k") == ("unknown", None)


def test_rate_limited_unparseable_status_stays_unknown(wr, monkeypatch):
    _gh_rig(monkeypatch, wr, "k", "github.com\n  - Token: gho_***\n")
    assert wr._github_auth_expiry("k") == ("unknown", None)


def test_rate_limited_short_headroom_now_refuses(wr, monkeypatch, quiet):
    """End to end: the 13:40Z blip shape must refuse, not fire blind."""
    _gh_rig(monkeypatch, wr, "k", GH_STATUS)
    now = datetime(2026, 12, 23, 13, 40, tzinfo=timezone.utc)
    with pytest.raises(SystemExit):
        wr._auth_headroom_guard(_Run(), None, "k", now=now)
