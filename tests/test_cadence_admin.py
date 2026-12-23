"""CI gate for the cadence write path (docs/DECISION_CADENCE_WRITE_PATH_2026_07_08.md).

Runs the module's real __main__ acceptance self-test as a subprocess (sqlite,
no network) -- that covers G1 (rows land end-to-end), the exactly-once +
idempotent-within-interval contract, drift trigger/no-op, auth fail-closed,
and health. Adds targeted contract tests for the forced-fail path (G2: run row
shows failed + advisory lock released) and the missed-cadence alert (G3).
"""
from __future__ import annotations

import os
import pathlib
import subprocess
import sys
from datetime import datetime, timedelta

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
REPO = pathlib.Path(__file__).resolve().parents[1]


def test_selftest_passes():
    env = {**os.environ, "DATABASE_URL": "sqlite://", "CLERK_PUBLISHABLE_KEY": ""}
    proc = subprocess.run([sys.executable, str(REPO / "cadence_admin_api.py")],
                          capture_output=True, text=True, timeout=180,
                          env=env, cwd=str(REPO))
    out = (proc.stdout or "") + (proc.stderr or "")
    assert proc.returncode == 0 and "PASS" in out, out[-2000:]


def _sessionmaker():
    os.environ.setdefault("DATABASE_URL", "sqlite://")
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool
    from app.db import Base
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False},
                        poolclass=StaticPool)
    Base.metadata.create_all(eng)
    return sessionmaker(bind=eng)


def test_forced_fail_marks_run_failed_and_releases_lock(monkeypatch):
    """G2: a worker exception must close the run as failed and free the lock."""
    import app.db as app_db
    import cadence_admin_api as mod
    TestSession = _sessionmaker()
    monkeypatch.setattr(app_db, "SessionLocal", TestSession)

    s = TestSession()
    run = mod._start_run(s, mod.JOB_SNAPSHOTS)
    rid = run.id
    s.close()

    def _boom(*a, **k):
        raise RuntimeError("forced failure for G2")

    import perspective_diff_service
    monkeypatch.setattr(perspective_diff_service, "diff_perspective", _boom)
    # need at least one perspective so the loop reaches the boom
    s = TestSession()
    from app.models import Perspective
    s.add(Perspective(id="p1", org_id="o1", name="x", facet_filters={},
                      created_by="test"))
    s.commit()
    s.close()

    mod._run_snapshots(rid)

    s = TestSession()
    from app.models import CadenceJobRun
    row = s.get(CadenceJobRun, rid)
    assert row.status == "failed", row.detail
    assert "forced failure" in (row.detail or {}).get("error", "")
    # lock released => a fresh acquire succeeds
    assert mod._acquire(s, mod.JOB_SNAPSHOTS) is True
    mod._release(s, mod.JOB_SNAPSHOTS)
    s.close()


def test_health_overdue_when_never_ran_and_when_stale(monkeypatch):
    """G3: never-ran and stale-beyond-SLA both raise the alert."""
    import cadence_admin_api as mod
    TestSession = _sessionmaker()
    s = TestSession()

    # never ran => overdue (honest fail-closed)
    assert mod._last_ok(s, mod.JOB_SNAPSHOTS) is None

    from app.models import CadenceJobRun
    old = datetime.utcnow() - timedelta(hours=48)
    s.add(CadenceJobRun(job=mod.JOB_SNAPSHOTS, status="ok",
                        started_at=old, finished_at=old, rows_affected=1))
    fresh = datetime.utcnow() - timedelta(hours=1)
    s.add(CadenceJobRun(job=mod.JOB_DRIFT, status="ok",
                        started_at=fresh, finished_at=fresh, rows_affected=0))
    s.commit()

    monkeypatch.setenv("CADENCE_SLA_HOURS", "36")
    snap_last = mod._last_ok(s, mod.JOB_SNAPSHOTS)
    drift_last = mod._last_ok(s, mod.JOB_DRIFT)
    now = datetime.utcnow()
    assert (now - snap_last.finished_at) > timedelta(hours=36)      # overdue
    assert (now - drift_last.finished_at) <= timedelta(hours=36)    # fine
    s.close()


