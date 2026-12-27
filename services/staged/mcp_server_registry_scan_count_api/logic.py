from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpServerRegistry


BANDS = ("0", "1", "2-3", "4-9", "10+")


def _as_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _band_for_scan_count(scan_count: Optional[int]) -> str:
    count = max(scan_count or 0, 0)
    if count == 0:
        return "0"
    if count == 1:
        return "1"
    if count <= 3:
        return "2-3"
    if count <= 9:
        return "4-9"
    return "10+"


def get_scan_count_distribution(session: Session) -> Dict[str, Any]:
    rows = session.execute(
        select(
            McpServerRegistry.scan_count,
            McpServerRegistry.last_scanned,
            McpServerRegistry.last_seen,
        )
    ).all()

    counts = {band: 0 for band in BANDS}
    never_scanned = 0
    stale_scanned = 0

    for scan_count, last_scanned, last_seen in rows:
        counts[_band_for_scan_count(scan_count)] += 1

        if last_scanned is None:
            never_scanned += 1
        elif last_seen is not None and _as_utc(last_scanned) < _as_utc(last_seen):
            stale_scanned += 1

    bands: List[Dict[str, Any]] = [
        {"band": band, "servers": counts[band]}
        for band in BANDS
    ]

    return {
        "total_servers": len(rows),
        "bands": bands,
        "never_scanned": never_scanned,
        "stale_scanned": stale_scanned,
    }


def __main__() -> None:
    from datetime import timedelta
    from uuid import uuid4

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
    testing_session = sessionmaker(bind=engine, expire_on_commit=False)

    server_id_type = McpServerRegistry.__table__.c.server_id.type
    server_id_value = (
        uuid4()
        if type(server_id_type).__name__ in {"UUID", "Uuid"}
        else str(uuid4())
    )

    base = datetime(2024, 1, 1, tzinfo=timezone.utc)
    seeded = [
        {
            "server_id": server_id_value,
            "name": "scan-zero",
            "registry_source": "acceptance",
            "url": "https://example.com/scan-zero",
            "scan_count": 0,
            "last_scanned": None,
            "last_seen": base,
            "first_seen": base,
            "last_assessed": base,
        },
        {
            "server_id": str(uuid4()),
            "name": "scan-one",
            "registry_source": "acceptance",
            "url": "https://example.com/scan-one",
            "scan_count": 1,
            "last_scanned": base,
            "last_seen": base + timedelta(days=1),
            "first_seen": base,
            "last_assessed": base,
        },
        {
            "server_id": str(uuid4()),
            "name": "scan-five",
            "registry_source": "acceptance",
            "url": "https://example.com/scan-five",
            "scan_count": 5,
            "last_scanned": base + timedelta(days=2),
            "last_seen": base + timedelta(days=2),
            "first_seen": base,
            "last_assessed": base,
        },
        {
            "server_id": str(uuid4()),
            "name": "scan-twelve",
            "registry_source": "acceptance",
            "url": "https://example.com/scan-twelve",
            "scan_count": 12,
            "last_scanned": base + timedelta(days=3),
            "last_seen": base + timedelta(days=2),
            "first_seen": base,
            "last_assessed": base,
        },
    ]

    with testing_session() as session:
        session.add_all(McpServerRegistry(**row) for row in seeded)
        session.commit()

    def override_get_session():
        with testing_session() as session:
            yield session

    that_app = FastAPI()

    @that_app.get("/api/registry/scan-count-distribution")
    def scan_count_distribution(session: Session = Depends(get_session)):
        return get_scan_count_distribution(session)

    that_app.dependency_overrides[get_session] = override_get_session

    with TestClient(that_app) as client:
        response = client.get("/api/registry/scan-count-distribution")

    assert response.status_code == 200, response.text
    payload = response.json()
    band_counts = {item["band"]: item["servers"] for item in payload["bands"]}

    assert payload["total_servers"] == 4
    assert sum(band_counts.values()) == 4
    assert band_counts["10+"] == 1
    assert payload["never_scanned"] == 1
    assert payload["stale_scanned"] == 1

    print("PASS")


if __name__ == "__main__":
    __main__()