"""/servers/{id}/verdict and /servers/verdicts answer 200 when a row's verdict fields are cleared.

Context (2026-12-30): 629 live rows carry a trust_synthesiser artefact (INSUFFICIENT ~27.75, written
on missing inputs on the build container and copied in by the registry sync). The proposed fix
clears verdict / verdict_reasoning / confidence / trust_score on those rows and leaves risk_tier
alone. This pins that both signed-in routes still serve such a row, with the cleared fields null
(or the table's 'unknown' convention) and the tier intact, for a listing that is not held back.
"""
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import get_session
from app.models import Base, McpServerRegistry
from app.security import get_principal

import server_verdict_router

PLAIN = "Pay per tool call, non-custodial settlement."
ARTEFACT, CLEARED, UNKNOWN = "a_artefact", "b_cleared", "c_unknown"


@pytest.fixture
def client(monkeypatch):
    monkeypatch.delenv("SERVING_FULL_MODEL_ALLOWLIST", raising=False)
    monkeypatch.delenv("IDENTITY_RESOLVE", raising=False)
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    db = sessionmaker(bind=engine)()
    rows = (
        (ARTEFACT, "MEDIUM", "INSUFFICIENT", "Insufficient signal data for reliable assessment", 0.37, 27.75),
        (CLEARED, "MEDIUM", None, None, None, None),
        (UNKNOWN, "unassessed", "unknown", None, None, None),
    )
    for sid, tier, verdict, reasoning, conf, score in rows:
        db.add(McpServerRegistry(server_id=sid, name=sid, description=PLAIN, registry_source="x",
                                 url="https://example.com/" + sid, risk_tier=tier, verdict=verdict,
                                 verdict_reasoning=reasoning, confidence=conf, trust_score=score,
                                 scan_count=1))
    db.commit()
    app = FastAPI()
    app.include_router(server_verdict_router.router)
    app.dependency_overrides[get_session] = lambda: db
    app.dependency_overrides[get_principal] = lambda: None
    return TestClient(app)


def test_artefact_row_is_served_as_stored_today(client):
    """Why the rows matter: the stored artefact is what a signed-in caller sees."""
    r = client.get(f"/servers/{ARTEFACT}/verdict")
    assert r.status_code == 200
    j = r.json()
    assert j["verdict"] == "INSUFFICIENT" and j["trust_score"] == 27.75 and j["tier_withheld"] is False


def test_cleared_row_answers_200_with_nulls_and_keeps_tier(client):
    r = client.get(f"/servers/{CLEARED}/verdict")
    assert r.status_code == 200
    j = r.json()
    assert j["tier_withheld"] is False
    assert j["risk_tier"] == "MEDIUM"
    for field in ("verdict", "verdict_reasoning", "confidence", "trust_score"):
        assert j[field] is None, field


def test_unknown_convention_row_answers_200(client):
    r = client.get(f"/servers/{UNKNOWN}/verdict")
    assert r.status_code == 200
    j = r.json()
    assert j["verdict"] == "unknown" and j["trust_score"] is None


def test_list_route_answers_200_with_cleared_rows(client):
    r = client.get("/servers/verdicts")
    assert r.status_code == 200
    by_id = {row["server_id"]: row for row in r.json()}
    assert CLEARED in by_id and UNKNOWN in by_id
    assert by_id[CLEARED]["verdict"] is None and by_id[CLEARED]["trust_score"] is None
    assert by_id[CLEARED]["risk_tier"] == "MEDIUM"
