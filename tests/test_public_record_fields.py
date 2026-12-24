"""Public GET routes return public record fields only.

Account identifiers and reviewer notes belong to the signed-in and admin routes. This seeds rows
whose private columns hold marker strings, calls every GET route of the real app with no
credentials, and requires that no marker appears in any response. Sweeping the mounted app, rather
than naming modules, means a service promoted later is covered without editing this file.

Hermetic: in-memory sqlite, no network.
"""
from __future__ import annotations

import os
import pathlib
import sys

import pytest

os.environ.setdefault("DATABASE_URL", "sqlite://")
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

SUBMITTER = "marker-submitter-7f3a"
NOTE = "marker-reviewer-note-7f3a"
CREATOR = "marker-creator-7f3a"
EXPLANATION = "The maintainer is an established organisation."
MARKERS = (SUBMITTER, NOTE, CREATOR)


@pytest.fixture()
def client():
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.db import Base, get_session
    from app.main import app
    from app.models import McpScoreDispute, McpServerRegistry, Perspective

    eng = create_engine("sqlite://", connect_args={"check_same_thread": False},
                        poolclass=StaticPool)
    Base.metadata.create_all(eng)
    make = sessionmaker(bind=eng, autoflush=False, autocommit=False)
    with make() as s:
        s.add(McpServerRegistry(server_id="srv1", name="Example MCP",
                                url="https://example.test/mcp", registry_source="test"))
        s.add(McpScoreDispute(id=1, server_id="srv1", submitted_by=SUBMITTER,
                              proposed_overall_risk="LOW", proposed_axes={"auth_strength": "STRONG"},
                              reason_category="other", explanation=EXPLANATION,
                              status="rejected", admin_note=NOTE))
        s.add(Perspective(id="p1", name="Example", facet_filters={}, created_by=CREATOR))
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
        yield TestClient(app, raise_server_exceptions=False, follow_redirects=False)
    finally:
        app.dependency_overrides.clear()
        app.dependency_overrides.update(previous)


def test_dispute_detail_keeps_the_public_record(client):
    r = client.get("/disputes/1")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["status"] == "rejected" and body["explanation"] == EXPLANATION
    assert body["proposed_axes"] == {"auth_strength": "STRONG"}
    assert not {"submitted_by", "admin_note"} & set(body)


def test_server_disputes_keep_the_public_record(client):
    r = client.get("/servers/srv1/disputes")
    assert r.status_code == 200, r.text
    (row,) = r.json()
    assert row["status"] == "rejected" and row["explanation"] == EXPLANATION
    assert not {"submitted_by", "admin_note"} & set(row)


def test_no_anonymous_get_returns_a_private_field(client):
    values = {"dispute_id": "1", "server_id": "srv1", "perspective_id": "p1"}
    answered, leaks = set(), []
    for path, ops in client.app.openapi()["paths"].items():
        if "get" not in ops:
            continue
        url = path
        for p in ops["get"].get("parameters", []):
            if p["in"] == "path":
                url = url.replace("{%s}" % p["name"], values.get(p["name"], "1"))
        r = client.get(url)
        if r.status_code == 200:
            answered.add(path)
        if any(m in r.text for m in MARKERS):
            leaks.append(path)
    # The sweep must really have reached the dispute routes, or a clean result means nothing.
    assert {"/disputes/{dispute_id}", "/servers/{server_id}/disputes"} <= answered
    assert leaks == []
