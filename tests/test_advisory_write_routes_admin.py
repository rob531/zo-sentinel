"""Advisory records enter through one importer, and every mounted feed or advisory write route
asks for a signed-in admin."""
import re

import pytest
import requests
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

import app.main as main
from app.models import Base, VulnAdvisory
from vuln_osv_ingestor import ingest


def _write_routes():
    return sorted((method.upper(), path) for path, ops in main.app.openapi()["paths"].items()
                  if re.match(r"/api/(?:feed|vuln)(?:/|$)", path)
                  for method in ops if method in ("post", "put", "patch", "delete"))


@pytest.fixture
def client(monkeypatch):
    def _no_network(*_a, **_k):
        raise AssertionError("no outbound request expected")
    monkeypatch.setattr(requests, "get", _no_network)
    return TestClient(main.app, raise_server_exceptions=False)


def test_feed_and_advisory_write_routes_need_sign_in(client):
    routes = _write_routes()
    assert ("POST", "/api/vuln/ingest") in routes and ("POST", "/api/vuln/relink") in routes
    answers = {r: client.request(*r).status_code for r in routes}
    assert {r: code for r, code in answers.items() if code != 401} == {}


def test_there_is_no_second_ghsa_import_route(client):
    assert client.post("/api/feed/ghsa").status_code in (404, 405)


def test_ghsa_records_are_covered_by_the_osv_importer():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    with sessionmaker(bind=engine)() as s:
        ingest(s, lambda: [{"id": "GHSA-aaaa-bbbb-cccc", "summary": "x",
                            "database_specific": {"severity": "HIGH"},
                            "affected": [{"package": {"ecosystem": "npm", "name": "p"}}]}])
        row = s.get(VulnAdvisory, "GHSA-aaaa-bbbb-cccc")
        assert row is not None and row.feed == "ghsa"
