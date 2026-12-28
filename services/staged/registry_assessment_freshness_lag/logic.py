"""logic.py -- registry assessment freshness-lag computation."""

from __future__ import annotations

from datetime import datetime, timedelta
from inspect import isgenerator
from typing import Any, Dict, List, Optional

from fastapi import Depends
from sqlalchemy import case, func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpServerRegistry


_BUCKETS = (
    "never_assessed",
    "lt_1d",
    "1_7d",
    "7_30d",
    "gt_30d",
)


def _bucket_expression(now: datetime):
    """Return the SQL CASE expression used to classify registry rows."""
    return case(
        (McpServerRegistry.last_assessed.is_(None), "never_assessed"),
        (
            McpServerRegistry.last_assessed >= now - timedelta(days=1),
            "lt_1d",
        ),
        (
            McpServerRegistry.last_assessed >= now - timedelta(days=7),
            "1_7d",
        ),
        (
            McpServerRegistry.last_assessed >= now - timedelta(days=30),
            "7_30d",
        ),
        else_="gt_30d",
    )


def _ordinal_expression():
    return case(
        (McpServerRegistry.last_assessed.is_(None), 0),
        (
            McpServerRegistry.last_assessed >= datetime.utcnow() - timedelta(days=1),
            1,
        ),
        (
            McpServerRegistry.last_assessed >= datetime.utcnow() - timedelta(days=7),
            2,
        ),
        (
            McpServerRegistry.last_assessed >= datetime.utcnow() - timedelta(days=30),
            3,
        ),
        else_=4,
    )


def _resolve_session(db: Any) -> tuple[Session, bool]:
    if isinstance(db, Session):
        return db, False

    resource = get_session()
    if isgenerator(resource):
        session = next(resource)
        return session, True
    return resource, True


def compute_lag_buckets(
    days: int,
    db: Optional[Session] = Depends(get_session),
) -> Dict[str, Any]:
    """Compute the registry freshness-lag distribution.

    ``db`` may be supplied by the router's ``Depends(get_session)`` dependency.
    The positional ``(db, days)`` form is also accepted for compatibility
    with the other service logic modules.
    """
    if isinstance(days, Session):
        if isinstance(db, int):
            days, db = db, days
        else:
            raise TypeError("days must be an integer")

    session, owned = _resolve_session(db)
    now = datetime.utcnow()
    bucket_expression = _bucket_expression(now)
    ordinal_expression = _ordinal_expression()

    try:
        count_rows = session.execute(
            select(
                bucket_expression.label("bucket"),
                func.count(McpServerRegistry.server_id).label("count"),
            )
            .group_by(bucket_expression)
            .order_by(ordinal_expression)
        ).all()

        counts = {bucket: 0 for bucket in _BUCKETS}
        for bucket, count in count_rows:
            counts[bucket] = int(count)

        server_rows = session.execute(
            select(
                bucket_expression.label("bucket"),
                McpServerRegistry.server_id,
                McpServerRegistry.name,
                McpServerRegistry.risk_tier,
                McpServerRegistry.last_assessed,
                McpServerRegistry.last_seen,
                McpServerRegistry.first_seen,
            ).order_by(ordinal_expression, McpServerRegistry.server_id)
        ).all()

        servers_by_bucket: Dict[str, List[Dict[str, Any]]] = {
            bucket: [] for bucket in _BUCKETS
        }
        for row in server_rows:
            servers_by_bucket[row.bucket].append(
                {
                    "server_id": row.server_id,
                    "name": row.name,
                    "risk_tier": row.risk_tier,
                    "last_assessed": row.last_assessed,
                    "last_seen": row.last_seen,
                    "first_seen": row.first_seen,
                }
            )

        buckets = [
            {
                "bucket": bucket,
                "count": counts[bucket],
                "servers": servers_by_bucket[bucket],
            }
            for bucket in _BUCKETS
        ]
        return {"buckets": buckets, "total": sum(counts.values())}
    finally:
        if owned:
            session.close()


if __name__ == "__main__":
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    test_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpServerRegistry.__table__.create(test_engine)
    TestSession = sessionmaker(bind=test_engine, expire_on_commit=False)

    test_db = TestSession()
    today = datetime.utcnow()
    test_db.add_all(
        [
            McpServerRegistry(
                server_id="never",
                name="Never assessed",
                risk_tier="medium",
                last_assessed=None,
                last_seen=today,
                first_seen=today,
            ),
            McpServerRegistry(
                server_id="two-days",
                name="Two days",
                risk_tier="low",
                last_assessed=today - timedelta(days=2),
                last_seen=today,
                first_seen=today - timedelta(days=10),
            ),
            McpServerRegistry(
                server_id="forty-days",
                name="Forty days",
                risk_tier="high",
                last_assessed=today - timedelta(days=40),
                last_seen=today,
                first_seen=today - timedelta(days=100),
            ),
            McpServerRegistry(
                server_id="today",
                name="Today",
                risk_tier="low",
                last_assessed=today,
                last_seen=today,
                first_seen=today,
            ),
        ]
    )
    test_db.commit()

    test_app = FastAPI()

    def override_session():
        with TestSession() as session:
            yield session

    test_app.dependency_overrides[get_session] = override_session

    @test_app.get("/api/registry/assessment-freshness-lag")
    def freshness_lag(days: int = 30, session: Session = Depends(get_session)):
        result = compute_lag_buckets(days, session)
        return {"days": days, **result}

    response = TestClient(test_app).get(
        "/api/registry/assessment-freshness-lag?days=30"
    )
    assert response.status_code == 200
    payload = response.json()
    assert payload["total"] == 4
    buckets = {item["bucket"]: item for item in payload["buckets"]}
    assert set(_BUCKETS).issubset(buckets)
    assert buckets["never_assessed"]["count"] == 1
    print("PASS")
    test_db.close()
    test_engine.dispose()