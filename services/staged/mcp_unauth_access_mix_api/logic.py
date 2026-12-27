"""Data and computation layer for unauthenticated-access mix reporting."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Dict

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpUnauthAccess


def unauth_access_mix(db: Session, days: int = 90) -> Dict[str, object]:
    """Return access and source breakdowns for recently updated records."""
    statement = select(
        McpUnauthAccess.unauth_access,
        func.count(func.distinct(McpUnauthAccess.server_id)),
        func.count(),
    )
    source_statement = select(
        McpUnauthAccess.source,
        func.count(func.distinct(McpUnauthAccess.server_id)),
        func.count(),
    )

    if days > 0:
        cutoff = datetime.now(timezone.utc) - timedelta(days=days)
        statement = statement.where(McpUnauthAccess.updated_at >= cutoff)
        source_statement = source_statement.where(
            McpUnauthAccess.updated_at >= cutoff
        )

    access_rows = db.execute(
        statement.group_by(McpUnauthAccess.unauth_access)
        .order_by(McpUnauthAccess.unauth_access)
    ).all()
    source_rows = db.execute(
        source_statement.group_by(McpUnauthAccess.source)
        .order_by(McpUnauthAccess.source)
    ).all()

    return {
        "days": days,
        "by_access": [
            {
                "unauth_access": value if value is not None else "unknown",
                "servers": int(servers),
                "rows": int(row_count),
            }
            for value, servers, row_count in access_rows
        ],
        "by_source": [
            {
                "source": value if value is not None else "unknown",
                "servers": int(servers),
                "rows": int(row_count),
            }
            for value, servers, row_count in source_rows
        ],
    }


def get_unauth_access_mix(db: Session, days: int = 90) -> Dict[str, object]:
    return unauth_access_mix(db, days)


def get_mix(db: Session, days: int = 90) -> Dict[str, object]:
    return unauth_access_mix(db, days)


def get_breakdown(db: Session, days: int = 90) -> Dict[str, object]:
    return unauth_access_mix(db, days)


def _self_test() -> None:
    from fastapi import Depends, FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpUnauthAccess.__table__.create(engine)
    session_factory = sessionmaker(bind=engine, expire_on_commit=False)

    now = datetime.now(timezone.utc)
    seeded = [
        McpUnauthAccess(
            server_id="server-1",
            url="https://example.test/one",
            unauth_access="none",
            source="registry",
            updated_at=now,
        ),
        McpUnauthAccess(
            server_id="server-2",
            url="https://example.test/two",
            unauth_access="oauth",
            source="manual",
            updated_at=now,
        ),
        McpUnauthAccess(
            server_id="server-3",
            url="https://example.test/three",
            unauth_access="none",
            source="registry",
            updated_at=now,
        ),
        McpUnauthAccess(
            server_id="server-4",
            url="https://example.test/four",
            unauth_access="token",
            source="manual",
            updated_at=now,
        ),
        McpUnauthAccess(
            server_id="server-5",
            url="https://example.test/five",
            unauth_access="oauth",
            source="registry",
            updated_at=now,
        ),
    ]
    with session_factory() as session:
        session.add_all(seeded)
        session.commit()

    test_app = FastAPI()

    def override_session():
        with session_factory() as session:
            yield session

    test_app.dependency_overrides[get_session] = override_session

    @test_app.get("/api/unauth/mix")
    def unauth_mix(days: int = 90, db: Session = Depends(get_session)):
        return unauth_access_mix(db, days)

    response = TestClient(test_app).get("/api/unauth/mix", params={"days": 90})
    assert response.status_code == 200
    payload = response.json()
    assert len(payload["by_access"]) == 3
    assert sum(item["rows"] for item in payload["by_access"]) == 5
    none_bucket = next(
        item for item in payload["by_access"] if item["unauth_access"] == "none"
    )
    assert none_bucket["servers"] == 2
    print("PASS")


if __name__ == "__main__":
    _self_test()