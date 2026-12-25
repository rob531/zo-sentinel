"""r11-184 two-pole: public /api/cadence/sla-report counted the cadence writers' no-op
CHECK rows (status 'ok', started_at == finished_at, detail.triggered false or
detail.skipped true) as successful, SLA-compliant 0-second runs. Prod 2026-12-25:
66 of 148 ask_corpus_drift 'ok' rows were no-op checks; served sla_compliance_pct
0.6875 against 44 of 94 executed runs (0.468) within the 300s target.

Pole B (main): the report has no executed/no-op split, so a reader sees only the
blended figure.
Pole A (fix): executed_runs / noop_runs / executed_sla_compliance_pct beside the
existing fields, which stay byte-identical; no executed run -> None, never 0 or 1;
a missing / null / garbage detail is an executed run (never silently dropped)."""
import json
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


def _client(seed):
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False},
                        poolclass=StaticPool)
    Base.metadata.create_all(eng)
    TS = sessionmaker(bind=eng)
    with TS() as s:
        for i, (job, status, secs, detail) in enumerate(seed):
            st = T0 + timedelta(hours=i)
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
    return TestClient(app)


def _jobs(seed):
    r = _client(seed).get("/api/cadence/sla-report")
    assert r.status_code == 200, r.text
    return {j["name"]: j for j in r.json()["jobs"]}


# drift: 3 no-op checks (0s, triggered false) + 2 executed runs (one in SLA, one over)
DRIFT = [("ask_corpus_drift", "ok", 0, {"triggered": False, "drift_pct": 0.2})] * 3 + [
    ("ask_corpus_drift", "ok", 100, {"triggered": True}),
    ("ask_corpus_drift", "ok", 900, None),
]


def test_noop_checks_split_from_executed_runs():
    j = _jobs(DRIFT)["ask_corpus_drift"]
    assert j["total_runs"] == 5
    assert j["noop_runs"] == 3
    assert j["executed_runs"] == 2
    assert j["executed_sla_compliance_pct"] == 0.5          # 1 of 2 executed within 300s
    assert j["sla_compliance_pct"] == 0.8                   # blended figure, unchanged


def test_skipped_true_is_noop_and_all_noop_is_none_not_one():
    seed = [("perspective_snapshots", "ok", 0, {"skipped": True, "reason": "ok run within 12h"})] * 4
    j = _jobs(seed)["perspective_snapshots"]
    assert j["noop_runs"] == 4 and j["executed_runs"] == 0
    assert j["executed_sla_compliance_pct"] is None         # degenerate -> unknown, never 1.0
    assert j["sla_compliance_pct"] == 1.0                   # the blended lie the fix exposes


def test_degenerate_detail_counts_as_executed():
    seed = [("x", "ok", 10, None), ("x", "ok", 10, {}), ("x", "ok", 10, ["skipped"]),
            ("x", "ok", 10, {"skipped": "true"}), ("x", "ok", 10, {"triggered": 0}),
            ("x", "failed", 10, {"triggered": None}),
            ("x", "failed", 10, {"triggered": False})]       # failed is never a no-op
    j = _jobs(seed)["x"]
    assert j["noop_runs"] == 0 and j["executed_runs"] == 7  # only identity True/False on 'ok' 


def test_is_noop_run_accepts_pg_dict_and_sqlite_string():
    assert mod.is_noop_run({"triggered": False}) is True
    assert mod.is_noop_run(json.dumps({"skipped": True})) is True
    assert mod.is_noop_run("not json") is False
    assert mod.is_noop_run(None) is False


def test_existing_fields_invariant():
    """Every pre-existing field keeps its value (additive change only)."""
    j = _jobs(DRIFT)["ask_corpus_drift"]
    assert j["success_rate"] == 1.0
    assert j["avg_duration_sec"] == 200.0
    assert set(["name", "total_runs", "success_rate", "avg_duration_sec",
                "p95_duration_sec", "sla_compliance_pct", "rows_throughput"]) <= set(j)
