"""logic.py -- data/computation for the registry_event_ecosystem_distribution_api service.

Provides a single pure function that aggregates McpRegistryEvent rows over a trailing
window of days, grouping by ecosystem and registry_type.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any, Dict, List

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import McpRegistryEvent


def ecosystem_distribution(
    db: Session, *, window_days: int = 30
) -> Dict[str, Any]:
    """Return ecosystem/registry_type distribution of registry events.

    The result shape is:
    {
        "window_days": <int>,
        "total_events": <int>,
        "buckets": [
            {
                "ecosystem": <str>,
                "registry_type": <str | None>,
                "event_count": <int>,
                "distinct_servers": <int>,
                "latest_published_at": <ISO‑8601 str | None>,
            },
            ...
        ],
    }

    * ``window_days`` – trailing number of days to consider (inclusive of now).
    * Rows with a NULL or empty ``ecosystem`` are bucketed under ``"unknown"``.
    * Buckets are sorted by ``event_count`` descending then ``ecosystem`` ascending.
    """
    if not (1 <= window_days <= 365):
        raise ValueError("window_days must be between 1 and 365")

    cutoff: datetime = datetime.utcnow() - timedelta(days=window_days)

    stmt = (
        select(
            McpRegistryEvent.ecosystem,
            McpRegistryEvent.registry_type,
            func.count().label("event_count"),
            func.count(func.distinct(McpRegistryEvent.server_id)).label(
                "distinct_servers"
            ),
            func.max(McpRegistryEvent.published_at).label("latest_published_at"),
        )
        .where(McpRegistryEvent.observed_at >= cutoff)
        .group_by(McpRegistryEvent.ecosystem, McpRegistryEvent.registry_type)
    )

    rows = db.execute(stmt).all()

    buckets: List[Dict[str, Any]] = []
    total_events = 0

    for (
        ecosystem,
        registry_type,
        event_count,
        distinct_servers,
        latest_published_at,
    ) in rows:
        eco_key = ecosystem if ecosystem and ecosystem.strip() else "unknown"
        bucket = {
            "ecosystem": eco_key,
            "registry_type": registry_type,
            "event_count": int(event_count),
            "distinct_servers": int(distinct_servers),
            "latest_published_at": (
                latest_published_at.isoformat() if latest_published_at else None
            ),
        }
        buckets.append(bucket)
        total_events += int(event_count)

    # sort as required
    buckets.sort(
        key=lambda b: (-b["event_count"], b["ecosystem"] or "")
    )

    return {
        "window_days": window_days,
        "total_events": total_events,
        "buckets": buckets,
    }


# --------------------------------------------------------------------------- #
# Self‑test --------------------------------------------------------------- #
# --------------------------------------------------------------------------- #
if __name__ == "__main__":
    # FastAPI test harness --------------------------------------------------- #
    from fastapi import Depends, FastAPI, Query
    from fastapi.testclient import TestClient
    from pydantic import BaseModel, Field
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    # --------------------------------------------------------------------- #
    # Dependency override: in‑memory SQLite session bound to the real models #
    # --------------------------------------------------------------------- #
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=__import__("sqlalchemy.pool").pool.StaticPool,
    )
    SessionLocal = sessionmaker(bind=engine)

    # Import Base from the app's db module to create tables in SQLite.
    from app.db import Base  # type: ignore

    Base.metadata.create_all(engine)

    def get_test_session() -> Session:
        db = SessionLocal()
        try:
            yield db
        finally:
            db.close()

    # --------------------------------------------------------------------- #
    # Seed test data ------------------------------------------------------- #
    # --------------------------------------------------------------------- #
    now = datetime.utcnow()
    test_rows = [
        # Day 0
        McpRegistryEvent(
            id=1,
            registry_name="reg1",
            server_id=10,
            published_at=now - timedelta(hours=1),
            ecosystem="ecoA",
            registry_type="typeX",
            observed_at=now,
        ),
        McpRegistryEvent(
            id=2,
            registry_name="reg2",
            server_id=11,
            published_at=now - timedelta(hours=2),
            ecosystem="ecoA",
            registry_type="typeX",
            observed_at=now,
        ),
        McpRegistryEvent(
            id=3,
            registry_name="reg3",
            server_id=12,
            published_at=now - timedelta(hours=3),
            ecosystem="ecoB",
            registry_type="typeY",
            observed_at=now,
        ),
        # Day -1
        McpRegistryEvent(
            id=4,
            registry_name="reg4",
            server_id=13,
            published_at=now - timedelta(days=1, hours=1),
            ecosystem="ecoC",
            registry_type="typeX",
            observed_at=now - timedelta(days=1),
        ),
        McpRegistryEvent(
            id=5,
            registry_name="reg5",
            server_id=14,
            published_at=now - timedelta(days=1, hours=2),
            ecosystem=None,  # unknown bucket
            registry_type="typeY",
            observed_at=now - timedelta(days=1),
        ),
        McpRegistryEvent(
            id=6,
            registry_name="reg6",
            server_id=15,
            published_at=now - timedelta(days=1, hours=3),
            ecosystem="",
            registry_type="typeY",
            observed_at=now - timedelta(days=1),
        ),
    ]

    with SessionLocal() as sess:
        sess.add_all(test_rows)
        sess.commit()

    # --------------------------------------------------------------------- #
    # FastAPI app ---------------------------------------------------------- #
    # --------------------------------------------------------------------- #
    app = FastAPI()

    class BucketModel(BaseModel):
        ecosystem: str
        registry_type: str | None
        event_count: int
        distinct_servers: int
        latest_published_at: str | None

    class ResponseModel(BaseModel):
        window_days: int
        total_events: int
        buckets: List[BucketModel]

    @app.get(
        "/api/registry/events/ecosystem-distribution",
        response_model=ResponseModel,
    )
    def get_distribution(
        window_days: int = Query(30, ge=1, le=365),
        db: Session = Depends(get_test_session),
    ):
        return ecosystem_distribution(db, window_days=window_days)

    client = TestClient(app)

    # --------------------------------------------------------------------- #
    # Execute test ---------------------------------------------------------- #
    # --------------------------------------------------------------------- #
    resp = client.get(
        "/api/registry/events/ecosystem-distribution"
    )
    assert resp.status_code == 200, f"Unexpected status {resp.status_code}"
    data = resp.json()
    # total_events must equal sum of bucket counts
    summed = sum(b["event_count"] for b in data["buckets"])
    assert summed == data["total_events"], "Bucket sum mismatch"
    # unknown bucket must be present
    unknowns = [b for b in data["buckets"] if b["ecosystem"] == "unknown"]
    assert unknowns, "Missing unknown ecosystem bucket"
    print("PASS")