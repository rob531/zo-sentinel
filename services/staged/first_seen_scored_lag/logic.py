"""Logic for the first-seen-to-scored-lag scoring metric."""
from __future__ import annotations

from datetime import datetime, timezone
from statistics import median
from typing import Any, Dict, List, Optional

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpLlmAxisScore, McpServerRegistry


_BUCKETS = ("0-6h", "6-24h", "1-3d", "3-7d", "7d+")


def _bucket_for_lag(lag_hours: float) -> str:
    if lag_hours < 6:
        return "0-6h"
    if lag_hours < 24:
        return "6-24h"
    if lag_hours < 72:
        return "1-3d"
    if lag_hours < 168:
        return "3-7d"
    return "7d+"


def get_first_seen_scored_lag(db: Session) -> Dict[str, Any]:
    """Return the first-seen-to-scored-lag distribution for registered servers."""
    latest_scores = (
        select(
            McpLlmAxisScore.server_id.label("server_id"),
            func.max(McpLlmAxisScore.scored_at).label("scored_at"),
        )
        .where(McpLlmAxisScore.axis_name == "overall_risk")
        .group_by(McpLlmAxisScore.server_id)
        .subquery()
    )

    rows = db.execute(
        select(
            McpServerRegistry.server_id.label("server_id"),
            McpServerRegistry.first_seen.label("first_seen"),
            latest_scores.c.scored_at.label("scored_at"),
        )
        .select_from(McpServerRegistry)
        .outerjoin(
            latest_scores,
            McpServerRegistry.server_id == latest_scores.c.server_id,
        )
    ).all()

    counts: Dict[str, int] = {bucket: 0 for bucket in _BUCKETS}
    lags: List[float] = []
    never_scored = 0

    for row in rows:
        if row.scored_at is None:
            never_scored += 1
            continue
        if row.first_seen is None:
            continue

        lag_hours = (row.scored_at - row.first_seen).total_seconds() / 3600.0
        if lag_hours < 0:
            lag_hours = 0.0
        lags.append(float(lag_hours))
        counts[_bucket_for_lag(lag_hours)] += 1

    median_lag_hours: Optional[float] = (
        float(median(lags)) if lags else None
    )

    return {
        "buckets": [
            {"bucket": bucket, "count": counts[bucket]} for bucket in _BUCKETS
        ],
        "never_scored": never_scored,
        "median_lag_hours": median_lag_hours,
        "generated_at": datetime.now(timezone.utc).isoformat(),
    }


def first_seen_scored_lag(db: Session) -> Dict[str, Any]:
    """Compatibility alias for the service logic."""
    return get_first_seen_scored_lag(db)


def _self_test() -> None:
    from fastapi import Depends, FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpServerRegistry.__table__.create(engine)
    McpLlmAxisScore.__table__.create(engine)
    SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)

    base = datetime(2024, 1, 1, 0, 0, 0)
    with SessionLocal() as session:
        session.add_all(
            [
                McpServerRegistry(
                    server_id="never-1",
                    first_seen=base,
                    risk_tier="unknown",
                ),
                McpServerRegistry(
                    server_id="never-2",
                    first_seen=base,
                    risk_tier="unknown",
                ),
                McpServerRegistry(
                    server_id="within-6h",
                    first_seen=base,
                    risk_tier="unknown",
                ),
                McpServerRegistry(
                    server_id="after-3d",
                    first_seen=base,
                    risk_tier="unknown",
                ),
            ]
        )
        session.add_all(
            [
                McpLlmAxisScore(
                    id=1,
                    server_id="within-6h",
                    axis_name="overall_risk",
                    model_version="self-test",
                    scored_at=base.replace(hour=2),
                ),
                McpLlmAxisScore(
                    id=2,
                    server_id="after-3d",
                    axis_name="overall_risk",
                    model_version="self-test",
                    scored_at=base.replace(day=4),
                ),
            ]
        )
        session.commit()

    local_app = FastAPI()

    def override_get_session():
        with SessionLocal() as session:
            yield session

    local_app.dependency_overrides[get_session] = override_get_session

    @local_app.get("/api/scoring/first-seen-scored-lag")
    def endpoint(session: Session = Depends(get_session)):
        return get_first_seen_scored_lag(session)

    response = TestClient(local_app).get(
        "/api/scoring/first-seen-scored-lag"
    )
    payload = response.json()
    assert response.status_code == 200
    assert payload["never_scored"] == 2
    assert payload["buckets"][0] == {"bucket": "0-6h", "count": 1}
    assert payload["buckets"][3] == {"bucket": "3-7d", "count": 1}
    assert isinstance(payload["median_lag_hours"], float)
    print("PASS")


if __name__ == "__main__":
    _self_test()