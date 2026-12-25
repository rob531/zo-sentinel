"""Two-pole: GET /api/scoring/delta must not report a model swap as a score move.

uq_axis_scores_natural is UNIQUE (server_id, axis_name, model_version), so the newest two
rows of an axis always come from different models. Prod 2026-12-25: 2,930,522 of 2,930,522
newest pairs were cross-model and 711,803 showed |delta| >= 0.2 reported as up/down.
"""
from datetime import datetime, timedelta

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import get_session
from app.models import Base, McpLlmAxisScore
from services.active.axis_score_delta_consumer.router import router


def _client(rows):
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(bind=engine)
    S = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    with S() as db:
        for i, (sid, axis, mv, at, p) in enumerate(rows, 1):
            db.add(McpLlmAxisScore(id=i, server_id=sid, axis_name=axis, model_version=mv, scored_at=at, p_top=p))
        db.commit()

    def sess():
        db = S()
        try:
            yield db
        finally:
            db.close()

    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_session] = sess
    return TestClient(app)


T0 = datetime(2026, 10, 15, 12, 0, 0)
T1 = T0 + timedelta(days=10)


def test_cross_model_pair_is_not_a_move():
    c = _client([("abc", "integrity", "v3.4", T0, 0.9), ("abc", "integrity", "v5", T1, 0.1)])
    ax = c.get("/api/scoring/delta", params={"server_id": "abc"}).json()["axes"][0]
    assert ax["delta"] is None
    assert ax["direction"] == "model_changed"


def test_cross_model_pair_names_both_models():
    c = _client([("abc", "integrity", "v3.4", T0, 0.9), ("abc", "integrity", "v5", T1, 0.1)])
    ax = c.get("/api/scoring/delta", params={"server_id": "abc"}).json()["axes"][0]
    assert ax["model_version_current"] == "v5"
    assert ax["model_version_previous"] == "v3.4"


def test_values_still_served_unchanged():
    # invariance: both p_top values are still shown as stored
    c = _client([("abc", "integrity", "v3.4", T0, 0.9), ("abc", "integrity", "v5", T1, 0.1)])
    ax = c.get("/api/scoring/delta", params={"server_id": "abc"}).json()["axes"][0]
    assert ax["p_top_current"] == 0.1 and ax["p_top_previous"] == 0.9


def test_single_row_axis_still_omitted():
    # invariance: an axis with one row has no pair and is not listed
    c = _client([("abc", "integrity", "v5", T1, 0.1)])
    assert c.get("/api/scoring/delta", params={"server_id": "abc"}).json()["axes"] == []
