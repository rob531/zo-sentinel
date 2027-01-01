"""GET /api/families/{id}: the newest list is the one reported, and a dated ask keeps that day's readings."""
import itertools

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import get_session
from app.models import Base, McpHandshakeReading, McpToolListSnapshot
from services.active.server_family_api.router import router

_ids = itertools.count(1)


@pytest.fixture
def ask():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    db = sessionmaker(bind=engine)()
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_session] = lambda: db
    client = TestClient(app)

    def run(*rows, **params):
        db.add_all(rows)
        db.commit()
        r = client.get("/api/families/t1", params=params)
        assert r.status_code == 200, r.text
        return r.json()

    yield run
    db.close()
    engine.dispose()


def snap(sid, source="mcpsec_x", tool="alpha", day="2026-12-20", **kw):
    return McpToolListSnapshot(id=next(_ids), server_id=sid, read_date=day, tool_name=tool, source=source, **kw)


def shake(sid, day, tools_status):
    return McpHandshakeReading(server_id=sid, read_date=day, init_status=200, tools_status=tools_status)


def test_newer_detailed_list_beats_older_names_only_list(ask):
    body = ask(snap("t1", "a2ui_x", "old_tool", "2026-11-01"), snap("t1", "mcpsec_x", "new_tool", "2026-12-20"))
    assert body["tool_set"]["read_date"] == "2026-12-20"
    assert body["tool_set"]["tools"] == ["new_tool"]
    assert body["tool_set"]["source_kind"] == "detailed"


def test_family_is_matched_on_the_newest_list(ask):
    body = ask(snap("t1", "a2ui_x", "old_tool", "2026-11-01"), snap("t1", "mcpsec_x", "new_tool", "2026-12-20"),
               snap("o1", "mcpsec_x", "new_tool", "2026-12-20"), snap("o2", "a2ui_x", "old_tool", "2026-11-01"))
    assert [a["server_id"] for a in body["addresses"]] == ["o1"]


def test_same_day_names_only_still_outranks_detailed(ask):
    body = ask(snap("t1", "a2ui_x", "a", "2026-12-20"), snap("t1", "a2ui_x", "b", "2026-12-20"),
               snap("t1", "mcpsec_x", "c", "2026-12-20"))
    assert body["tool_set"]["source_kind"] == "names_only" and body["tool_set"]["tools"] == ["a", "b"]


def test_dated_ask_compares_that_days_detailed_lists_despite_a_later_one(ask):
    body = ask(snap("t1", tool="search", day="2026-12-10", description="Reads a file"),
               snap("o1", tool="search", day="2026-12-10", description="Writes a file"),
               snap("t1", tool="search", day="2026-12-20", description="Reads a file"),
               date="2026-12-10")
    (address,) = body["addresses"]
    assert address["differences"]["status"] == "differences"
    assert address["differences"]["tools"][0]["tool_name"] == "search"


def test_dated_ask_keeps_that_days_handshake_despite_a_later_one(ask):
    body = ask(snap("t1", tool="search", day="2026-12-10"), snap("o1", tool="search", day="2026-12-10"),
               shake("t1", "2026-12-10", 401), shake("o1", "2026-12-10", 200),
               shake("t1", "2026-12-20", 200), shake("o1", "2026-12-20", 503),
               date="2026-12-10")
    assert body["anonymous_state"] == "sign_in_required"
    assert body["handshake"]["read_date"] == "2026-12-10"
    assert body["addresses"][0]["anonymous_state"] == "anonymous_listed"


def test_dated_ask_uses_newest_handshake_on_or_before_the_day(ask):
    body = ask(snap("t1", tool="search", day="2026-12-10"),
               shake("t1", "2026-12-05", 401), shake("t1", "2026-12-20", 200), date="2026-12-10")
    assert body["handshake"]["read_date"] == "2026-12-05"


def test_undated_ask_still_uses_the_newest_handshake(ask):
    body = ask(snap("t1", tool="search"), shake("t1", "2026-12-05", 401), shake("t1", "2026-12-20", 200))
    assert body["handshake"]["read_date"] == "2026-12-20"
