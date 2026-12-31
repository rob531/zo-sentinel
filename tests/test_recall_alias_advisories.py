"""POST /api/recall/{id} answers with the advisories of every listing of the same server."""
import itertools

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app import models as M
from app.db import get_session
from services.active.config_recall_api.router import router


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


@pytest.fixture()
def recall(env):
    client, add = env
    add(*[M.McpServerRegistry(server_id=s, name=s, url=f"https://{s}.example.net/mcp") for s in ("a", "dup", "solo")])
    for s, canon in (("a", "a"), ("dup", "a"), ("solo", "solo")):
        add(M.ServerIdentity(server_id=s, canonical_server_id=canon, base_key=canon, identity_key=canon,
                             identity_class="c", rule="r"))
    for i, owners in (("ADV-1", ("a", "dup")), ("ADV-2", ("a",)), ("ADV-3", ("dup",)), ("ADV-4", ("solo",))):
        add(M.VulnAdvisory(id=i, feed="osv", severity="HIGH", source_url="https://x.example/" + i))
        add(*[M.VulnLink(advisory_id=i, server_id=o, match_basis="repo_exact", match_value="r",
                         match_confidence=1.0) for o in owners])

    def get(server_id):
        r = client.post(f"/api/recall/{server_id}")
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["server_id"] == body["requested_server_id"] == server_id
        return [f["advisory_id"] for f in body["findings"]]
    return get


def test_every_listing_of_a_server_gets_the_same_advisories_once(recall):
    assert recall("dup") == ["ADV-1", "ADV-2", "ADV-3"]
    assert recall("a") == ["ADV-1", "ADV-2", "ADV-3"]


def test_other_servers_are_unchanged(recall):
    assert recall("solo") == ["ADV-4"]
    assert recall("missing") == []


def test_identity_switch_off_answers_per_listing(recall, monkeypatch):
    monkeypatch.setenv("IDENTITY_RESOLVE", "0")
    assert recall("dup") == ["ADV-1", "ADV-3"]
    assert recall("a") == ["ADV-1", "ADV-2"]
