"""logic.py -- the service's data/computation layer (one concern, one file)."""
from __future__ import annotations

from datetime import datetime, timedelta
from typing import Dict

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpServerRegistry


BANDS = (
    "under_1h",
    "1h_to_1d",
    "1d_to_7d",
    "7d_to_30d",
    "over_30d",
)


def first_seen_last_seen_lag(db: Session) -> Dict[str, object]:
    """Return first-seen/last-seen age-gap bands and the stale-server count."""
    rows = db.execute(
        select(McpServerRegistry.first_seen, McpServerRegistry.last_seen)
    ).all()

    counts = {band: 0 for band in BANDS}
    timestamped_rows = []
    for first_seen, last_seen in rows:
        if first_seen is None or last_seen is None:
            continue
        timestamped_rows.append((first_seen, last_seen))
        gap = last_seen - first_seen

        if gap < timedelta(hours=1):
            band = "under_1h"
        elif gap < timedelta(days=1):
            band = "1h_to_1d"
        elif gap < timedelta(days=7):
            band = "1d_to_7d"
        elif gap <= timedelta(days=30):
            band = "7d_to_30d"
        else:
            band = "over_30d"
        counts[band] += 1

    last_seen_values = [last_seen for _, last_seen in timestamped_rows]
    stale_servers = 0
    if last_seen_values:
        threshold = max(last_seen_values) - timedelta(days=7)
        stale_servers = sum(1 for last_seen in last_seen_values if last_seen < threshold)

    return {
        "total": len(timestamped_rows),
        "bands": [{"band": band, "count": counts[band]} for band in BANDS],
        "stale_servers": stale_servers,
    }


def get_first_seen_last_seen_lag(db: Session) -> Dict[str, object]:
    """Compatibility wrapper for route handlers."""
    return first_seen_last_seen_lag(db)


def compute_first_seen_last_seen_lag(db: Session) -> Dict[str, object]:
    """Compatibility wrapper for service callers."""
    return first_seen_last_seen_lag(db)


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
    McpServerRegistry.__table__.create(engine)
    SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    anchor = datetime(2025, 2, 1, 12, 0, 0)
    seeded = [
        ("s1", anchor - timedelta(hours=23, minutes=30), anchor - timedelta(minutes=30)),
        ("s2", anchor - timedelta(days=1, minutes=30), anchor - timedelta(hours=1)),
        ("s3", anchor - timedelta(days=2, minutes=30), anchor - timedelta(days=2)),
        ("s4", anchor - timedelta(days=5), anchor - timedelta(days=3)),
        ("s5", anchor - timedelta(days=18), anchor - timedelta(days=8)),
        ("s6", anchor - timedelta(days=51), anchor - timedelta(days=20)),
    ]

    with SessionLocal() as session:
        for server_id, first_seen, last_seen in seeded:
            session.add(
                McpServerRegistry(
                    server_id=server_id,
                    name=server_id,
                    url=f"https://{server_id}.example",
                    first_seen=first_seen,
                    last_seen=last_seen,
                )
            )
        session.commit()

    local_app = FastAPI()

    @local_app.get("/api/registry/first-seen-last-seen-lag")
    def local_route(db: Session = Depends(get_session)):
        return first_seen_last_seen_lag(db)

    def override_get_session():
        with SessionLocal() as session:
            yield session

    local_app.dependency_overrides[get_session] = override_get_session

    with TestClient(local_app) as client:
        response = client.get("/api/registry/first-seen-last-seen-lag")
        assert response.status_code == 200
        payload = response.json()
        assert sum(item["count"] for item in payload["bands"]) == payload["total"]
        over_30d = next(item["count"] for item in payload["bands"] if item["band"] == "over_30d")
        assert over_30d == 1

    print("PASS")