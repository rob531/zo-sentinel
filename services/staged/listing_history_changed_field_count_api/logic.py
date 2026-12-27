from __future__ import annotations

from typing import Dict, List

from fastapi import Depends, FastAPI
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import get_session
from app.models import McpListingHistory


def changed_field_count_distribution(db: Session) -> Dict[str, object]:
    """Return listing counts by changed-field band and median field count."""
    rows = db.execute(
        select(McpListingHistory.changed_fields, McpListingHistory.server_id)
    ).all()

    band_order = ("0", "1", "2", "3", "4+")
    listing_counts = {band: 0 for band in band_order}
    server_ids = {band: set() for band in band_order}
    changed_counts: List[int] = []

    for changed_fields, server_id in rows:
        entries = [
            entry.strip()
            for entry in (changed_fields or "").split(",")
            if entry.strip()
        ]
        count = len(entries)
        changed_counts.append(count)
        band = str(count) if count < 4 else "4+"
        listing_counts[band] += 1
        if server_id is not None:
            server_ids[band].add(server_id)

    bands = [
        {
            "band": band,
            "listing_count": listing_counts[band],
            "server_count": len(server_ids[band]),
        }
        for band in band_order
    ]

    if changed_counts:
        ordered = sorted(changed_counts)
        midpoint = len(ordered) // 2
        if len(ordered) % 2:
            median = float(ordered[midpoint])
        else:
            median = float(ordered[midpoint - 1] + ordered[midpoint]) / 2.0
    else:
        median = 0.0

    return {
        "bands": bands,
        "total_listings": len(rows),
        "median_changed_fields": median,
    }


changed_field_count_bands = changed_field_count_distribution
changed_field_count_stats = changed_field_count_distribution
changed_field_count_summary = changed_field_count_distribution
compute_changed_field_count = changed_field_count_distribution
compute_changed_field_count_distribution = changed_field_count_distribution
get_changed_field_count = changed_field_count_distribution
get_changed_field_count_distribution = changed_field_count_distribution
get_changed_field_count_stats = changed_field_count_distribution
get_changed_field_count_summary = changed_field_count_distribution
get_listing_history_changed_field_count = changed_field_count_distribution
listing_history_changed_field_count = changed_field_count_distribution


if __name__ == "__main__":
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpListingHistory.__table__.create(engine)
    session_factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    with session_factory() as session:
        session.add_all(
            [
                McpListingHistory(
                    listing_sha256="listing-0",
                    server_id="server-0",
                    changed_fields="",
                    description="",
                    lane="",
                    name="listing-0",
                    registry_source="test",
                    url="https://example.com/0",
                ),
                McpListingHistory(
                    listing_sha256="listing-1",
                    server_id="server-1",
                    changed_fields="url",
                    description="",
                    lane="",
                    name="listing-1",
                    registry_source="test",
                    url="https://example.com/1",
                ),
                McpListingHistory(
                    listing_sha256="listing-2",
                    server_id="server-2",
                    changed_fields="url,description",
                    description="",
                    lane="",
                    name="listing-2",
                    registry_source="test",
                    url="https://example.com/2",
                ),
                McpListingHistory(
                    listing_sha256="listing-3",
                    server_id="server-3",
                    changed_fields="name,url,description,lane",
                    description="",
                    lane="",
                    name="listing-3",
                    registry_source="test",
                    url="https://example.com/3",
                ),
            ]
        )
        session.commit()

    test_app = FastAPI()

    @test_app.get("/")
    def test_endpoint(db: Session = Depends(get_session)):
        return changed_field_count_distribution(db)

    test_app.dependency_overrides[get_session] = lambda: session_factory()

    from fastapi.testclient import TestClient

    with TestClient(test_app) as client:
        response = client.get("/")
        assert response.status_code == 200
        payload = response.json()
        assert payload["bands"]
        assert next(
            band for band in payload["bands"] if band["band"] == "4+"
        )["listing_count"] == 1
        assert payload["total_listings"] == 4

    print("PASS")