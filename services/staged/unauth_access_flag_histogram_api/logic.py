"""logic.py -- the service's data/computation layer (one concern, one file).

Reads the real unauth-access records through the application SQLAlchemy session
and computes the flag histogram for the API router.
"""
from __future__ import annotations

from typing import Any, Dict

from sqlalchemy import distinct, func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpUnauthAccess


def unauth_access_flag_histogram(db: Session) -> Dict[str, Any]:
    """Return row and distinct-server counts grouped by access flag.

    The NULL flag is retained as its own bucket.  The global distinct-server
    count is computed independently because a server may have records with
    different flag values.
    """
    grouped_rows = db.execute(
        select(
            McpUnauthAccess.unauth_access,
            func.count().label("rows"),
            func.count(distinct(McpUnauthAccess.server_id)).label("servers"),
        )
        .group_by(McpUnauthAccess.unauth_access)
    ).all()

    buckets = []
    for flag, row_count, server_count in grouped_rows:
        buckets.append(
            {
                "flag": None if flag is None else str(flag),
                "rows": int(row_count),
                "servers": int(server_count),
            }
        )

    total_rows, distinct_servers = db.execute(
        select(
            func.count(),
            func.count(distinct(McpUnauthAccess.server_id)),
        )
    ).one()

    return {
        "buckets": buckets,
        "total_rows": int(total_rows),
        "distinct_servers": int(distinct_servers),
    }


def build_unauth_access_flag_histogram(db: Session) -> Dict[str, Any]:
    """Compatibility name for callers using the build_* convention."""
    return unauth_access_flag_histogram(db)


def get_unauth_access_flag_histogram(db: Session) -> Dict[str, Any]:
    """Compatibility name for callers using the get_* convention."""
    return unauth_access_flag_histogram(db)


if __name__ == "__main__":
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
    McpUnauthAccess.__table__.create(bind=engine)
    SessionLocal = sessionmaker(bind=engine)

    with SessionLocal() as session:
        session.add_all(
            [
                McpUnauthAccess(
                    server_id="server-a",
                    source="contract",
                    unauth_access="yes",
                    url="https://a.example",
                ),
                McpUnauthAccess(
                    server_id="server-b",
                    source="contract",
                    unauth_access="yes",
                    url="https://b.example",
                ),
                McpUnauthAccess(
                    server_id="server-c",
                    source="contract",
                    unauth_access=None,
                    url="https://c.example",
                ),
                McpUnauthAccess(
                    server_id="server-d",
                    source="contract",
                    unauth_access="no",
                    url="https://d.example",
                ),
            ]
        )
        session.commit()

    def override_get_session():
        with SessionLocal() as session:
            yield session

    test_app = FastAPI()
    test_app.dependency_overrides[get_session] = override_get_session

    @test_app.get("/histogram")
    def histogram(db: Session = Depends(get_session)):
        return unauth_access_flag_histogram(db)

    response = TestClient(test_app).get("/histogram")
    payload = response.json()
    assert response.status_code == 200
    assert payload["total_rows"] == 4
    assert sum(1 for bucket in payload["buckets"] if bucket["rows"] == 2) == 1
    assert any(
        bucket["flag"] is None and bucket["rows"] == 1
        for bucket in payload["buckets"]
    )
    print("PASS")