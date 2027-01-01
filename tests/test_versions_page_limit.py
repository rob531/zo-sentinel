"""GET /versions/{id} counts toward the same per-address page limit as /evidence/{id}."""
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app import db as D
from app import public_pages as P
from app.main import app
from app.models import Base, McpServerRegistry


@pytest.fixture
def client(monkeypatch):
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine)
    with factory() as s:
        s.add(McpServerRegistry(server_id="n", name="n", url="https://www.npmjs.com/package/n8n"))
        s.commit()
    monkeypatch.setattr(P, "_session", factory)
    monkeypatch.setattr(D, "SessionLocal", factory)
    monkeypatch.setattr(D, "RequestSessionLocal", factory)
    monkeypatch.setattr(P, "PAGE_LIMITER", P._RateLimiter())
    monkeypatch.setenv("VERSION_RATINGS", "1")
    monkeypatch.setenv("PUBLIC_PAGE_LIMIT_PER_MIN", "2")
    monkeypatch.setenv("PUBLIC_PAGE_LIMIT_ENFORCE", "1")
    return TestClient(app, raise_server_exceptions=False)


def _codes(client, path, ip, n=4):
    return [client.get(path, headers={"fly-client-ip": ip}).status_code for _ in range(n)]


def test_versions_follows_the_page_limit(client):
    evidence = _codes(client, "/evidence/n", "192.0.2.1")
    versions = _codes(client, "/versions/n", "192.0.2.2")
    assert evidence == [200, 200, 429, 429]
    assert versions == evidence


def test_versions_unlimited_when_no_page_limit_is_set(client, monkeypatch):
    monkeypatch.delenv("PUBLIC_PAGE_LIMIT_PER_MIN")
    assert _codes(client, "/versions/n", "192.0.2.3") == [200] * 4


def test_versions_switched_off_answers_not_found_and_does_not_count(client, monkeypatch):
    monkeypatch.setenv("VERSION_RATINGS", "0")
    assert _codes(client, "/versions/n", "192.0.2.4") == [404] * 4
    assert _codes(client, "/evidence/n", "192.0.2.4", 2) == [200, 200]