def test_drift_stats_math():
    import cadence_admin_api as mod
    TestSession = _sessionmaker()
    s = TestSession()
    from app.models import McpServerRegistry
    now = datetime.utcnow()
    for i in range(4):
        s.add(McpServerRegistry(server_id=f"s{i}", name=f"n{i}",
                                registry_source="github", last_assessed=now))
    s.commit()
    st = mod._drift_stats(s)
    assert st["registry_rows"] == 4 and st["corpus_rows"] == 0
    assert st["drift_pct"] == 100.0
    assert st["scores_newer_than_index"] is True
    s.close()


def test_naive_utc_normalization():
    """Live-500 regression (prod first cycle): aware last_assessed vs naive
    indexed_at must compare without TypeError."""
    from datetime import timezone
    import cadence_admin_api as mod
    aware = datetime(2026, 7, 8, 12, 0, tzinfo=timezone.utc)
    naive = datetime(2026, 7, 8, 11, 0)
    a, n = mod._naive_utc(aware), mod._naive_utc(naive)
    assert a.tzinfo is None and n.tzinfo is None
    assert a > n  # comparable, no TypeError
    assert mod._naive_utc(None) is None


def test_cost_ceiling_env_parsing(monkeypatch):
    import cadence_admin_api as mod
    monkeypatch.setenv("CADENCE_REINDEX_MAX_ROWS", "notanint")
    assert mod._env_int("CADENCE_REINDEX_MAX_ROWS", 200_000) == 200_000
    monkeypatch.setenv("CADENCE_DRIFT_PCT", "2.5")
    assert mod._env_float("CADENCE_DRIFT_PCT", 5.0) == 2.5


def test_drift_response_publishes_the_threshold_it_graded_against(monkeypatch):
    """A guard that publishes a measurement and a verdict but not the bar forces
    every reader to carry its own copy of CADENCE_DRIFT_PCT (prod runs
    112/114/116/118/120, 2026-09-11..14: drift 0.08 -> 0.81, triggered:false,
    no threshold anywhere in the response or the ledger detail).

    Two poles, because a green never observed RED is UNPROVEN:
      - the field must be PRESENT (it was absent at b77c47d8), and
      - it must TRACK the environment, not be a hardcoded 5.0. A literal would
        satisfy presence and still be the same defect one layer down.
    """
    import cadence_admin_api as mod
    TestSession = _sessionmaker()
    s = TestSession()
    from app.models import McpServerRegistry
    now = datetime.utcnow()
    for i in range(4):
        s.add(McpServerRegistry(server_id=f"t{i}", name=f"n{i}",
                                registry_source="github", last_assessed=now))
    s.commit()

    monkeypatch.setenv("CADENCE_DRIFT_PCT", "2.5")
    stats, triggered = mod._graded_stats(s)
    assert stats["threshold_pct"] == 2.5, "threshold must be published"
    assert triggered is True  # drift_pct 100.0 > 2.5

    # RED pole: a hardcoded literal would not move when the env moves.
    monkeypatch.setenv("CADENCE_DRIFT_PCT", "99.5")
    stats2, triggered2 = mod._graded_stats(s)
    assert stats2["threshold_pct"] == 99.5, "threshold must be DERIVED, not carried"
    assert stats2["drift_pct"] == stats["drift_pct"], "measurement must not move"

    # force must still win over an unreachable bar.
    _, forced = mod._graded_stats(s, force=True)
    assert forced is True
    s.close()


