"""r11-168: /api/registry-source-health must not read 'no ingest scan stamp' as 'never scanned'.

Prod 2026-12-25: glama, pulsemcp, mcp_registry, curated_hosted and candidate_promoter served
max_last_scanned=null / avg_scan_count=0.0 while 67,879 of their servers were scored, because
last_scanned/scan_count are written only by ingest, never by scoring. The row now carries
scanned_servers (ingest stamp present) and scored_servers (>=1 axis-score row); an unreadable
scored count is null (UNKNOWN), never 0.
"""
import pathlib
import sys
from datetime import datetime, timezone

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

from app.db import get_session  # noqa: E402
from app.models import Base, McpLlmAxisScore, McpServerRegistry  # noqa: E402
import registry_source_health_report as R  # noqa: E402


@pytest.fixture()
def client(monkeypatch):
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(eng)
    S = sessionmaker(bind=eng, autoflush=False, autocommit=False)
    now = datetime.now(timezone.utc)
    with S() as db:
        # github: ingest-stamped, one of two scored
        db.add(McpServerRegistry(server_id="g1", name="g1", registry_source="github", url="u/g1",
                                 scan_count=1, last_scanned=now))
        db.add(McpServerRegistry(server_id="g2", name="g2", registry_source="github", url="u/g2",
                                 scan_count=1, last_scanned=now))
        # glama: never ingest-stamped, both scored (the prod shape)
        db.add(McpServerRegistry(server_id="m1", name="m1", registry_source="glama", url="u/m1"))
        db.add(McpServerRegistry(server_id="m2", name="m2", registry_source="glama", url="u/m2"))
        # gate_canary: neither stamped nor scored
        db.add(McpServerRegistry(server_id="c1", name="c1", registry_source="gate_canary", url="u/c1"))
        n = 0
        for sid in ("g1", "m1", "m2"):
            for ax in ("a", "b"):   # two history rows per server must still count ONE server
                n += 1          # BigInteger PK does not autoincrement on SQLite
                db.add(McpLlmAxisScore(id=n, server_id=sid, axis_name=ax, model_version="v1", label="LOW"))
        db.commit()
    monkeypatch.setattr("app.db.SessionLocal", S)
    _reset()

    def _sess():
        d = S()
        try:
            yield d
        finally:
            d.close()
    app = FastAPI()
    app.include_router(R.router)
    app.dependency_overrides[get_session] = _sess
    yield TestClient(app)
    _reset()


def _reset():
    bv = getattr(R, "_SCORED_BY_SOURCE", None)   # absent before r11-168 (Pole B)
    if bv is not None:
        bv.reset()


def _by(client):
    r = client.get("/api/registry-source-health")
    assert r.status_code == 200, r.text
    return {i["registry_source"]: i for i in r.json()}


def test_unstamped_source_reports_its_scored_servers(client):
    glama = _by(client)["glama"]
    assert glama["max_last_scanned"] is None          # ingest stamp truly absent
    assert glama["scanned_servers"] == 0
    assert glama["scored_servers"] == 2               # ...but both servers are scored


def test_scored_counts_servers_not_history_rows(client):
    by = _by(client)
    assert by["github"]["scored_servers"] == 1
    assert by["github"]["scanned_servers"] == 2
    assert by["gate_canary"]["scored_servers"] == 0
    assert by["gate_canary"]["scanned_servers"] == 0


def test_unreadable_scored_count_is_unknown_not_zero(client, monkeypatch):
    def boom():
        raise RuntimeError("db down")
    from app.bg_value import BackgroundValue
    monkeypatch.setattr(R, "_SCORED_BY_SOURCE", BackgroundValue(boom, ttl=600, first_wait=1.0),
                        raising=False)
    by = _by(client)
    assert by["glama"]["scored_servers"] is None
    assert by["github"]["scored_servers"] is None
    assert by["github"]["scanned_servers"] == 2       # the per-request part still serves


def test_existing_fields_unchanged(client):
    gh = _by(client)["github"]
    assert gh["server_count"] == 2 and gh["avg_scan_count"] == 1.0
    assert gh["max_last_scanned"] is not None and gh["oldest_scan_hours_ago"] >= 0


def test_folded_unknown_sources_sum_not_overwrite(client):
    from app.db import SessionLocal
    with SessionLocal() as db:
        for i, src in enumerate((None, "", "unknown")):
            sid = f"u{i}"
            db.add(McpServerRegistry(server_id=sid, name=sid, registry_source=src, url=f"u/{sid}"))
            db.add(McpLlmAxisScore(id=100 + i, server_id=sid, axis_name="a", model_version="v1"))
        db.commit()
    assert R._compute_scored_by_source()["unknown"] == 3
