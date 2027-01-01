"""POST /api/standing-orders/evaluate judges the newest reading, whether or not it has a tool list."""
import itertools

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app import models as M
from app.db import get_session
from services.active.standing_orders_eval_api.router import router


@pytest.fixture()
def env(monkeypatch):
    """(client, add): the service router on its own app and an empty in-memory database."""
    monkeypatch.delenv("IDENTITY_RESOLVE", raising=False)
    monkeypatch.delenv("SERVING_FULL_MODEL_ALLOWLIST", raising=False)
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    M.Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine)
    ids = itertools.count(1)

    def session():
        with Session() as s:
            yield s

    def add(*rows):
        with Session() as s:
            for row in rows:
                col = row.__table__.columns.get("id")
                if col is not None and row.id is None and "CHAR" not in str(col.type):
                    row.id = next(ids)
            s.add_all(rows)
            s.commit()

    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_session] = session
    return TestClient(app), add


def _tools(date, tool="exec"):
    return M.McpToolListSnapshot(server_id="a", read_date=date, tool_name=tool, source="mcpsec_t")


def _shake(date, status):
    return M.McpHandshakeReading(server_id="a", read_date=date, init_status=status, tools_status=status)


def _ev(client, rules, **params):
    r = client.post("/api/standing-orders/evaluate", params={"server_id": "a", **params}, json=rules)
    assert r.status_code == 200, r.text
    s = r.json()["servers"][0]
    return s["status"], s["passed"], s["latest_read_date"]


INIT_OK = {"required_init_status": ["200"]}


@pytest.mark.parametrize("status", [401, 500])
def test_newest_reading_that_failed_is_judged(env, status):
    client, add = env
    add(_tools("2026-12-20"), _shake("2026-12-20", 200), _shake("2026-12-28", status))
    assert _ev(client, INIT_OK) == ("FAIL", False, "2026-12-28")
    assert _ev(client, {}) == ("UNKNOWN", False, "2026-12-28")
    # the earlier list is not evidence for the newer reading, in either direction
    for rules in ({"required_tools": ["exec"]}, {"forbidden_tools": ["other"]}, {"forbidden_tools": ["exec"]}):
        assert _ev(client, rules) == ("UNKNOWN", False, "2026-12-28")


def test_cutoff_selects_the_reading_before_it(env):
    client, add = env
    add(_tools("2026-12-20"), _shake("2026-12-20", 200), _shake("2026-12-28", 401))
    assert _ev(client, INIT_OK, read_date="2026-12-27") == ("PASS", True, "2026-12-20")


def test_newest_reading_good_passes(env):
    client, add = env
    add(_tools("2026-12-20"), _shake("2026-12-20", 401), _shake("2026-12-28", 200))
    assert _ev(client, INIT_OK) == ("PASS", True, "2026-12-28")
    add(_tools("2026-12-28"))
    assert _ev(client, {**INIT_OK, "required_tools": ["exec"]}) == ("PASS", True, "2026-12-28")


def test_tool_changes_still_compare_the_two_latest_lists(env):
    client, add = env
    add(_tools("2026-12-10"), _tools("2026-12-20", "other"), _shake("2026-12-15", 401))
    assert _ev(client, {}) == ("CHANGED", False, "2026-12-20")


def test_newer_tool_list_than_handshake_is_unchanged(env):
    client, add = env
    add(_tools("2026-12-20"), _shake("2026-12-10", 401))
    assert _ev(client, {"required_tools": ["exec"]}) == ("PASS", True, "2026-12-20")
    assert _ev(client, INIT_OK) == ("UNKNOWN", False, "2026-12-20")
