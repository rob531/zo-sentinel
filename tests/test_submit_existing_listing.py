"""POST /api/submit answers "exists" with the listing already registered at that address."""
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import verdict_breakdown_api as V
from app.db import get_session
from app.models import Base, McpServerRegistry, ServerIdentity

REPO = "https://github.com/acme/plain-server"


@pytest.fixture
def ctx(monkeypatch):
    monkeypatch.delenv("IDENTITY_RESOLVE", raising=False)
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine)
    with factory() as s:
        for sid, url, tier in (("plain", REPO, "CRITICAL"), ("dotgit", "https://github.com/acme/other.git", "LOW"),
                               ("canon", "https://github.com/acme/canon", "MEDIUM"),
                               ("alias", "https://registry.example.com/acme-canon", None)):
            s.add(McpServerRegistry(server_id=sid, name=sid, url=url, registry_source="github", risk_tier=tier))
        for sid, canon in (("alias", "canon"), ("canon", "canon")):
            s.add(ServerIdentity(server_id=sid, base_key="k", identity_key="k", identity_class="merged",
                                 canonical_server_id=canon, rule="test"))
        s.commit()
    app = FastAPI()
    app.include_router(V.router)

    def _session():
        with factory() as s:
            yield s
    app.dependency_overrides[get_session] = _session
    app.dependency_overrides[V.get_principal] = lambda: V.Principal(user_id="u", role="admin")
    return TestClient(app), factory


def _submit(client, url):
    r = client.post("/api/submit", json={"url": url})
    assert r.status_code == 200, r.text
    return r.json()


@pytest.mark.parametrize("url,sid", [
    (REPO, "plain"),
    (REPO + "/", "plain"),
    (REPO + ".git", "plain"),
    ("http://www.github.com/acme/plain-server", "plain"),
    ("https://GitHub.com/acme/plain-server", "plain"),
    ("https://github.com/acme/other", "dotgit"),
    ("https://registry.example.com/acme-canon", "canon"),
])
def test_registered_address_answers_exists(ctx, url, sid):
    client, factory = ctx
    assert _submit(client, url) == {"status": "exists", "server_id": sid}
    with factory() as s:
        assert s.query(McpServerRegistry).count() == 4


def test_registered_listing_is_preferred_to_an_earlier_submission(ctx):
    client, factory = ctx
    with factory() as s:
        import hashlib
        s.add(McpServerRegistry(server_id=hashlib.md5(REPO.encode(), usedforsecurity=False).hexdigest(), name=REPO, url=REPO,
                                registry_source="user_submission", verdict="unreviewed"))
        s.commit()
    assert _submit(client, REPO) == {"status": "exists", "server_id": "plain"}


@pytest.mark.parametrize("url", [
    "https://github.com/acme/plain-server-two",
    "https://github.com/acme",
    REPO + "/tree/main/sub",
    "http://localhost:9000/mcp",
])
def test_new_address_is_submitted_once(ctx, url):
    client, _ = ctx
    first = _submit(client, url)
    assert first["status"] == "submitted"
    assert _submit(client, url) == {"status": "exists", "server_id": first["server_id"]}
    assert _submit(client, url + "/") == {"status": "exists", "server_id": first["server_id"]}


def test_non_http_address_is_refused(ctx):
    client, _ = ctx
    assert client.post("/api/submit", json={"url": "ftp://example.com"}).status_code == 400
