"""
test_publisher_rate_guard.py -- the builder's hourly PR cap and Actions-queue
check (zo_sentinel/publisher/rate_guard.py, 2026-12-29).

TWO-POLE: with the guard OFF the publisher opens its whole backlog in one
cycle (the nightly 500-PR burst, in miniature); with it ON the same backlog is
spread, nothing is dropped, and the off switch restores the old behaviour.
"""
from __future__ import annotations

import subprocess
from datetime import datetime, timedelta, timezone

import pytest

from zo_sentinel.publisher import rate_guard
from zo_sentinel.publisher.gitops import PublishResult
from zo_sentinel.publisher.publisher import ProducerCommit

T0 = datetime(2026, 12, 29, 0, 0, 0, tzinfo=timezone.utc)


class Clock:
    def __init__(self, now=T0):
        self.now = now

    def __call__(self):
        return self.now

    def advance(self, **kw):
        self.now += timedelta(**kw)


class Opens:
    """GitOps double: every publish is a real PR open."""

    def __init__(self):
        self.n = 0

    def publish(self, plan):
        self.n += 1
        return PublishResult(ok=True, pr_url=f"https://example/pull/{self.n}")


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch):
    for k in ("PR_PUBLISHER_RATE_GUARD", "PR_PUBLISHER_HOURLY_CAP",
              "PR_PUBLISHER_QUEUE_MAX", "PR_PUBLISHER_ENABLED"):
        monkeypatch.delenv(k, raising=False)


def _pc(tmp_path, clock, n_files, **kw):
    home = tmp_path / "home"
    home.mkdir(exist_ok=True)
    subprocess.run(["git", "-C", str(home), "init", "-q"], check=True)
    g = Opens()
    pc = ProducerCommit(gitops=g, home=str(home),
                        outbox=str(tmp_path / "state" / "outbox.json"),
                        quarantine_dir=str(tmp_path / "q"),
                        enabled_override=False,          # enqueue only, like a backlog
                        pr_spacing_sec=0, clock=clock, sleep=lambda s: None, **kw)
    for i in range(n_files):
        (home / f"mod_{i:03d}.py").write_text(f"VALUE = {i}\n")
        clock.advance(seconds=1)
        assert pc.commit(f"mod_{i:03d}.py")["action"] == "dormant"
    pc._enabled_override = True
    return pc, g, home


def _pending(pc):
    return pc.status()["counts"].get("pending", 0)


def test_red_pole_guard_off_opens_whole_backlog_in_one_cycle(tmp_path):
    clock = Clock()
    pc, g, home = _pc(tmp_path, clock, 12, hourly_cap=5)
    (home / rate_guard.OFF_SENTINEL).write_text("off\n")
    pc.drain()
    assert g.n == 12 and _pending(pc) == 0


def test_hourly_cap_spreads_the_backlog_and_drops_nothing(tmp_path):
    clock = Clock()
    pc, g, _ = _pc(tmp_path, clock, 12, hourly_cap=5)
    r = pc.drain()
    assert g.n == 5
    assert r[-1]["action"] == "deferred_hourly" and len(r) == 6   # stops, no skip-past
    assert _pending(pc) == 7
    clock.advance(minutes=30)
    assert pc.drain()[0]["action"] == "deferred_hourly" and g.n == 5
    clock.advance(minutes=31)                                     # window rolled
    pc.drain()
    assert g.n == 10
    clock.advance(minutes=61)
    pc.drain()
    assert g.n == 12 and _pending(pc) == 0                        # all opened, in order
    assert pc.status()["rate_guard"]["opens_last_hour"] == 2


def test_never_more_than_cap_in_any_rolling_hour(tmp_path):
    clock = Clock()
    pc, g, _ = _pc(tmp_path, clock, 40, hourly_cap=4)
    opened_at = []
    for _ in range(6 * 12):                                       # 12h of 10-min cycles
        before = g.n
        pc.drain()
        opened_at += [clock.now] * (g.n - before)
        clock.advance(minutes=10)
    assert g.n == 40
    for t in opened_at:
        assert sum(1 for u in opened_at if t <= u < t + timedelta(hours=1)) <= 4


