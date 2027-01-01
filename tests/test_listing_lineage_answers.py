"""GET /api/lineage/{server_id} answers what it knows, for every id shape (made-up names only)."""
from __future__ import annotations

from datetime import datetime

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import get_session
from app.models import McpPackageProvenance, VulnAdvisory, VulnLink
from services.active.listing_lineage_api.router import router


def _client():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    for model in (McpPackageProvenance, VulnAdvisory, VulnLink):
        model.__table__.create(engine, checkfirst=True)
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    app = FastAPI()
    app.include_router(router)

    def override():
        with factory() as s:
            yield s

    app.dependency_overrides[get_session] = override
    return TestClient(app), factory


def _prov(server_id, ecosystem, package, version="1.0.0", when=datetime(2026, 12, 1)):
    return McpPackageProvenance(
        server_id=server_id, ecosystem=ecosystem, package=package, package_version=version,
        listing_url="https://example.com/" + server_id, repo_url="https://example.com/r/" + package,
        attestation="att", trail={"listing": "l"}, source="test", checked_at=when,
    )


def test_advisory_is_answered_without_a_provenance_row():
    client, factory = _client()
    with factory() as s:
        s.add(VulnAdvisory(id="ADV-1", feed="osv", severity="HIGH", ecosystem="npm", package="pkg-x",
                           source_url="https://example.com/adv/1"))
        s.add(VulnLink(advisory_id="ADV-1", server_id="srv-a", match_basis="package_exact",
                       match_value="pkg-x", match_confidence=1.0))
        s.commit()
    body = client.get("/api/lineage/srv-a").json()
    assert body["status"] == "UNKNOWN"  # no provenance: still unknown
    assert [v["advisory_id"] for v in body["vulnerabilities"]] == ["ADV-1"]
    assert body["vulnerability_status"] == "KNOWN"


def test_server_without_anything_stays_unknown():
    client, _ = _client()
    body = client.get("/api/lineage/srv-none").json()
    assert body["status"] == "UNKNOWN" and body["vulnerabilities"] == [] and body["packages"] == []


def test_id_containing_slash_is_routed():
    client, factory = _client()
    with factory() as s:
        s.add(_prov("io.example.owner/server", "npm", "pkg-s"))
        s.commit()
    r = client.get("/api/lineage/io.example.owner/server")
    assert r.status_code == 200
    assert r.json()["server_id"] == "io.example.owner/server"
    assert r.json()["package"]["name"] == "pkg-s"


def test_every_package_of_a_server_is_in_the_answer():
    client, factory = _client()
    with factory() as s:
        s.add_all([_prov("srv-b", "npm", "pkg-a"), _prov("srv-b", "PyPI", "pkg-b", "0.3.0")])
        s.commit()
    body = client.get("/api/lineage/srv-b").json()
    assert body["status"] == "KNOWN"
    assert {(p["ecosystem"], p["name"]) for p in body["packages"]} == {("npm", "pkg-a"), ("PyPI", "pkg-b")}
    assert body["package"]["name"] in {"pkg-a", "pkg-b"}  # the existing single-package fields remain

