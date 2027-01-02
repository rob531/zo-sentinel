"""logic.py -- the service's data/computation layer.

Computes the unauthenticated-access reason rollup from the real application
session and application models.
"""
from __future__ import annotations

from typing import Any, Dict, List

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpUnauthAccess


def reason_rollup(db: Session) -> Dict[str, Any]:
    """Return row and distinct-server counts grouped by unauth_access value."""
    value_expression = func.coalesce(McpUnauthAccess.unauth_access, "unknown")
    source_expression = func.coalesce(McpUnauthAccess.source, "unknown")

    value_rows = db.execute(
        select(
            value_expression.label("value"),
            func.count().label("row_count"),
            func.count(func.distinct(McpUnauthAccess.server_id)).label(
                "server_count"
            ),
        )
        .group_by(value_expression)
    ).all()

    source_rows = db.execute(
        select(
            value_expression.label("value"),
            source_expression.label("source"),
            func.count().label("count"),
        )
        .group_by(value_expression, source_expression)
    ).all()

    grouped: Dict[str, Dict[str, Any]] = {}
    total_rows = 0

    for value, row_count, server_count in value_rows:
        value = str(value)
        row_count = int(row_count)
        total_rows += row_count
        grouped[value] = {
            "value": value,
            "row_count": row_count,
            "server_count": int(server_count),
            "top_sources": [],
        }

    sources_by_value: Dict[str, List[Dict[str, Any]]] = {}
    for value, source, count in source_rows:
        value = str(value)
        sources_by_value.setdefault(value, []).append(
            {"source": str(source), "count": int(count)}
        )

    for value, item in grouped.items():
        item["top_sources"] = sorted(
            sources_by_value.get(value, []),
            key=lambda source_item: (-source_item["count"], source_item["source"]),
        )[:5]

    values = [grouped[value] for value in sorted(grouped)]
    return {"total_rows": total_rows, "values": values}


def get_reason_rollup(db: Session) -> Dict[str, Any]:
    """Compatibility wrapper for callers using the service-style name."""
    return reason_rollup(db)


def build_reason_rollup(db: Session) -> Dict[str, Any]:
    """Compatibility wrapper for callers using a builder-style name."""
    return reason_rollup(db)


if __name__ == "__main__":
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
    McpUnauthAccess.__table__.create(test_engine)
    TestSession = sessionmaker(bind=test_engine, autoflush=False, autocommit=False)

    with TestSession() as db:
        db.add_all(
            [
                McpUnauthAccess(
                    server_id="server-1",
                    unauth_access="missing-token",
                    source="scanner",
                    url="https://example.test/one",
                ),
                McpUnauthAccess(
                    server_id="server-2",
                    unauth_access="expired-token",
                    source="scanner",
                    url="https://example.test/two",
                ),
                McpUnauthAccess(
                    server_id="server-3",
                    unauth_access="missing-token",
                    source="registry",
                    url="https://example.test/three",
                ),
            ]
        )
        db.commit()

    test_app = FastAPI()

    def override_get_session():
        with TestSession() as db:
            yield db

    test_app.dependency_overrides[get_session] = override_get_session

    @test_app.get("/api/unauth-access/reason-rollup")
    def reason_rollup_endpoint(db: Session = Depends(get_session)):
        return reason_rollup(db)

    response = TestClient(test_app).get("/api/unauth-access/reason-rollup")
    assert response.status_code == 200
    payload = response.json()
    assert len(payload["values"]) == len({"missing-token", "expired-token"})
    assert payload["total_rows"] == 3
    print("PASS")