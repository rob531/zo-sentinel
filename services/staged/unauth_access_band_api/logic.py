"""Logic for unauthenticated access-band aggregation over the app database."""
from __future__ import annotations

from typing import Any, Dict, List, Optional

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpUnauthAccess


def get_unauth_access_bands(
    db: Session, source: Optional[str] = None
) -> Dict[str, Any]:
    """Aggregate unauthenticated-access rows by band for the selected source."""
    filters = []
    if source is not None:
        filters.append(McpUnauthAccess.source == source)

    statement = select(
        McpUnauthAccess.unauth_access.label("band"),
        func.count(func.distinct(McpUnauthAccess.server_id)).label("server_count"),
        func.count(McpUnauthAccess.server_id).label("row_count"),
        func.max(McpUnauthAccess.updated_at).label("last_seen"),
    )
    if filters:
        statement = statement.where(*filters)

    statement = statement.group_by(McpUnauthAccess.unauth_access)
    rows = db.execute(statement).all()

    bands: List[Dict[str, Any]] = []
    for row in rows:
        bands.append(
            {
                "band": row.band or "unknown",
                "server_count": int(row.server_count or 0),
                "row_count": int(row.row_count or 0),
                "last_seen": row.last_seen,
            }
        )

    bands.sort(key=lambda item: (-item["server_count"], item["band"]))

    total_statement = select(
        func.count(func.distinct(McpUnauthAccess.server_id))
    )
    if filters:
        total_statement = total_statement.where(*filters)
    total_servers = int(db.execute(total_statement).scalar() or 0)

    return {
        "bands": bands,
        "total_bands": len(bands),
        "total_servers": total_servers,
    }


def access_band_summary(
    db: Session, source: Optional[str] = None
) -> Dict[str, Any]:
    """Return the complete access-band summary."""
    return get_unauth_access_bands(db, source)


def get_access_bands(
    db: Session, source: Optional[str] = None
) -> Dict[str, Any]:
    """Return the complete access-band summary."""
    return get_unauth_access_bands(db, source)


def access_band_histogram(
    db: Session, source: Optional[str] = None
) -> Dict[str, Any]:
    """Return the complete access-band summary."""
    return get_unauth_access_bands(db, source)


if __name__ == "__main__":
    from datetime import datetime, timezone

    from fastapi import Depends, FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    test_engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpUnauthAccess.__table__.create(test_engine)
    TestSession = sessionmaker(bind=test_engine, expire_on_commit=False)

    now = datetime.now(timezone.utc)
    with TestSession() as db:
        db.add_all(
            [
                McpUnauthAccess(
                    server_id="server-a",
                    url="https://a.example/health",
                    unauth_access="public",
                    source="alpha",
                    updated_at=now,
                ),
                McpUnauthAccess(
                    server_id="server-b",
                    url="https://b.example/health",
                    unauth_access="public",
                    source="beta",
                    updated_at=now,
                ),
                McpUnauthAccess(
                    server_id="server-c",
                    url="https://c.example/health",
                    unauth_access="partial",
                    source="alpha",
                    updated_at=now,
                ),
                McpUnauthAccess(
                    server_id="server-d",
                    url="https://d.example/health",
                    unauth_access="private",
                    source="beta",
                    updated_at=now,
                ),
            ]
        )
        db.commit()

    test_app = FastAPI()

    def override_session():
        with TestSession() as db:
            yield db

    test_app.dependency_overrides[get_session] = override_session

    @test_app.get("/api/unauth/access-bands")
    def access_bands(
        source: Optional[str] = None, db: Session = Depends(get_session)
    ):
        return get_unauth_access_bands(db, source)

    client = TestClient(test_app)
    response = client.get("/api/unauth/access-bands")
    assert response.status_code == 200
    payload = response.json()
    assert len(payload["bands"]) == 3
    assert sum(item["row_count"] for item in payload["bands"]) == 4
    assert payload["total_bands"] == 3
    assert payload["total_servers"] == 4

    filtered = client.get("/api/unauth/access-bands", params={"source": "alpha"})
    assert filtered.status_code == 200
    filtered_payload = filtered.json()
    assert filtered_payload["bands"]
    assert all(
        item["row_count"] > 0 for item in filtered_payload["bands"]
    )
    assert filtered_payload["total_servers"] == 2
    assert sum(item["row_count"] for item in filtered_payload["bands"]) == 2

    print("PASS")