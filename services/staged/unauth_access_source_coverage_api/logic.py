"""logic.py -- the service's data/computation layer (one concern, one file).

Mirrors the exemplar doctrine: import the REAL data layer (app.db/app.models),
never an inline/stub/SQLite-dict model. Pure functions over a Session so the
router stays thin and the contract can exercise this directly.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Dict

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpUnauthAccess


def _label(value: object) -> str:
    """Return a stable, non-null label for a nullable grouping value."""
    if value is None:
        return "unknown"
    return str(value)


def source_coverage(db: Session) -> Dict[str, object]:
    """Return source coverage and aggregate access statistics."""
    source_rows = db.execute(
        select(
            McpUnauthAccess.source,
            func.count(func.distinct(McpUnauthAccess.server_id)),
            func.count(func.distinct(McpUnauthAccess.url)),
        )
        .group_by(McpUnauthAccess.source)
        .order_by(McpUnauthAccess.source)
    ).all()

    sources = [
        {
            "source": _label(source),
            "servers": int(server_count),
            "distinct_urls": int(url_count),
        }
        for source, server_count, url_count in source_rows
    ]

    unauth_rows = db.execute(
        select(McpUnauthAccess.unauth_access, func.count())
        .group_by(McpUnauthAccess.unauth_access)
        .order_by(McpUnauthAccess.unauth_access)
    ).all()
    unauth_values: Dict[str, int] = {
        _label(unauth_access): int(count)
        for unauth_access, count in unauth_rows
    }

    distinct_servers = int(
        db.execute(
            select(func.count(func.distinct(McpUnauthAccess.server_id)))
        ).scalar_one()
    )
    distinct_urls = int(
        db.execute(
            select(func.count(func.distinct(McpUnauthAccess.url)))
        ).scalar_one()
    )

    newest = db.execute(
        select(func.max(McpUnauthAccess.updated_at))
    ).scalar_one()
    newest_age_days = 0.0
    if newest is not None:
        if newest.tzinfo is None:
            newest = newest.replace(tzinfo=timezone.utc)
        else:
            newest = newest.astimezone(timezone.utc)
        age = (datetime.now(timezone.utc) - newest).total_seconds() / 86400.0
        newest_age_days = max(0.0, float(age))

    return {
        "sources": sources,
        "unauth_values": unauth_values,
        "distinct_servers": distinct_servers,
        "distinct_urls": distinct_urls,
        "newest_age_days": newest_age_days,
    }


def build_source_coverage(db: Session) -> Dict[str, object]:
    """Compatibility name for callers that use the build-style convention."""
    return source_coverage(db)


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
    McpUnauthAccess.__table__.create(engine)
    SessionLocal = sessionmaker(bind=engine)

    with SessionLocal() as session:
        now = datetime.now(timezone.utc)
        session.add_all(
            [
                McpUnauthAccess(
                    server_id="server-1",
                    url="https://one.example",
                    unauth_access="yes",
                    source="alpha",
                    updated_at=now,
                ),
                McpUnauthAccess(
                    server_id="server-2",
                    url="https://two.example",
                    unauth_access="no",
                    source="alpha",
                    updated_at=now,
                ),
                McpUnauthAccess(
                    server_id="server-3",
                    url="https://three.example",
                    unauth_access="yes",
                    source="beta",
                    updated_at=now,
                ),
            ]
        )
        session.commit()

    test_app = FastAPI()

    def override_get_session():
        with SessionLocal() as session:
            yield session

    test_app.dependency_overrides[get_session] = override_get_session

    @test_app.get("/api/unauth-access/source-coverage")
    def endpoint(db: Session = Depends(get_session)):
        return source_coverage(db)

    response = TestClient(test_app).get("/api/unauth-access/source-coverage")
    assert response.status_code == 200
    payload = response.json()
    assert payload["distinct_servers"] == 3
    assert len(payload["sources"]) == 2
    assert len(payload["unauth_values"]) == 2
    assert isinstance(payload["newest_age_days"], (int, float))
    assert payload["newest_age_days"] >= 0
    print("PASS")