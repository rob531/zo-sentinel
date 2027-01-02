"""logic.py -- listing-history name-change computation over the real data layer."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Dict, Iterable, List, Set, Tuple

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpListingHistory


def _cutoff(days: int) -> datetime:
    return datetime.now(timezone.utc) - timedelta(days=max(0, int(days)))


def compute_name_change_rate(db: Session, days: int = 30) -> Dict[str, object]:
    """Return server and lane name-change rates for the requested window."""
    rows = db.execute(
        select(
            McpListingHistory.server_id,
            McpListingHistory.name,
            McpListingHistory.lane,
            McpListingHistory.observed_at,
        )
        .where(McpListingHistory.observed_at >= _cutoff(days))
        .order_by(McpListingHistory.server_id, McpListingHistory.observed_at)
    ).all()

    by_server: Dict[str, List[Tuple[object, object]]] = {}
    for server_id, name, lane, observed_at in rows:
        by_server.setdefault(str(server_id), []).append((name, lane))

    servers_observed = len(by_server)
    name_changed_servers = 0
    lane_servers: Dict[str, Set[str]] = {}
    lane_changed: Dict[str, Set[str]] = {}

    for server_id, versions in by_server.items():
        earliest_name = versions[0][0]
        changed = any(name != earliest_name for name, _lane in versions)
        if changed:
            name_changed_servers += 1

        for _name, lane in versions:
            lane_name = lane or "unknown"
            lane_servers.setdefault(lane_name, set()).add(server_id)
            if changed:
                lane_changed.setdefault(lane_name, set()).add(server_id)

    lanes: List[Dict[str, object]] = []
    for lane in sorted(lane_servers):
        servers = len(lane_servers[lane])
        changed = len(lane_changed.get(lane, set()))
        lanes.append(
            {
                "lane": lane,
                "servers": servers,
                "changed": changed,
                "rate": changed / servers if servers else 0.0,
            }
        )

    return {
        "servers_observed": servers_observed,
        "name_changed_servers": name_changed_servers,
        "name_change_rate": (
            name_changed_servers / servers_observed if servers_observed else 0.0
        ),
        "lanes": lanes,
    }


name_change_rate = compute_name_change_rate
get_name_change_rate = compute_name_change_rate
listing_history_name_change_rate = compute_name_change_rate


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
    McpListingHistory.__table__.create(bind=engine)
    SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    db = SessionLocal()
    now = datetime.now(timezone.utc)
    db.add_all(
        [
            McpListingHistory(
                server_id="server-a",
                listing_sha256="a-1",
                name="alpha",
                lane="npm",
                observed_at=now - timedelta(hours=3),
            ),
            McpListingHistory(
                server_id="server-a",
                listing_sha256="a-2",
                name="alpha",
                lane="npm",
                observed_at=now - timedelta(hours=2),
            ),
            McpListingHistory(
                server_id="server-a",
                listing_sha256="a-3",
                name="alpha-renamed",
                lane="npm",
                observed_at=now - timedelta(hours=1),
            ),
            McpListingHistory(
                server_id="server-b",
                listing_sha256="b-1",
                name="stable",
                lane="npm",
                observed_at=now - timedelta(hours=3),
            ),
            McpListingHistory(
                server_id="server-b",
                listing_sha256="b-2",
                name="stable",
                lane="npm",
                observed_at=now - timedelta(hours=2),
            ),
            McpListingHistory(
                server_id="server-b",
                listing_sha256="b-3",
                name="stable",
                lane="npm",
                observed_at=now - timedelta(hours=1),
            ),
        ]
    )
    db.commit()

    def override_get_session():
        yield db

    that_app = FastAPI()

    @that_app.get("/api/listing-history/name-change-rate")
    def read_name_change_rate(days: int = 30, session: Session = Depends(get_session)):
        return compute_name_change_rate(session, days)

    that_app.dependency_overrides[get_session] = override_get_session
    with TestClient(that_app) as client:
        response = client.get("/api/listing-history/name-change-rate?days=30")
        assert response.status_code == 200
        payload = response.json()
        assert payload["name_changed_servers"] == 1
        assert abs(payload["name_change_rate"] - 0.5) <= 1e-6
        assert payload["lanes"]

    db.close()
    print("PASS")