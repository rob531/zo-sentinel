"""A freshness snapshot whose first compute failed answers a fixed 503 message; the failure
detail goes to the server log."""
import logging
from datetime import datetime, timezone

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import registry_source_freshness_report_api as report
from app.db import get_session
from app.models import Base, McpServerRegistry
from app.read_surface_guard import SharedSnapshot


@pytest.fixture
def setup(monkeypatch):
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine)
    snap = SharedSnapshot("neutral_message_probe", report._snapshot._compute, factory, advisory_lock_key=667998)
    monkeypatch.setattr(snap, "start", lambda: None)
    monkeypatch.setattr(report, "_snapshot", snap)
    app = FastAPI()
    app.include_router(report.router)

    def _session():
        with factory() as s:
            yield s
    app.dependency_overrides[get_session] = _session
    return TestClient(app), factory, snap


def test_failed_first_compute_answers_a_fixed_message_and_logs_the_cause(setup, caplog):
    client, factory, snap = setup
    with factory() as s:
        s.execute(text("drop table mcp_server_registry"))
        s.commit()
    with caplog.at_level(logging.WARNING, logger="app.read_surface_guard"):
        assert snap.refresh_if_stale() is False
    r = client.get("/registry/freshness-report")
    assert r.status_code == 503
    assert r.json() == {"detail": "freshness snapshot unavailable; retry shortly"}
    assert "mcp_server_registry" in caplog.text and "neutral_message_probe" in caplog.text


def test_not_yet_computed_says_warming_up(setup):
    client, _factory, _snap = setup
    r = client.get("/registry/freshness-report")
    assert r.status_code == 503 and "warming up" in r.json()["detail"]


def test_computed_snapshot_is_served(setup):
    client, factory, snap = setup
    with factory() as s:
        s.add(McpServerRegistry(server_id="a", name="a", url="https://a.example.com", registry_source="npm",
                                last_scanned=datetime.now(timezone.utc)))
        s.commit()
    assert snap.refresh_if_stale() is True
    r = client.get("/registry/freshness-report")
    assert r.status_code == 200 and "npm" in r.text
