"""Logic for listing changed-field churn over the real application database."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Dict, List

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpListingHistory, McpServerRegistry


def changed_field_churn(db: Session, days: int) -> List[Dict[str, int | str]]:
    """Return changed fields ranked by change count for the last ``days`` days."""
    cutoff = datetime.utcnow() - timedelta(days=days)

    rows = db.execute(
        select(
            McpListingHistory.changed_fields,
            McpListingHistory.server_id,
            McpServerRegistry.name,
        )
        .join(
            McpServerRegistry,
            McpServerRegistry.server_id == McpListingHistory.server_id,
        )
        .where(McpListingHistory.observed_at >= cutoff)
    ).all()

    changes: Dict[str, int] = {}
    servers: Dict[str, set[str]] = {}

    for changed_fields, server_id, _server_name in rows:
        server_key = str(server_id)
        for raw_field in (changed_fields or "").split(","):
            field = raw_field.strip()
            if not field:
                continue
            changes[field] = changes.get(field, 0) + 1
            servers.setdefault(field, set()).add(server_key)

    return [
        {
            "field": field,
            "changes": changes[field],
            "servers": len(servers[field]),
        }
        for field in sorted(changes, key=lambda name: (-changes[name], name))
    ]


def _self_test() -> None:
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
    McpListingHistory.metadata.create_all(engine)
    SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    db = SessionLocal()
    now = datetime.utcnow()

    db.add_all(
        [
            McpServerRegistry(server_id="server-1", name="alpha"),
            McpServerRegistry(server_id="server-2", name="beta"),
            McpServerRegistry(server_id="server-3", name="gamma"),
            McpListingHistory(
                id=1,
                server_id="server-1",
                listing_sha256="sha-1",
                name="alpha",
                changed_fields="url,description",
                observed_at=now,
            ),
            McpListingHistory(
                id=2,
                server_id="server-2",
                listing_sha256="sha-2",
                name="beta",
                changed_fields="url",
                observed_at=now - timedelta(days=1),
            ),
            McpListingHistory(
                id=3,
                server_id="server-1",
                listing_sha256="sha-3",
                name="alpha",
                changed_fields="name,url",
                observed_at=now,
            ),
            McpListingHistory(
                id=4,
                server_id="server-2",
                listing_sha256="sha-4",
                name="beta",
                changed_fields="description",
                observed_at=now - timedelta(days=1),
            ),
        ]
    )
    db.commit()

    that_app = FastAPI()

    @that_app.get("/api/listing/changed-field-churn")
    def route(days: int = 7, session: Session = Depends(get_session)):
        return {"days": days, "fields": changed_field_churn(session, days)}

    def override_get_session():
        yield db

    that_app.dependency_overrides[get_session] = override_get_session

    with TestClient(that_app) as client:
        response = client.get("/api/listing/changed-field-churn?days=7")
        assert response.status_code == 200
        payload = response.json()
        assert payload["days"] == 7
        fields = {item["field"]: item for item in payload["fields"]}
        assert fields["url"]["changes"] == 3
        assert fields["url"]["servers"] == 2

    db.close()
    engine.dispose()
    print("PASS")


if __name__ == "__main__":
    _self_test()