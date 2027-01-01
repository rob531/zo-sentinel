"""GET /api/action-safety/{server_id} answers only what the readings show.

- Sign-in: a handshake that never got an answer (failed initialize, no statuses) is UNKNOWN, not
  "no sign-in needed". 401/403 is True; only a tool list given without sign-in is False. An answered
  initialize alone is UNKNOWN: a server can answer it openly and still demand sign-in for its tools.
- A newer names-only tool list does not hide the recorded retry-safety and undo facts of an older
  detailed list. Each tool carries the date of the read its facts come from, and a tool the newest
  read no longer lists is marked, and not counted as current.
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
from services.active.action_safety_facts_api import router as action_safety

D1, D2, D3 = "2026-12-20", "2026-12-27", "2026-12-28"


@pytest.fixture()
def site():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    M.Base.metadata.create_all(engine)
    db = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)()
    app = FastAPI()
    app.include_router(action_safety.router)
    app.dependency_overrides[get_session] = lambda: db
    yield db, TestClient(app)
    db.close()
    engine.dispose()


def tool(db, sid, day, name, source, annotations=None):
    db.add(M.McpToolListSnapshot(
        server_id=sid, read_date=day, tool_name=name, annotations=annotations,
        tool_sha256="a" * 64, source=source, observed_at=datetime(2026, 12, 28, 12),
    ))


def shake(db, sid, day, init, tools):
    db.add(M.McpHandshakeReading(
        server_id=sid, read_date=day, init_status=init, tools_status=tools,
        source="mcpsec_read", observed_at=datetime(2026, 12, 28, 12),
    ))


@pytest.mark.parametrize("init,tools,want", [
    (500, None, "UNKNOWN"),
    (None, None, "UNKNOWN"),
    (500, 500, "UNKNOWN"),
    (200, 500, "UNKNOWN"),
    (200, 401, True),
    (401, None, True),
    (None, 403, True),
    (200, 200, False),
    (200, None, "UNKNOWN"),
])
def test_sign_in_required_only_from_evidence(site, init, tools, want):
    db, client = site
    tool(db, "s", D3, "run_job", "mcpsec_read", {"idempotentHint": True})
    shake(db, "s", D3, init, tools)
    db.commit()
    body = client.get("/api/action-safety/s").json()
    assert body["handshake"]["sign_in_required"] == want


def test_no_reading_sign_in_unknown(site):
    db, client = site
    tool(db, "s", D3, "run_job", "mcpsec_read", {"idempotentHint": True})
    db.commit()
    assert client.get("/api/action-safety/s").json()["handshake"]["sign_in_required"] == "UNKNOWN"


def test_newer_names_only_list_keeps_detailed_facts(site):
    db, client = site
    tool(db, "s", D1, "delete_item", "mcpsec_read", {"idempotentHint": False, "undoTools": ["restore_item"]})
    tool(db, "s", D2, "list_items", "a2ui_read")
    db.commit()
    body = client.get("/api/action-safety/s").json()
    by = {t["tool_name"]: t for t in body["tools"]}
    assert set(by) == {"delete_item", "list_items"}
    assert body["tools"][0]["tool_name"] == "delete_item"
    assert by["delete_item"]["retry_safety_status"] == "DECLARED_NOT_IDEMPOTENT"
    assert by["delete_item"]["undo_tool"] == "restore_item"
    assert by["list_items"]["retry_safety_status"] == "UNKNOWN"
    assert by["list_items"]["undo_tool"] == "UNKNOWN"
    assert body["read_date"] == D2
    assert (by["delete_item"]["read_date"], by["delete_item"]["in_latest_read"]) == (D1, False)
    assert (by["list_items"]["read_date"], by["list_items"]["in_latest_read"]) == (D2, True)
    assert body["tool_count"] == 1 and body["not_in_latest_read_count"] == 1


def test_tool_in_both_lists_answers_from_detailed_row(site):
    db, client = site
    tool(db, "s", D1, "delete_item", "mcpsec_read", {"idempotentHint": True})
    tool(db, "s", D2, "delete_item", "a2ui_read")
    db.commit()
    body = client.get("/api/action-safety/s").json()
    assert [t["tool_name"] for t in body["tools"]] == ["delete_item"]
    assert body["tools"][0]["retry_safety_status"] == "DECLARED_IDEMPOTENT"
    assert body["tools"][0]["read_date"] == D1 and body["tools"][0]["in_latest_read"] is True
    assert body["tool_count"] == 1 and body["not_in_latest_read_count"] == 0


def test_older_names_only_tool_missing_from_newer_detailed_list_is_marked(site):
    db, client = site
    tool(db, "s", D1, "old_tool", "a2ui_read")
    tool(db, "s", D2, "new_tool", "mcpsec_read", {"idempotentHint": True})
    db.commit()
    by = {t["tool_name"]: t for t in client.get("/api/action-safety/s").json()["tools"]}
    assert by["old_tool"]["in_latest_read"] is False and by["new_tool"]["in_latest_read"] is True


def test_a_long_list_drops_gone_tools_before_current_ones(site):
    db, client = site
    for i in range(150):
        tool(db, "s", D1, f"gone_{i:03}", "mcpsec_read", {"idempotentHint": True})
        tool(db, "s", D2, f"now_{i:03}", "a2ui_read")
    db.commit()
    body = client.get("/api/action-safety/s").json()
    assert body["truncated"] is True and len(body["tools"]) == 200
    assert sum(t["in_latest_read"] for t in body["tools"]) == 150
    assert body["tool_count"] == 150 and body["not_in_latest_read_count"] == 150


def test_asked_date_answers_only_that_date(site):
    db, client = site
    tool(db, "s", D1, "delete_item", "mcpsec_read", {"idempotentHint": False})
    tool(db, "s", D2, "list_items", "a2ui_read")
    db.commit()
    body = client.get(f"/api/action-safety/s?read_date={D2}").json()
    assert [t["tool_name"] for t in body["tools"]] == ["list_items"]
    past = client.get(f"/api/action-safety/s?read_date={D1}").json()
    assert [t["tool_name"] for t in past["tools"]] == ["delete_item"] and past["tool_count"] == 1
    assert past["tools"][0]["read_date"] == D1 and past["tools"][0]["in_latest_read"] is False


def test_single_source_unchanged(site):
    db, client = site
    tool(db, "s", D2, "b", "mcpsec_read", {"idempotentHint": True})
    tool(db, "s", D2, "a", "mcpsec_read", {"idempotentHint": False})
    db.commit()
    body = client.get("/api/action-safety/s").json()
    assert [t["tool_name"] for t in body["tools"]] == ["a", "b"]
    assert body["status"] == "KNOWN"
