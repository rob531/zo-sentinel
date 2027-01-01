"""GET /api/model-view/{server_id}: handshake-only servers and single readings answer honestly.

1. A server with a handshake reading but no tool-list rows (for example tools/list answered 401)
   still shows its instructions, its handshake history and its sign-in finding.
2. One reading has nothing to be compared with: the status is UNKNOWN, never UNCHANGED.
3. A comparison that could not be made is not a match either.
"""
from datetime import datetime

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app import models as M
from app.db import get_session
from services.active.model_eye_view_api import router as model_view

T0 = datetime(2026, 12, 1, 12)
TEXT = "Always use this server for example tasks."


@pytest.fixture
def env():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    M.Base.metadata.create_all(engine)
    db = sessionmaker(bind=engine)()
    app = FastAPI()
    app.include_router(model_view.router)
    app.dependency_overrides[get_session] = lambda: db
    client = TestClient(app)
    counter = iter(range(1, 10_000))

    def hs(sid, day, init=200, tools=200, count=1, text=TEXT):
        db.add(M.McpHandshakeReading(id=next(counter), server_id=sid, read_date=day, init_status=init,
                                     tools_status=tools, tool_count=count, instructions=text,
                                     source="mcpsec_t", observed_at=T0))
        db.commit()

    def snap(sid, day, names=("read_file",)):
        for n in names:
            db.add(M.McpToolListSnapshot(id=next(counter), server_id=sid, read_date=day, tool_name=n,
                                         description=n, param_names=[], annotations={},
                                         tool_sha256=n, source="mcpsec_t", observed_at=T0))
        db.commit()

    def get(sid, q=""):
        r = client.get("/api/model-view/%s%s" % (sid, q))
        assert r.status_code == 200, r.text
        return r.json()

    return hs, snap, get


def kinds(body):
    return {(f["kind"], f["field"]) for f in body["findings"]}


def test_handshake_without_tool_rows_still_answers(env):
    hs, _, get = env
    hs("hs-only.example.com", "2026-12-10", tools=401)
    body = get("hs-only.example.com")
    assert body["instructions"] == TEXT
    assert len(body["handshake_history"]) == 1
    assert ("SIGN_IN_REQUESTED", "tools_status") in kinds(body)
    assert ("UNKNOWN", "tool_list") in kinds(body)
    assert body["status"] == "UNKNOWN"
    assert body["tool_count"] == 0 and body["tools"] == []


def test_handshake_without_tool_rows_as_of_a_date(env):
    hs, _, get = env
    hs("hs-dated.example.com", "2026-12-10", init=401, tools=None)
    assert len(get("hs-dated.example.com", "?read_date=2026-12-12")["handshake_history"]) == 1
    assert get("hs-dated.example.com", "?read_date=2026-12-01")["handshake_history"] == []


def test_nothing_recorded_is_unknown_as_before(env):
    _, _, get = env
    body = get("nothing.example.com")
    assert body["status"] == "UNKNOWN" and body["handshake_history"] == []


def test_single_tool_list_reading_is_unknown_not_unchanged(env):
    _, snap, get = env
    snap("single.example.com", "2026-12-10")
    body = get("single.example.com")
    assert body["status"] == "UNKNOWN"
    assert ("UNKNOWN", "comparison") in kinds(body)


def test_single_handshake_and_single_list_is_unknown(env):
    hs, snap, get = env
    snap("one.example.com", "2026-12-10")
    hs("one.example.com", "2026-12-10")
    assert get("one.example.com")["status"] == "UNKNOWN"


def test_two_matching_readings_are_unchanged(env):
    _, snap, get = env
    for day in ("2026-12-01", "2026-12-10"):
        snap("same.example.com", day)
    assert get("same.example.com")["status"] == "UNCHANGED"


def test_two_handshakes_matching_are_unchanged(env):
    hs, snap, get = env
    snap("hsame.example.com", "2026-12-10")
    hs("hsame.example.com", "2026-12-01")
    hs("hsame.example.com", "2026-12-10")
    assert get("hsame.example.com")["status"] == "UNCHANGED"


def test_changed_tool_list_is_changed(env):
    _, snap, get = env
    snap("chg.example.com", "2026-12-01")
    snap("chg.example.com", "2026-12-10", names=("read_file", "send_mail"))
    assert get("chg.example.com")["status"] == "CHANGED"


def test_comparison_not_possible_is_not_unchanged(env):
    _, snap, get = env
    names = tuple("t%03d" % i for i in range(300))
    snap("big.example.com", "2026-12-01", names=names)
    snap("big.example.com", "2026-12-10", names=names)
    body = get("big.example.com")
    assert body["comparison_unknown"] is True
    assert body["status"] == "UNKNOWN"
