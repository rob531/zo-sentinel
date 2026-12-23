"""The public cadence readers count the status the cadence writer actually writes.

Measured on prod 2026-12-23 (r11-106): GET /api/cadence/sla-report reported
success_rate 0.0 for ask_corpus_drift (156 runs) and perspective_snapshots
(150 runs), and GET /api/cadence/health reported summary.success 0 with both
jobs' latest status "ok". The only writer, cadence_admin_api.py, writes
running|ok|failed (app.models.CadenceJobRun docstring). Both readers counted
"success", a value nothing writes, so every successful run read as a
non-success on two unauthenticated surfaces.

Two checks:
  * a static one: every string a mounted cadence reader compares against
    `status` is a value the writer writes (derived from the writer's source,
    not restated here), so a reader cannot drift to a vocabulary of its own;
  * a behavioural one: seed runs the way the writer does and call both routes.
"""
from __future__ import annotations

import ast
from datetime import datetime, timedelta
from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

ROOT = Path(__file__).resolve().parents[1]
WRITER = ROOT / "cadence_admin_api.py"
READERS = [
    ROOT / "services/active/cadence_job_sla_report/router.py",
    ROOT / "services/active/cadence_job_sla_report/logic.py",
    ROOT / "services/active/cadence_job_runs_health_api/logic.py",
    ROOT / "services/active/cadence_job_sla_report/contract.py",
    ROOT / "services/active/cadence_job_runs_health_api/contract.py",
]


def _writer_statuses() -> set[str]:
    """Status literals the writer assigns: CadenceJobRun(status=...),
    `run.status = ...` and `_finish(db, run, <status>, ...)`."""
    tree = ast.parse(WRITER.read_text(encoding="utf-8"))
    out: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            name = getattr(node.func, "id", getattr(node.func, "attr", ""))
            if name == "CadenceJobRun":
                for kw in node.keywords:
                    if kw.arg == "status" and isinstance(kw.value, ast.Constant):
                        out.add(kw.value.value)
            if name == "_finish" and len(node.args) >= 3 and isinstance(node.args[2], ast.Constant):
                out.add(node.args[2].value)
        if isinstance(node, ast.Assign) and isinstance(node.value, ast.Constant):
            for t in node.targets:
                if isinstance(t, ast.Attribute) and t.attr == "status":
                    out.add(node.value.value)
    return out


def _reader_status_literals(path: Path) -> set[str]:
    """Strings compared with ==/!= against an expression ending in `status`
    (r.status, r["status"], CadenceJobRun.status), outside the __main__ block."""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    body = [n for n in tree.body if not (
        isinstance(n, ast.If) and isinstance(n.test, ast.Compare)
        and getattr(n.test.left, "id", "") == "__name__")]
    out: set[str] = set()

    def _is_status(e) -> bool:
        if isinstance(e, ast.Attribute):
            return e.attr == "status"
        if isinstance(e, ast.Subscript):
            s = e.slice
            return isinstance(s, ast.Constant) and s.value == "status"
        if isinstance(e, ast.Call) and getattr(e.func, "attr", "") == "get" and e.args:
            a = e.args[0]  # r.get("status")
            return isinstance(a, ast.Constant) and a.value == "status"
        return False

    def _strs(e):
        if isinstance(e, ast.Constant) and isinstance(e.value, str):
            yield e.value
        elif isinstance(e, (ast.Tuple, ast.List, ast.Set)):
            for x in e.elts:
                yield from _strs(x)

    for top in body:
        for node in ast.walk(top):
            if not isinstance(node, ast.Compare):
                continue
            sides = [node.left, *node.comparators]
            # r.status == "x", "x" == r.status, r.status in ("x", "y")
            if any(_is_status(e) for e in sides):
                for e in sides:
                    out.update(_strs(e))
    return out


def test_writer_vocabulary_is_what_the_model_says():
    # Anchor: if the writer stops being parseable this way the census below
    # would pass empty, so require the documented three.
    assert {"running", "ok", "failed"} <= _writer_statuses()


def test_every_reader_status_literal_is_written_by_the_writer():
    written = _writer_statuses()
    checked = 0
    for path in READERS:
        lits = _reader_status_literals(path)
        checked += len(lits)
        stray = lits - written - {"error"}  # "error" bucket is reported, never written; it stays 0
        assert not stray, "%s compares status against %s, which the writer never writes (writes %s)" % (
            path.relative_to(ROOT), sorted(stray), sorted(written))
        assert "ok" in lits, "%s never counts the writer's success value 'ok'" % path.relative_to(ROOT)
    assert checked >= len(READERS)


def _client(router):
    from app.db import Base, get_session
    from app.models import CadenceJobRun

    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False},
                           poolclass=StaticPool)
    Base.metadata.create_all(bind=engine)
    S = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    now = datetime.utcnow()
    with S() as db:
        for i, st in enumerate(["ok", "ok", "ok", "failed"]):
            db.add(CadenceJobRun(job="ask_corpus_drift", status=st,
                                 started_at=now - timedelta(hours=i + 1),
                                 finished_at=now - timedelta(hours=i + 1) + timedelta(seconds=60),
                                 rows_affected=10, detail={}))
        db.add(CadenceJobRun(job="perspective_snapshots", status="running",
                             started_at=now - timedelta(minutes=5)))
        db.commit()

    def _s():
        with S() as db:
            yield db

    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_session] = _s
    return TestClient(app)


def test_sla_report_counts_ok_runs_as_successes():
    from services.active.cadence_job_sla_report.router import router
    body = _client(router).get("/api/cadence/sla-report").json()
    jobs = {j["name"]: j for j in body["jobs"]}
    assert jobs["ask_corpus_drift"]["total_runs"] == 4
    assert jobs["ask_corpus_drift"]["success_rate"] == 0.75


def test_cadence_health_counts_ok_runs_as_successes():
    from services.active.cadence_job_runs_health_api.router import router
    body = _client(router).get("/api/cadence/health").json()
    assert body["summary"] == {"total": 5, "success": 3, "failed": 1, "running": 1, "error": 0}
    assert body["overall_status"] == "degraded"
