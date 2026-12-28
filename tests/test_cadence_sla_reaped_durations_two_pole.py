"""r11-186 two-pole: _reap_zombies (cadence_admin_api.py) closes a run stuck 'running'
past CADENCE_ZOMBIE_HOURS as failed and stamps finished_at with the REAP time, so
finished_at - started_at on that row is the gap until some later POST reaped it, never
a measured runtime. Public /api/cadence/sla-report averaged those gaps into
avg_duration_sec / p95_duration_sec. Prod 2026-12-25: 5 of 160 ask_corpus_drift rows
(8.5h-24h each) carried 86% of the summed seconds (see live_ab.json for the
executed-and-measured figures).

Pole B (main): no reaped/measured split, so a reader sees only the inflated figure.
Pole A (fix): reaped_runs / measured_avg_duration_sec / measured_p95_duration_sec (elapsed
time of executed runs: reaped rows AND 0s no-op checks left out) beside the existing
fields, which keep their values; nothing executed+measured -> None, never 0; only
the janitor's own marker counts as reaped (other failures keep their duration)."""
from datetime import datetime, timedelta

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import Base, get_session
from app.models import CadenceJobRun
from services.active.cadence_job_sla_report import router as mod

T0 = datetime(2026, 12, 1)
ZOMBIE = {"error": "zombie: still 'running' after 6h; worker presumed dead (OOM/restart); reaped"}


def _jobs(seed):
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False},
                        poolclass=StaticPool)
    Base.metadata.create_all(eng)
    TS = sessionmaker(bind=eng)
    with TS() as s:
        for i, (job, status, secs, detail) in enumerate(seed):
            st = T0 + timedelta(days=i)
            s.add(CadenceJobRun(job=job, status=status, started_at=st,
                                finished_at=st + timedelta(seconds=secs),
                                rows_affected=0, detail=detail))
        s.commit()
    app = FastAPI()
    app.include_router(mod.router)

    def _s():
        db = TS()
        try:
            yield db
        finally:
            db.close()
    app.dependency_overrides[get_session] = _s
    r = TestClient(app).get("/api/cadence/sla-report")
    assert r.status_code == 200, r.text
    return {j["name"]: j for j in r.json()["jobs"]}


# 4 real runs of 100s/200s/300s/400s + 1 reaped zombie stamped 86400s after its start
DRIFT = [("ask_corpus_drift", "ok", s, {"triggered": True}) for s in (100, 200, 300, 400)] + [
    ("ask_corpus_drift", "failed", 86400, ZOMBIE)]


def test_reaped_gap_left_out_of_measured_duration():
    j = _jobs(DRIFT)["ask_corpus_drift"]
    assert j["reaped_runs"] == 1
    assert j["measured_avg_duration_sec"] == 250.0
    assert j["measured_p95_duration_sec"] == 385.0       # interpolated over 100..400
    assert j["avg_duration_sec"] == 17480.0               # the inflated figure, unchanged


def test_other_failures_keep_their_duration():
    seed = [("x", "failed", 1, {"error": "advisory lock unavailable (another run in flight)"}),
            ("x", "failed", 9, {"error": "cost ceiling: registry_rows=462760 outside (0, 400000]"}),
            ("x", "failed", 50, None),
            ("x", "failed", 70, {"error": "zombie-like text but not the janitor"}),
            ("x", "ok", 30, ZOMBIE)]                     # 'ok' is never reaped
    j = _jobs(seed)["x"]
    assert j["reaped_runs"] == 0
    assert j["measured_avg_duration_sec"] == j["avg_duration_sec"] == 32.0


def test_all_reaped_is_none_not_zero():
    j = _jobs([("y", "failed", 30000, ZOMBIE), ("y", "failed", 86000, ZOMBIE)])["y"]
    assert j["reaped_runs"] == 2
    assert j["measured_avg_duration_sec"] is None
    assert j["measured_p95_duration_sec"] is None


def test_is_reaped_run_marker_and_string_detail():
    import json
    assert mod.is_reaped_run("failed", ZOMBIE) is True
    assert mod.is_reaped_run("failed", json.dumps(ZOMBIE)) is True   # sqlite / text json
    assert mod.is_reaped_run("running", ZOMBIE) is False
    assert mod.is_reaped_run("failed", {"error": ["zombie: reaped"]}) is False
    assert mod.is_reaped_run("failed", "not json") is False


def test_existing_fields_invariant():
    """Every pre-existing field keeps its value (additive change only)."""
    j = _jobs(DRIFT)["ask_corpus_drift"]
    assert j["total_runs"] == 5 and j["success_rate"] == 0.8
    assert j["sla_compliance_pct"] == 0.6
    assert j["noop_runs"] == 0 and j["executed_runs"] == 5


def test_noop_checks_left_out_and_noop_only_is_none_not_zero():
    noop = ("z", "ok", 0, {"triggered": False})
    j = _jobs([noop, noop, noop, ("z", "failed", 40000, ZOMBIE)])["z"]
    assert j["reaped_runs"] == 1 and j["noop_runs"] == 3
    assert j["measured_avg_duration_sec"] is None          # no fake 0.0 from no-ops
    assert j["measured_p95_duration_sec"] is None
    j = _jobs([noop, noop, ("z", "ok", 600, {"triggered": True}),
               ("z", "failed", 40000, ZOMBIE)])["z"]
    assert j["measured_avg_duration_sec"] == 600.0         # no-ops do not drag it to 200