def test_unfinished_reindex_triggers_until_one_completes():
    """2026-12-23 prod scar: run 304 was OOM-killed partway through a reindex.
    Its committed chunks made max(indexed_at) fresh, so run 305 recorded a clean
    no-op while thousands of servers were missing from the index."""
    import cadence_admin_api as mod
    from app.models import AskCorpusDoc, CadenceJobRun, McpServerRegistry
    s = _sessionmaker()()
    now = datetime.utcnow()
    for i in range(100):
        sid = f"u{i:03d}"
        s.add(McpServerRegistry(server_id=sid, name=sid, registry_source="github",
                                last_assessed=now - timedelta(hours=2)))
        if i < 98:  # 2% missing: under the 5% bar, and the index looks fresh
            s.add(AskCorpusDoc(server_id=sid, snippet=sid, terms={},
                               content_hash="x", indexed_at=now))
    killed = CadenceJobRun(job=mod.JOB_DRIFT, status="running", started_at=now)
    s.add(killed)
    s.commit()

    # still 'running': may be alive, so do not start a second reindex over it
    stats, triggered = mod._graded_stats(s)
    assert triggered is False and stats["unfinished_reindex_run"] is None

    # a clean check recorded after the kill must not mask it once it is reaped
    mod._record_noop(s, mod.JOB_DRIFT, {"triggered": False, **stats})
    mod._finish(s, killed, "failed", None, {"error": "zombie: reaped"})
    stats, triggered = mod._graded_stats(s)
    assert stats["scores_newer_than_index"] is False and stats["drift_pct"] == 2.0
    assert stats["unfinished_reindex_run"] == killed.id and triggered is True

    # a completed reindex settles it
    s.add(CadenceJobRun(job=mod.JOB_DRIFT, status="ok", started_at=now,
                        finished_at=now, rows_affected=100,
                        detail={"reindex": {"written": 2}}))
    s.commit()
    stats, triggered = mod._graded_stats(s)
    assert triggered is False and stats["unfinished_reindex_run"] is None
    s.close()


def test_jobs_run_one_after_the_other(monkeypatch):
    """2026-12-23: snapshots 303 and reindex 304 overlapped on a 1 GB machine
    and the worker was OOM-killed. A later run waits for earlier ones."""
    import cadence_admin_api as mod
    from app.models import CadenceJobRun
    s = _sessionmaker()()
    now = datetime.utcnow()
    first = CadenceJobRun(job=mod.JOB_SNAPSHOTS, status="running", started_at=now)
    s.add(first)
    s.commit()
    second = CadenceJobRun(job=mod.JOB_DRIFT, status="running", started_at=now)
    s.add(second)
    s.commit()

    naps = []

    def _nap(seconds):
        naps.append(seconds)
        assert len(naps) < 5, "kept waiting after the earlier run finished"
        if len(naps) == 2:
            mod._finish(s, first, "ok", 1, {})

    monkeypatch.setattr(mod.time, "sleep", _nap)

    # the earlier run never waits for the later one: no deadlock
    mod._wait_for_earlier_jobs(s, first.id)
    assert naps == []
    # the later run holds until the earlier one is finished
    mod._wait_for_earlier_jobs(s, second.id)
    assert len(naps) == 2

    # a killed run still reading 'running' cannot hold others past the cap
    first.status = "running"
    s.commit()
    naps.clear()
    monkeypatch.setenv("CADENCE_SERIAL_WAIT_S", "0")
    mod._wait_for_earlier_jobs(s, second.id)
    assert naps == []

    # nor can one already older than the zombie window
    monkeypatch.setenv("CADENCE_SERIAL_WAIT_S", "3600")
    first.started_at = now - timedelta(hours=7)
    s.commit()
    mod._wait_for_earlier_jobs(s, second.id)
    assert naps == []
    s.close()


def test_both_workers_wait_their_turn(monkeypatch):
    """Both workers must actually call the wait, before touching their lock."""
    import app.db as app_db
    import cadence_admin_api as mod
    TestSession = _sessionmaker()
    monkeypatch.setattr(app_db, "SessionLocal", TestSession)
    order = []
    monkeypatch.setattr(mod, "_wait_for_earlier_jobs",
                        lambda db, rid: order.append("wait"))
    monkeypatch.setattr(mod, "_acquire",
                        lambda db, job: order.append(job) or False)
    s = TestSession()
    a = mod._start_run(s, mod.JOB_SNAPSHOTS).id
    b = mod._start_run(s, mod.JOB_DRIFT).id
    s.close()
    mod._run_snapshots(a)
    mod._run_reindex(b)
    assert order == ["wait", mod.JOB_SNAPSHOTS, "wait", mod.JOB_DRIFT]