def test_queue_check_defers_while_actions_queue_is_deep(tmp_path):
    clock = Clock()
    depth = {"n": 500, "calls": 0}

    def probe():
        depth["calls"] += 1
        return depth["n"]

    pc, g, _ = _pc(tmp_path, clock, 3, hourly_cap=50, queue_max=100, queue_probe=probe)
    r = pc.drain()
    assert g.n == 0 and r[0]["action"] == "deferred_queue" and _pending(pc) == 3
    assert depth["calls"] == 1
    assert pc.status()["rate_guard"]["queued_runs_seen"] == 500
    depth["n"] = 100                                              # at the line = allowed
    pc._queue_seen = None                                         # next cycle = new process
    pc.drain()
    assert g.n == 3 and depth["calls"] == 2                       # one read per cycle


@pytest.mark.parametrize("probe", [lambda: None,
                                   lambda: (_ for _ in ()).throw(RuntimeError("gh down"))])
def test_queue_check_fails_open_but_hourly_cap_still_holds(tmp_path, probe):
    clock = Clock()
    pc, g, _ = _pc(tmp_path, clock, 6, hourly_cap=4, queue_probe=probe)
    pc.drain()
    assert g.n == 4


def test_env_switch_and_zero_caps_disable(tmp_path, monkeypatch):
    clock = Clock()
    pc, g, _ = _pc(tmp_path, clock, 6, hourly_cap=2, queue_probe=lambda: 9999)
    monkeypatch.setenv("PR_PUBLISHER_RATE_GUARD", "0")
    pc.drain()
    assert g.n == 6
    (tmp_path / "b").mkdir()
    pc2, g2, _ = _pc(tmp_path / "b", clock, 6, hourly_cap=0, queue_max=0,
                     queue_probe=lambda: 9999)
    monkeypatch.delenv("PR_PUBLISHER_RATE_GUARD")
    pc2.drain()
    assert g2.n == 6


def test_switching_guard_back_on_sees_the_true_last_hour(tmp_path):
    clock = Clock()
    pc, g, home = _pc(tmp_path, clock, 8, hourly_cap=3)
    off = home / rate_guard.OFF_SENTINEL
    off.write_text("off\n")
    pc.drain(limit=5)
    assert g.n == 5
    off.unlink()
    assert pc.drain()[0]["action"] == "deferred_hourly" and g.n == 5


def test_noop_and_daily_cap_unchanged(tmp_path):
    clock = Clock()
    pc, g, _ = _pc(tmp_path, clock, 4, hourly_cap=50, daily_cap=2)
    r = pc.drain()
    assert g.n == 2 and r[-1]["action"] == "deferred_cap"


def test_recent_opens_discards_bad_and_future_stamps():
    now = T0
    keep = (now - timedelta(minutes=59)).strftime("%Y-%m-%dT%H:%M:%SZ")
    assert rate_guard.recent_opens(
        ["garbage", None, (now + timedelta(hours=2)).isoformat(),
         (now - timedelta(minutes=61)).isoformat(), keep], now) == [keep]


def test_queued_actions_runs_parses_and_fails_to_none():
    ok = lambda *a, **k: subprocess.CompletedProcess(a, 0, stdout="427\n", stderr="")
    bad = lambda *a, **k: subprocess.CompletedProcess(a, 1, stdout="", stderr="HTTP 403")
    junk = lambda *a, **k: subprocess.CompletedProcess(a, 0, stdout="not a number", stderr="")

    def boom(*a, **k):
        raise subprocess.TimeoutExpired("gh", 30)

    assert rate_guard.queued_actions_runs(run=ok) == 427
    assert rate_guard.queued_actions_runs(run=bad) is None
    assert rate_guard.queued_actions_runs(run=junk) is None
    assert rate_guard.queued_actions_runs(run=boom) is None


def test_cli_wires_caps_from_env(tmp_path, monkeypatch):
    from zo_sentinel.publisher import __main__ as cli
    monkeypatch.setenv("PR_PUBLISHER_HOURLY_CAP", "7")
    monkeypatch.setenv("PR_PUBLISHER_QUEUE_MAX", "nonsense")
    monkeypatch.setenv("PRODUCER_OUTBOX", str(tmp_path / "o.json"))
    pc = cli.make_producer(str(tmp_path))
    assert pc.hourly_cap == 7 and pc.queue_max == rate_guard.DEFAULT_QUEUE_MAX
    assert pc._queue_probe is rate_guard.queued_actions_runs
    assert pc.status()["rate_guard"]["enabled"] is True
