from __future__ import annotations

from collections import Counter
from datetime import datetime, timedelta
from typing import Any, Dict

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpListingHistory


def listing_churn(db: Session, days: int) -> Dict[str, Any]:
    """Compute listing churn over the requested recent observation window."""
    cutoff = datetime.utcnow() - timedelta(days=days)
    rows = db.execute(
        select(McpListingHistory).where(McpListingHistory.observed_at >= cutoff)
    ).scalars().all()

    servers_observed: set[str] = set()
    listing_revisions: set[str] = set()
    registry_changes: Counter[str] = Counter()
    lane_changes: Counter[str] = Counter()
    server_changes: Counter[str] = Counter()
    change_events = 0

    for row in rows:
        if row.server_id is not None:
            servers_observed.add(str(row.server_id))
        if row.listing_sha256 is not None:
            listing_revisions.add(str(row.listing_sha256))

        changed_fields = row.changed_fields
        has_change = (
            changed_fields is not None
            and str(changed_fields).strip() != ""
        )
        if not has_change:
            continue

        change_events += 1
        registry_source = str(row.registry_source) if row.registry_source is not None else "unknown"
        lane = str(row.lane) if row.lane is not None else "unknown"
        server_id = str(row.server_id) if row.server_id is not None else "unknown"
        registry_changes[registry_source] += 1
        lane_changes[lane] += 1
        server_changes[server_id] += 1

    by_registry_source = [
        {"registry_source": registry_source, "change_events": count}
        for registry_source, count in sorted(
            registry_changes.items(), key=lambda item: (-item[1], item[0])
        )
    ]
    by_lane = [
        {"lane": lane, "change_events": count}
        for lane, count in sorted(
            lane_changes.items(), key=lambda item: (-item[1], item[0])
        )
    ]
    top_changed_servers = [
        {"server_id": server_id, "change_events": count}
        for server_id, count in sorted(
            server_changes.items(), key=lambda item: (-item[1], item[0])
        )[:10]
    ]

    return {
        "days": days,
        "servers_observed": len(servers_observed),
        "observations": len(rows),
        "change_events": change_events,
        "distinct_listing_revisions": len(listing_revisions),
        "by_registry_source": by_registry_source,
        "by_lane": by_lane,
        "top_changed_servers": top_changed_servers,
    }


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
    TestingSession = sessionmaker(bind=engine)

    db = TestingSession()
    now = datetime.utcnow()
    db.add_all(
        [
            McpListingHistory(
                id=1,
                server_id="server-a",
                listing_sha256="sha-a",
                name="A",
                registry_source="npm",
                url="https://example.test/a",
                description="A",
                changed_fields="name,description",
                lane="primary",
                observed_at=now - timedelta(hours=1),
            ),
            McpListingHistory(
                id=2,
                server_id="server-a",
                listing_sha256="sha-b",
                name="A",
                registry_source="npm",
                url="https://example.test/a",
                description=None,
                changed_fields=None,
                lane="primary",
                observed_at=now - timedelta(hours=2),
            ),
            McpListingHistory(
                id=3,
                server_id="server-b",
                listing_sha256="sha-c",
                name="B",
                registry_source="registry",
                url="https://example.test/b",
                description="B",
                changed_fields="",
                lane="secondary",
                observed_at=now - timedelta(hours=3),
            ),
            McpListingHistory(
                id=4,
                server_id="server-b",
                listing_sha256="sha-d",
                name="B",
                registry_source="registry",
                url="https://example.test/b",
                description=None,
                changed_fields=None,
                lane="secondary",
                observed_at=now - timedelta(hours=4),
            ),
        ]
    )
    db.commit()

    local_app = FastAPI()

    def override_get_session():
        yield db

    local_app.dependency_overrides[get_session] = override_get_session

    @local_app.get("/api/listing/churn")
    def churn(days: int = 30, session: Session = Depends(get_session)):
        return listing_churn(session, days)

    with TestClient(local_app) as client:
        response = client.get("/api/listing/churn", params={"days": 30})
        assert response.status_code == 200
        payload = response.json()
        assert payload["observations"] == 4
        assert payload["servers_observed"] == 2
        assert payload["change_events"] == 1
        assert any(
            item["registry_source"] == "npm" and item["change_events"] == 1
            for item in payload["by_registry_source"]
        )
        assert payload["top_changed_servers"][0]["server_id"] == "server-a"

    db.close()
    engine.dispose()
    print("PASS")