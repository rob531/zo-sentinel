"""GET /api/changes/{id}: the status says only what two recorded readings establish."""
import itertools

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import get_session
from app.models import Base, McpHandshakeReading, McpToolListSnapshot
from services.active.approval_change_ledger_api.router import router

_ids = itertools.count(1)


@pytest.fixture
def api():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    db = sessionmaker(bind=engine)()
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_session] = lambda: db
    client = TestClient(app)

    def get(*rows, q=""):
        db.add_all(rows)
        db.commit()
        r = client.get("/api/changes/s" + q)
        assert r.status_code == 200, r.text
        return r.json()

    yield get
    db.close()
    engine.dispose()


def snap(day, tool="pay", **kw):
    return McpToolListSnapshot(id=next(_ids), server_id="s", read_date=day, tool_name=tool, source="mcpsec_x", **kw)


def shake(day, **kw):
    return McpHandshakeReading(id=next(_ids), server_id="s", read_date=day, **kw)


@pytest.mark.parametrize("q", ["", "?since=2026-12-01"])
def test_one_reading_is_unknown(api, q):
    b = api(snap("2026-12-01"), q=q)
    assert b["status"] == "UNKNOWN", b
    assert b["not_comparable"] == ["only one reading"]
    assert b["compared"] == {"earlier": "2026-12-01", "later": None}


def test_since_the_latest_of_several_readings_is_unknown(api):
    b = api(snap("2026-12-01"), snap("2026-12-08"), q="?since=2026-12-08")
    assert b["status"] == "UNKNOWN", b
    assert b["not_comparable"] == ["no reading later than the since date"]


@pytest.mark.parametrize("q", ["", "?since=2026-12-01"])
def test_two_identical_readings_are_unchanged(api, q):
    b = api(snap("2026-12-01"), snap("2026-12-08"), q=q)
    assert b["status"] == "UNCHANGED" and "not_comparable" not in b, b
    assert b["compared"] == {"earlier": "2026-12-01", "later": "2026-12-08"}


def _three_dates():
    return [snap("2026-12-01", "a"), snap("2026-12-08", "a"), snap("2026-12-15", "a"), snap("2026-12-15", "b")]


@pytest.mark.parametrize("since", ["2026-12-01", "2026-12-08"])
def test_since_compares_with_the_most_recent_reading(api, since):
    b = api(*_three_dates(), q="?since=" + since)
    assert b["status"] == "CHANGED" and b["added"] == ["b"], b
    assert b["compared"] == {"earlier": since, "later": "2026-12-15"}


def test_since_without_a_reading_stays_unknown(api):
    assert api(*_three_dates(), q="?since=2026-12-02") == {"status": "UNKNOWN"}


@pytest.mark.parametrize("q,earlier", [("", "2026-12-08"), ("?since=2026-12-01", "2026-12-01")])
def test_a_newer_empty_tool_list_removes_every_tool(api, q, earlier):
    b = api(snap("2026-12-01"), snap("2026-12-08"),
            shake("2026-12-15", init_status=200, tools_status=200, tool_count=0), q=q)
    assert b["status"] == "CHANGED" and b["removed"] == ["pay"] and b["added"] == [], b
    assert b["compared"] == {"earlier": earlier, "later": "2026-12-15"}


def test_an_empty_tool_list_after_one_snapshot_is_a_second_reading(api):
    b = api(snap("2026-12-01"), shake("2026-12-15", init_status=200, tools_status=200, tool_count=0))
    assert b["status"] == "CHANGED" and b["removed"] == ["pay"], b


@pytest.mark.parametrize("extra", [dict(init_status=401, tools_status=401), dict(init_status=200, tools_status=403),
                                   dict(init_status=200, tools_status=503), dict(init_status=401)])
def test_a_newer_unread_tool_list_is_unknown(api, extra):
    b = api(snap("2026-12-01"), snap("2026-12-08"), shake("2026-12-15", **extra))
    assert b["status"] == "UNKNOWN", b
    assert "2026-12-15" in b["not_comparable"][0]


def test_a_recorded_change_stands_when_a_newer_tool_list_was_not_read(api):
    b = api(snap("2026-12-01"), snap("2026-12-08", "b"), shake("2026-12-15", init_status=401, tools_status=401))
    assert b["status"] == "CHANGED" and b["added"] == ["b"] and b["not_comparable"], b


def test_a_newer_matching_handshake_does_not_invent_removals(api):
    b = api(snap("2026-12-01"), snap("2026-12-08"),
            shake("2026-12-15", init_status=200, tools_status=200, tool_count=1))
    assert b["status"] == "UNCHANGED" and b["removed"] == [], b
    assert b["compared"]["later"] == "2026-12-08" and b["receipt"]["read_date"] == "2026-12-15"


def test_an_older_handshake_does_not_affect_the_comparison(api):
    b = api(snap("2026-12-01"), snap("2026-12-08"), shake("2026-12-05", init_status=401, tools_status=401))
    assert b["status"] == "UNCHANGED", b
