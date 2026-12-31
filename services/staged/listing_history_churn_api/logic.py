"""logic.py -- listing history churn computation over the real application data layer."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpListingHistory


def _iso_timestamp(value: Any) -> str:
    """Return a database timestamp as an ISO 8601 string."""
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    if isinstance(value, datetime):
        if value.tzinfo is None:
            value = value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc).isoformat()
    return str(value)


def _changed_field_values(value: Any) -> List[str]:
    """Split the plain-text changed_fields column into individual values."""
    if value is None:
        return []
    text = str(value).strip()
    if not text:
        return []
    return [part.strip() for part in text.split(",") if part.strip()]


def compute_listing_churn(db: Session, days: int = 90) -> Dict[str, Any]:
    """Compute listing churn for servers observed during the requested period."""
    cutoff = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(days=days)
    rows = db.execute(
        select(McpListingHistory).where(McpListingHistory.observed_at >= cutoff)
    ).scalars().all()

    servers: Dict[str, Dict[str, Any]] = {}

    for row in rows:
        server_id = str(row.server_id)
        if server_id not in servers:
            servers[server_id] = {
                "server_id": server_id,
                "listing_sha256": set(),
                "change_events": 0,
                "changed_fields": set(),
                "first_observed_at": None,
                "last_observed_at": None,
                "lane": "",
            }

        item = servers[server_id]
        if row.listing_sha256:
            item["listing_sha256"].add(str(row.listing_sha256))

        fields = _changed_field_values(row.changed_fields)
        if fields:
            item["change_events"] += 1
            item["changed_fields"].update(fields)

        observed = row.observed_at
        if item["first_observed_at"] is None or (
            observed is not None and observed < item["first_observed_at"]
        ):
            item["first_observed_at"] = observed
        if item["last_observed_at"] is None or (
            observed is not None and observed >= item["last_observed_at"]
        ):
            item["last_observed_at"] = observed
            item["lane"] = str(row.lane) if row.lane is not None else ""

    churn: List[Dict[str, Any]] = []
    for item in servers.values():
        churn.append(
            {
                "server_id": item["server_id"],
                "distinct_listings": len(item["listing_sha256"]),
                "change_events": int(item["change_events"]),
                "changed_fields": sorted(item["changed_fields"]),
                "first_observed_at": _iso_timestamp(item["first_observed_at"]),
                "last_observed_at": _iso_timestamp(item["last_observed_at"]),
                "lane": item["lane"],
            }
        )

    churn.sort(key=lambda item: (-item["change_events"], item["server_id"]))
    top_churn_servers = [
        item["server_id"] for item in churn[:20]
    ]

    return {
        "days": int(days),
        "server_count": len(churn),
        "churn": churn[:200],
        "top_churn_servers": top_churn_servers,
    }


def get_listing_churn(db: Session, days: int = 90) -> Dict[str, Any]:
    """Compatibility entry point for the listing churn route."""
    return compute_listing_churn(db, days)


def listing_churn(db: Session, days: int = 90) -> Dict[str, Any]:
    """Compatibility entry point for the listing churn route."""
    return compute_listing_churn(db, days)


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
    SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)

    now = datetime.now(timezone.utc).replace(tzinfo=None)
    with SessionLocal() as session:
        session.add_all(
            [
                McpListingHistory(
                    id=1,
                    server_id="server-a",
                    listing_sha256="sha-a-1",
                    name="A",
                    registry_source="test",
                    url="https://a.example/1",
                    description=None,
                    changed_fields=None,
                    lane="primary",
                    observed_at=now - timedelta(days=3),
                ),
                McpListingHistory(
                    id=2,
                    server_id="server-a",
                    listing_sha256="sha-a-2",
                    name="A",
                    registry_source="test",
                    url="https://a.example/2",
                    description=None,
                    changed_fields="url",
                    lane="primary",
                    observed_at=now - timedelta(days=2),
                ),
                McpListingHistory(
                    id=3,
                    server_id="server-b",
                    listing_sha256="sha-b-1",
                    name="B",
                    registry_source="test",
                    url="https://b.example/1",
                    description=None,
                    changed_fields="name",
                    lane="secondary",
                    observed_at=now - timedelta(days=2),
                ),
                McpListingHistory(
                    id=4,
                    server_id="server-b",
                    listing_sha256="sha-b-2",
                    name="B",
                    registry_source="test",
                    url="https://b.example/2",
                    description=None,
                    changed_fields=None,
                    lane="secondary",
                    observed_at=now - timedelta(days=1),
                ),
                McpListingHistory(
                    id=5,
                    server_id="server-c",
                    listing_sha256="sha-c-1",
                    name="C",
                    registry_source="test",
                    url="https://c.example/1",
                    description=None,
                    changed_fields=None,
                    lane="primary",
                    observed_at=now - timedelta(days=1),
                ),
            ]
        )
        session.commit()

    def override_get_session():
        with SessionLocal() as session:
            yield session

    local_app = FastAPI()
    local_app.dependency_overrides[get_session] = override_get_session

    @local_app.get("/api/listing/churn")
    def local_listing_churn(days: int = 90, db: Session = Depends(get_session)):
        return compute_listing_churn(db, days)

    client = TestClient(local_app)
    response = client.get("/api/listing/churn", params={"days": 90})
    assert response.status_code == 200
    payload = response.json()
    assert payload["server_count"] == 3
    assert len(payload["churn"]) == 3
    churned = next(item for item in payload["churn"] if item["server_id"] == "server-a")
    assert churned["distinct_listings"] == 2
    assert "url" in churned["changed_fields"]
    print("PASS")