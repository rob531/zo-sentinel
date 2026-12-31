"""The perspectives routes answer with saved views only. Watchlist entries share the table and stay with /api/watchlist."""
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import clerk_m2m_auth
import perspective_admin_api
import perspective_diff_service
import perspective_query_api
import verdict_breakdown_api
import verdict_watchlist_service
from app.db import get_session
from app.models import Base, McpServerRegistry
from perspective_model import create_perspective


@pytest.fixture
def world():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    db = sessionmaker(bind=engine)()
    db.add(McpServerRegistry(server_id="s1", name="s1", registry_source="x", risk_tier="LOW", scan_count=1))
    db.commit()
    view = create_perspective(db, "Low risk", {"risk_tier": ["LOW"]}, "admin_1").id
    app, who = FastAPI(), {"id": "u1", "role": "public"}
    for m in (verdict_watchlist_service, perspective_admin_api, perspective_diff_service, perspective_query_api):
        app.include_router(m.router)
    app.dependency_overrides[get_session] = lambda: db
    app.dependency_overrides[clerk_m2m_auth.get_principal] = lambda: clerk_m2m_auth.Principal(
        user_id=who["id"], role=who["role"])
    app.dependency_overrides[verdict_breakdown_api.get_principal] = lambda: verdict_breakdown_api.Principal(
        user_id=who["id"], role=who["role"])
    c = TestClient(app, raise_server_exceptions=False)
    assert c.post("/api/watchlist", json={"server_id": "s1", "decision": "waived", "reason": "r1"}).status_code == 201
    entry = c.get("/api/watchlist").json()["items"][0]["id"]
    who["id"] = "u2"
    return c, who, view, entry


def test_the_list_holds_saved_views_only(world):
    c, _, view, _ = world
    r = c.get("/api/perspectives")
    assert r.status_code == 200 and [p["id"] for p in r.json()["perspectives"]] == [view]


@pytest.mark.parametrize("path", ["", "/servers", "/diff"])
def test_an_entry_is_not_a_perspective(world, path):
    c, _, view, entry = world
    assert c.get(f"/api/perspectives/{view}{path}").status_code != 404
    assert c.get(f"/api/perspectives/{entry}{path}").status_code == 404


def test_nor_for_an_admin(world):
    c, who, _, entry = world
    who["role"] = "admin"
    assert c.put(f"/api/perspectives/{entry}", json={"name": "x"}).status_code == 404
    assert c.delete(f"/api/perspectives/{entry}").status_code == 404
    assert c.get("/api/watchlist").json()["count"] == 1


def test_the_owner_still_has_the_entry(world):
    c, who, _, _ = world
    assert c.get("/api/watchlist").json()["count"] == 0
    who["id"] = "u1"
    assert c.get("/api/watchlist").json()["items"][0]["reason"] == "r1"
