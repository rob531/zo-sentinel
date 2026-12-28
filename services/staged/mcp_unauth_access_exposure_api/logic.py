from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Any, Dict, List

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpUnauthAccess


def _normalise_updated_at(value: Any) -> datetime | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        if value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc)
    if isinstance(value, date):
        return datetime(value.year, value.month, value.day, tzinfo=timezone.utc)
    if isinstance(value, str):
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            return parsed.replace(tzinfo=timezone.utc)
        return parsed.astimezone(timezone.utc)
    return None


def get_unauth_access_exposure(db: Session) -> Dict[str, Any]:
    """Return access, source, and update-age statistics for unauthenticated MCP access."""
    access_rows = db.execute(
        select(McpUnauthAccess.unauth_access, func.count())
        .group_by(McpUnauthAccess.unauth_access)
        .order_by(McpUnauthAccess.unauth_access)
    ).all()

    source_rows = db.execute(
        select(McpUnauthAccess.source, func.count())
        .group_by(McpUnauthAccess.source)
        .order_by(McpUnauthAccess.source)
    ).all()

    total = int(
        db.execute(select(func.count()).select_from(McpUnauthAccess)).scalar() or 0
    )
    oldest = db.execute(select(func.min(McpUnauthAccess.updated_at))).scalar()

    by_access: List[Dict[str, Any]] = [
        {"unauth_access": value or "unknown", "count": int(count)}
        for value, count in access_rows
    ]
    by_source: List[Dict[str, Any]] = [
        {"source": value or "unknown", "count": int(count)}
        for value, count in source_rows
    ]

    oldest_datetime = _normalise_updated_at(oldest)
    if oldest_datetime is None:
        stale_days = 0
    else:
        stale_days = max(
            0, (datetime.now(timezone.utc) - oldest_datetime).days
        )

    return {
        "by_access": by_access,
        "by_source": by_source,
        "total": total,
        "stale_days": stale_days,
    }


def unauth_access_exposure(db: Session) -> Dict[str, Any]:
    return get_unauth_access_exposure(db)


def build_unauth_access_exposure(db: Session) -> Dict[str, Any]:
    return get_unauth_access_exposure(db)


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

    seed_session = TestSession()
    seed_session.add_all(
        [
            McpUnauthAccess(
                server_id="test-1",
                url="https://example.test/1",
                unauth_access="yes",
                source="scanner-a",
                updated_at=datetime.now(timezone.utc),
            ),
            McpUnauthAccess(
                server_id="test-2",
                url="https://example.test/2",
                unauth_access="yes",
                source="scanner-a",
                updated_at=datetime.now(timezone.utc),
            ),
            McpUnauthAccess(
                server_id="test-3",
                url="https://example.test/3",
                unauth_access="yes",
                source="scanner-b",
                updated_at=datetime.now(timezone.utc),
            ),
            McpUnauthAccess(
                server_id="test-4",
                url="https://example.test/4",
                unauth_access="no",
                source="scanner-b",
                updated_at=datetime.now(timezone.utc),
            ),
            McpUnauthAccess(
                server_id="test-5",
                url="https://example.test/5",
                unauth_access="no",
                source="scanner-a",
                updated_at=datetime.now(timezone.utc),
            ),
        ]
    )
    seed_session.commit()
    seed_session.close()

    def override_get_session():
        db = TestSession()
        try:
            yield db
        finally:
            db.close()

    test_app = FastAPI()
    test_app.dependency_overrides[get_session] = override_get_session

    @test_app.get("/api/unauth/exposure")
    def exposure(db: Session = Depends(get_session)):
        return get_unauth_access_exposure(db)

    response = TestClient(test_app).get("/api/unauth/exposure")
    payload = response.json()
    assert response.status_code == 200
    assert payload["total"] == 5
    assert next(
        item["count"] for item in payload["by_access"]
        if item["unauth_access"] == "yes"
    ) == 3
    print("PASS")