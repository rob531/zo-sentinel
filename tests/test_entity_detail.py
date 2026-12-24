"""/entity/{server_id} answers for sparse registry rows and shows only what the page shows."""
from __future__ import annotations

import os
import pathlib
import sys
from datetime import datetime, timedelta

import pytest

os.environ.setdefault("DATABASE_URL", "sqlite://")
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))


@pytest.fixture()
def client():
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.db import Base, get_session
    from app.main import app
    from app.models import McpLlmAxisScore, McpServerRegistry

    eng = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(eng)
    make = sessionmaker(bind=eng, autoflush=False, autocommit=False)
    now = datetime(2026, 12, 1)

    def score(i, sid, label, version, when):
        return McpLlmAxisScore(id=i, server_id=sid, axis_name="overall_risk", label=label,
                               model_version=version, scored_at=when)

    with make() as s:
        s.add_all([
            McpServerRegistry(server_id="bare", scan_count=None),
            McpServerRegistry(server_id="scored", name="Files", risk_tier="MEDIUM"),
            McpServerRegistry(server_id="held", name="x402 gateway", risk_tier="HIGH",
                              verdict="v", trust_score=0.2),
            score(1, "scored", "HIGH", "old", now - timedelta(days=30)),
            score(2, "scored", "MEDIUM", "new", now),
            score(3, "held", "HIGH", "new", now),
        ])
        s.commit()

    def _session():
        with make() as s:
            yield s

    previous = dict(app.dependency_overrides)
    app.dependency_overrides[get_session] = _session
    try:
        yield TestClient(app, raise_server_exceptions=False)
    finally:
        app.dependency_overrides.clear()
        app.dependency_overrides.update(previous)


def test_row_without_optional_values_answers(client):
    r = client.get("/entity/bare")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["status"] == "unassessed" and body["axes"] == [] and body["trust_score"] is None


def test_only_the_newest_model_version_is_shown(client):
    body = client.get("/entity/scored").json()
    assert body["status"] == "assessed" and body["risk_tier"] == "MEDIUM"
    assert [(a["label"], a["p_top"]) for a in body["axes"]] == [("MEDIUM", None)]
    assert body["meta"]["model_version"] == "new"


def test_labels_hidden_on_the_page_are_hidden_here(client):
    r = client.get("/entity/held")
    body = r.json()
    assert body["status"] == "under_recalibration" and body["axes"] == []
    assert body["risk_tier"] is None and body["verdict"] is None and body["trust_score"] is None
    assert "HIGH" not in r.text


def test_unknown_server_is_404(client):
    assert client.get("/entity/nope").status_code == 404
