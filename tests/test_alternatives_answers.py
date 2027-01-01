"""GET /api/alternatives/{server_id} offers each server once.

Candidate listings are grouped by listing id in SQL. Two listings of one other server (a github
and an npm listing) used to come back as two alternatives, each with its own match count. They are
now one alternative, answered by the canonical listing. A listing the held-back pool keeps apart
from its canonical is not merged (it answers as itself, as everywhere else).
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
from services.active.server_alternatives_api import logic, router as alternatives

DAY = "2026-12-20"


@pytest.fixture()
def site():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    M.Base.metadata.create_all(engine)
    db = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)()
    app = FastAPI()
    app.include_router(alternatives.router)
    app.dependency_overrides[get_session] = lambda: db
    yield db, TestClient(app)
    db.close()
    engine.dispose()


def server(db, sid, canonical=None, source="github", tools=("search_jobs",)):
    db.add(M.McpServerRegistry(server_id=sid, name=sid, registry_source=source))
    db.add(M.ServerIdentity(server_id=sid, base_key=sid, identity_key=sid, identity_class="repo",
                            canonical_server_id=canonical or sid, rule="repo_url"))
    for t in tools:
        db.add(M.McpToolListSnapshot(server_id=sid, read_date=DAY, tool_name=t, source="mcpsec_tools",
                                     observed_at=datetime(2026, 12, 20)))


def ids(body):
    return [a["server_id"] for a in body["alternatives"]]


def test_two_listings_of_one_server_are_one_alternative(site):
    db, client = site
    server(db, "a")
    server(db, "b")
    server(db, "b-npm", canonical="b", source="npm")
    db.commit()
    body = client.get("/api/alternatives/a").json()
    assert ids(body) == ["b"]
    assert body["alternatives"][0]["matching_tool_count"] == 1


def test_control_two_different_servers_stay_two(site):
    db, client = site
    server(db, "a")
    server(db, "b")
    server(db, "c")
    db.commit()
    assert ids(client.get("/api/alternatives/a").json()) == ["b", "c"]


def test_alias_only_candidate_is_offered_once(site):
    # The canonical has no tool list of its own: the alias that does is the one listing offered.
    db, client = site
    server(db, "a")
    server(db, "b", tools=())
    server(db, "b-npm", canonical="b", source="npm")
    server(db, "b-pypi", canonical="b", source="pypi", tools=("search_jobs", "other"))
    db.commit()
    assert ids(client.get("/api/alternatives/a").json()) == ["b-npm"]


def test_asking_by_alias_listing_still_merges(site):
    db, client = site
    server(db, "a")
    server(db, "a-npm", canonical="a", source="npm")
    server(db, "b")
    server(db, "b-npm", canonical="b", source="npm")
    db.commit()
    body = client.get("/api/alternatives/a-npm").json()
    assert body["server_id"] == "a"
    assert ids(body) == ["b"]


def test_listing_kept_apart_by_pool_stays_its_own_row(site, monkeypatch):
    db, client = site
    server(db, "a")
    server(db, "b")
    server(db, "b-npm", canonical="b", source="npm")
    db.commit()
    monkeypatch.setattr(logic, "pool_safe_canonical",
                        lambda _db, sid: sid if sid == "b-npm" else "b")
    assert ids(client.get("/api/alternatives/a").json()) == ["b", "b-npm"]
