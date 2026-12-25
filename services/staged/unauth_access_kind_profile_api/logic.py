"""Data and computation layer for unauthenticated-access kind profiling."""
from __future__ import annotations

from datetime import date, datetime
from typing import Any, Dict, List, Optional

from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import get_session
from app.models import McpUnauthAccess


def unauth_access_kind_profile(db: Session, limit: int = 50) -> Dict[str, Any]:
    """Profile unauthenticated-access findings using the real app model."""
    rows = db.execute(
        select(
            McpUnauthAccess.server_id,
            McpUnauthAccess.unauth_access,
            McpUnauthAccess.source,
            McpUnauthAccess.updated_at,
        )
    ).all()

    total_servers = len({row.server_id for row in rows if row.server_id is not None})
    grouped: Dict[str, Dict[str, Any]] = {}

    for row in rows:
        kind = row.unauth_access if row.unauth_access is not None else "unknown"
        entry = grouped.setdefault(
            kind,
            {"servers": set(), "sources": set(), "latest_updated_at": None},
        )
        if row.server_id is not None:
            entry["servers"].add(row.server_id)
        if row.source is not None:
            entry["sources"].add(row.source)

        updated_at = row.updated_at
        if updated_at is not None:
            if entry["latest_updated_at"] is None or updated_at > entry["latest_updated_at"]:
                entry["latest_updated_at"] = updated_at

    ordered = sorted(
        grouped.items(),
        key=lambda item: (-len(item[1]["servers"]), item[0]),
    )

    effective_limit = 50 if limit is None else max(0, limit)
    kinds: List[Dict[str, Any]] = []
    for kind, entry in ordered[:effective_limit]:
        latest = entry["latest_updated_at"]
        if isinstance(latest, (datetime, date)):
            latest_value: Optional[str] = latest.isoformat()
        elif latest is None:
            latest_value = None
        else:
            latest_value = str(latest)

        kinds.append(
            {
                "kind": kind,
                "servers": len(entry["servers"]),
                "sources": sorted(entry["sources"]),
                "latest_updated_at": latest_value,
            }
        )

    return {"total_servers": total_servers, "kinds": kinds}


def get_unauth_access_kind_profile(
    db: Session, limit: int = 50
) -> Dict[str, Any]:
    return unauth_access_kind_profile(db, limit)


def profile_unauth_access_kinds(
    db: Session, limit: int = 50
) -> Dict[str, Any]:
    return unauth_access_kind_profile(db, limit)


def _self_test() -> None:
    from fastapi import FastAPI
    from sqlalchemy import create_engine

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpUnauthAccess.__table__.create(engine)
    TestSession = sessionmaker(bind=engine, expire_on_commit=False)

    def override_get_session():
        with TestSession() as session:
            yield session

    test_app = FastAPI()
    test_app.dependency_overrides[get_session] = override_get_session

    @test_app.get("/api/unauth-access/kinds")
    def unauth_access_kinds(
        limit: int = 50,
        db: Session = Depends(get_session),
    ):
        return unauth_access_kind_profile(db, limit)

    with TestSession() as session:
        session.add_all(
            [
                McpUnauthAccess(
                    server_id="server-1",
                    url="https://example.test/1",
                    unauth_access="kind-a",
                    source="scanner-a",
                    updated_at=datetime(2025, 1, 1),
                ),
                McpUnauthAccess(
                    server_id="server-2",
                    url="https://example.test/2",
                    unauth_access="kind-a",
                    source="scanner-b",
                    updated_at=datetime(2025, 1, 2),
                ),
                McpUnauthAccess(
                    server_id="server-3",
                    url="https://example.test/3",
                    unauth_access="kind-b",
                    source="scanner-a",
                    updated_at=datetime(2025, 1, 3),
                ),
                McpUnauthAccess(
                    server_id="server-4",
                    url="https://example.test/4",
                    unauth_access="kind-c",
                    source="scanner-c",
                    updated_at=datetime(2025, 1, 4),
                ),
            ]
        )
        session.commit()

    response = TestClient(test_app).get("/api/unauth-access/kinds")
    assert response.status_code == 200
    payload = response.json()
    assert payload["total_servers"] == 4
    assert len(payload["kinds"]) == 3
    kind_a = next(item for item in payload["kinds"] if item["kind"] == "kind-a")
    assert kind_a["servers"] == 2
    print("PASS")


if __name__ == "__main__":
    _self_test()