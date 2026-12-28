"""logic.py -- the service's data/computation layer (one concern, one file).

Reads the real listing-history table through the application's SQLAlchemy
session and computes a changed-field frequency mix.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, Iterable

from fastapi import APIRouter, Depends
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import get_session
from app.models import McpListingHistory


router = APIRouter(prefix="/api")


def _field_names(value: str | None) -> Iterable[str]:
    """Yield non-empty field names from a defensively parsed text column."""
    if not value:
        return
    for part in value.split(","):
        name = part.strip()
        if name:
            yield name


def changed_fields_mix(db: Session) -> Dict[str, Any]:
    """Return changed-field counts and distinct servers carrying each field."""
    rows = db.execute(
        select(
            McpListingHistory.server_id,
            McpListingHistory.changed_fields,
        )
    ).all()

    counts: Dict[str, int] = {}
    servers: Dict[str, set[str]] = {}

    for server_id, changed_fields in rows:
        server_key = str(server_id) if server_id is not None else ""
        for field in _field_names(changed_fields):
            counts[field] = counts.get(field, 0) + 1
            servers.setdefault(field, set()).add(server_key)

    fields = [
        {
            "field": field,
            "count": count,
            "servers": len(servers.get(field, set())),
        }
        for field, count in sorted(counts.items(), key=lambda item: (-item[1], item[0]))
    ]

    return {
        "total_rows": len(rows),
        "fields": fields,
        "top_field": fields[0]["field"] if fields else None,
    }


@router.get("/listing-history/changed-fields-mix")
def listing_history_changed_fields_mix(
    db: Session = Depends(get_session),
) -> Dict[str, Any]:
    return changed_fields_mix(db)


if __name__ == "__main__":
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpListingHistory.__table__.create(engine)
    SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    with SessionLocal() as session:
        session.add_all(
            [
                McpListingHistory(
                    server_id="server-a",
                    listing_sha256="listing-a",
                    changed_fields="name",
                    name="first",
                    observed_at=datetime.now(timezone.utc),
                ),
                McpListingHistory(
                    server_id="server-b",
                    listing_sha256="listing-b",
                    changed_fields="name",
                    name="second",
                    observed_at=datetime.now(timezone.utc),
                ),
                McpListingHistory(
                    server_id="server-c",
                    listing_sha256="listing-c",
                    changed_fields="url",
                    name="third",
                    url="https://example.test/three",
                    observed_at=datetime.now(timezone.utc),
                ),
            ]
        )
        session.commit()

    def override_get_session():
        with SessionLocal() as session:
            yield session

    test_app = FastAPI()
    test_app.include_router(router)
    test_app.dependency_overrides[get_session] = override_get_session

    with TestClient(test_app) as client:
        response = client.get("/api/listing-history/changed-fields-mix")
        assert response.status_code == 200
        payload = response.json()
        name_field = next(field for field in payload["fields"] if field["field"] == "name")
        assert name_field["count"] == 2
        assert payload["total_rows"] == 3

    print("PASS")