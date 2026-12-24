"""/servers/{id}/scoring-status reports when a server was last scored, however long ago.

Before: last_scored_at was filled only from scores inside the 7-day `unscored`
window, so a server scored on 2026-10-26 answered unscored=true,
last_scored_at=null, overall_scored=true: null read as "never scored".
`unscored` keeps its 7-day meaning; only the timestamp is made true.
"""
from __future__ import annotations

import os
import pathlib
import sys
from datetime import datetime, timedelta

import pytest

os.environ.setdefault("DATABASE_URL", "sqlite://")
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

NOW = datetime.utcnow()
OLD = NOW - timedelta(days=59)
OLDER = NOW - timedelta(days=90)
RECENT = NOW - timedelta(days=1)


@pytest.fixture()
def client():
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.db import Base, get_session
    from app.main import app
    from app.models import McpLlmAxisScore, McpServerRegistry

    eng = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(eng)
    make = sessionmaker(bind=eng, autoflush=False, autocommit=False)

    def score(i, sid, axis, at):
        return McpLlmAxisScore(id=i, server_id=sid, axis_name=axis, label="LOW", p_top=0.9,
                               escalated=False, model_version=f"v{i}", scored_at=at)

    with make() as s:
        s.add_all([
            McpServerRegistry(server_id=sid, name=sid, registry_source="npm")
            for sid in ("stale", "recent", "never", "mixed", "undated")
        ] + [
            score(1, "stale", "overall_risk", OLDER),
            score(2, "stale", "overall_risk", OLD),
            score(3, "stale", "auth_strength", OLDER),
            score(4, "recent", "overall_risk", RECENT),
            score(5, "mixed", "overall_risk", OLD),
            score(6, "mixed", "auth_strength", RECENT),
            score(7, "undated", "overall_risk", None),
        ])
        s.commit()
        # scored_at has a server default, so force the undated row to NULL
        s.query(McpLlmAxisScore).filter_by(id=7).update({"scored_at": None})
        s.commit()

    def _session():
        s = make()
        try:
            yield s
        finally:
            s.close()

    previous = dict(app.dependency_overrides)
    app.dependency_overrides[get_session] = _session
    try:
        yield TestClient(app, raise_server_exceptions=False)
    finally:
        app.dependency_overrides.clear()
        app.dependency_overrides.update(previous)


def _status(client, sid):
    r = client.get(f"/servers/{sid}/scoring-status")
    assert r.status_code == 200, r.text
    return r.json()["status"]


def _ts(value):
    return datetime.fromisoformat(value) if value else None


def test_stale_server_reports_its_real_last_score(client):
    st = _status(client, "stale")
    assert st["overall_scored"] is True
    assert st["unscored"] is True  # 7-day meaning unchanged
    assert _ts(st["last_scored_at"]) == OLD  # newest, not first/oldest, not null


def test_scored_server_never_reads_null_last_scored(client):
    for sid in ("stale", "recent", "mixed"):
        st = _status(client, sid)
        assert st["overall_scored"] and st["last_scored_at"] is not None, (sid, st)


def test_recent_and_mixed_keep_window_semantics(client):
    rec = _status(client, "recent")
    assert rec["unscored"] is False and _ts(rec["last_scored_at"]) == RECENT
    mix = _status(client, "mixed")
    assert mix["unscored"] is False and _ts(mix["last_scored_at"]) == RECENT


def test_never_scored_stays_null(client):
    st = _status(client, "never")
    assert st == {**st, "unscored": True, "last_scored_at": None, "overall_scored": False}


def test_undated_rows_do_not_invent_a_timestamp(client):
    # control (a): a row with no scored_at must not become a date
    st = _status(client, "undated")
    assert st["last_scored_at"] is None and st["unscored"] is True


def test_unknown_server_404(client):
    assert client.get("/servers/nope/scoring-status").status_code == 404
