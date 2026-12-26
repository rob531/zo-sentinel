"""logic.py -- the service's data/computation layer (one concern, one file).

Reads authoritative application data through the real SQLAlchemy session and
buckets MCP LLM axis scores by the age of their scored_at timestamp.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, List

from sqlalchemy import Float, case, cast, func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpLlmAxisScore


AGE_BANDS = ("0-1d", "1-7d", "7-30d", "30-90d", ">90d")


def _band_expression(dialect_name: str):
    if dialect_name == "sqlite":
        age_days = func.julianday(func.current_timestamp()) - func.julianday(
            McpLlmAxisScore.scored_at
        )
    else:
        age_seconds = func.extract(
            "epoch", func.now() - McpLlmAxisScore.scored_at
        )
        age_days = cast(age_seconds, Float) / 86400.0

    return case(
        (age_days < 1.0, "0-1d"),
        (age_days < 7.0, "1-7d"),
        (age_days < 30.0, "7-30d"),
        (age_days < 90.0, "30-90d"),
        else_=">90d",
    ).label("band")


def scored_at_age_band_counts(db: Session) -> List[Dict[str, Any]]:
    """Return the score counts for each age band in stable display order."""
    bind = db.get_bind()
    dialect_name = bind.dialect.name if bind is not None else "postgresql"
    band = _band_expression(dialect_name)

    rows = db.execute(
        select(band, func.count())
        .where(McpLlmAxisScore.scored_at.is_not(None))
        .group_by(band)
    ).all()

    counts = {name: 0 for name in AGE_BANDS}
    for name, count in rows:
        if name in counts:
            counts[name] = int(count)

    return [{"band": name, "count": counts[name]} for name in AGE_BANDS]


def axis_scored_at_age_profile(db: Session) -> List[Dict[str, Any]]:
    """Return the age-banded axis score profile."""
    return scored_at_age_band_counts(db)


def axis_scored_at_age_response(db: Session) -> Dict[str, Any]:
    """Return the complete response payload for the profile endpoint."""
    bands = scored_at_age_band_counts(db)
    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "total": sum(int(item["count"]) for item in bands),
        "bands": bands,
    }


if __name__ == "__main__":
    from datetime import timedelta

    from fastapi import Depends, FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    test_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpLlmAxisScore.__table__.create(test_engine)
    TestSession = sessionmaker(bind=test_engine, expire_on_commit=False)

    seed_time = datetime.now(timezone.utc)
    with TestSession() as session:
        session.add_all(
            [
                McpLlmAxisScore(
                    id=1,
                    axis_name="security",
                    model_version="test-1",
                    server_id=101,
                    scored_at=seed_time - timedelta(hours=12),
                ),
                McpLlmAxisScore(
                    id=2,
                    axis_name="security",
                    model_version="test-1",
                    server_id=102,
                    scored_at=seed_time - timedelta(days=3),
                ),
                McpLlmAxisScore(
                    id=3,
                    axis_name="security",
                    model_version="test-1",
                    server_id=103,
                    scored_at=seed_time - timedelta(days=45),
                ),
            ]
        )
        session.commit()

    test_app = FastAPI()

    @test_app.get("/api/profile/axis/scored-at-age")
    def test_profile(db: Session = Depends(get_session)):
        return axis_scored_at_age_response(db)

    def override_get_session():
        with TestSession() as session:
            yield session

    test_app.dependency_overrides[get_session] = override_get_session

    with TestClient(test_app) as client:
        response = client.get("/api/profile/axis/scored-at-age")
        assert response.status_code == 200
        payload = response.json()
        assert payload["total"] == 3
        assert payload["bands"][3]["count"] == 1

    print("PASS")