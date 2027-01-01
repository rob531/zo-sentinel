"""Data/computation layer for listing changed-fields churn."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Dict

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpListingHistory


def listing_changed_fields_churn(db: Session, days: int) -> Dict[str, Any]:
    """Return changed-field churn for listing-history rows in the time window."""
    cutoff = datetime.now(timezone.utc) - timedelta(days=days)
    rows = db.execute(
        select(McpListingHistory).where(McpListingHistory.observed_at >= cutoff)
    ).scalars().all()

    field_rows: Dict[str, int] = {}
    field_servers: Dict[str, set[str]] = {}

    for row in rows:
        if not row.changed_fields:
            continue

        fields = {
            token.strip()
            for token in row.changed_fields.split(",")
            if token.strip()
        }
        for field in fields:
            field_rows[field] = field_rows.get(field, 0) + 1
            field_servers.setdefault(field, set()).add(str(row.server_id))

    fields = [
        {
            "field": field,
            "rows": field_rows[field],
            "servers": len(field_servers[field]),
        }
        for field in sorted(field_rows)
    ]

    servers = {
        str(row.server_id)
        for row in rows
        if row.server_id is not None
    }
    sha256_values = {
        row.listing_sha256
        for row in rows
        if row.listing_sha256 is not None
    }

    return {
        "days": days,
        "fields": fields,
        "totals": {
            "rows": len(rows),
            "servers": len(servers),
            "sha256": len(sha256_values),
        },
    }


get_listing_changed_fields_churn = listing_changed_fields_churn
compute_listing_changed_fields_churn = listing_changed_fields_churn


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
    McpListingHistory.__table__.create(engine)
    session_factory = sessionmaker(bind=engine, expire_on_commit=False)

    now = datetime.now(timezone.utc)
    with session_factory() as session:
        session.add_all(
            [
                McpListingHistory(
                    id=1,
                    server_id="server-a",
                    listing_sha256="sha-a",
                    changed_fields="url,description",
                    observed_at=now,
                ),
                McpListingHistory(
                    id=2,
                    server_id="server-a",
                    listing_sha256="sha-b",
                    changed_fields="url",
                    observed_at=now,
                ),
                McpListingHistory(
                    id=3,
                    server_id="server-b",
                    listing_sha256="sha-c",
                    changed_fields="name",
                    observed_at=now,
                ),
                McpListingHistory(
                    id=4,
                    server_id="server-b",
                    listing_sha256="sha-d",
                    changed_fields=None,
                    observed_at=now,
                ),
            ]
        )
        session.commit()

    that_app = FastAPI()

    def override_get_session():
        with session_factory() as session:
            yield session

    that_app.dependency_overrides[get_session] = override_get_session

    @that_app.get("/api/listing-history/changed-fields-churn")
    def changed_fields_churn_endpoint(
        days: int = 30,
        db: Session = Depends(get_session),
    ):
        return listing_changed_fields_churn(db, days)

    response = TestClient(that_app).get(
        "/api/listing-history/changed-fields-churn",
        params={"days": 30},
    )
    assert response.status_code == 200
    payload = response.json()
    assert next(item for item in payload["fields"] if item["field"] == "url")[
        "rows"
    ] == 2
    assert payload["totals"]["sha256"] >= 1
    print("PASS")