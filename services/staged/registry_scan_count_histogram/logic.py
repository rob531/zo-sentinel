"""logic.py -- registry scan-count histogram computation over the real registry."""

from __future__ import annotations

from typing import Dict, List, Optional, Tuple

from fastapi import Depends, FastAPI
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import get_session
from app.models import McpServerRegistry


BANDS: Tuple[str, ...] = ("0", "1-2", "3-5", "6-10", "11-50", "51+")


def _band_for_count(scan_count: Optional[int]) -> Optional[str]:
    if scan_count is None:
        return None
    if scan_count <= 0:
        return "0"
    if scan_count <= 2:
        return "1-2"
    if scan_count <= 5:
        return "3-5"
    if scan_count <= 10:
        return "6-10"
    if scan_count <= 50:
        return "11-50"
    return "51+"


def _bands_for_rows(rows: List[Tuple[Optional[int], Optional[str]]]) -> List[Dict[str, object]]:
    counts = {band: 0 for band in BANDS}
    for scan_count, _registry_source in rows:
        band = _band_for_count(scan_count)
        if band is not None:
            counts[band] += 1
    return [{"band": band, "count": int(counts[band])} for band in BANDS]


def scan_count_histogram(
    db: Session, registry_source: Optional[str] = None
) -> Dict[str, object]:
    """Return overall and per-source scan-count bands from the real registry."""
    query = select(
        McpServerRegistry.scan_count,
        McpServerRegistry.registry_source,
    )
    if registry_source is not None:
        query = query.where(McpServerRegistry.registry_source == registry_source)

    rows = [
        (scan_count, source)
        for scan_count, source in db.execute(query).all()
    ]

    by_source_rows: Dict[str, List[Tuple[Optional[int], Optional[str]]]] = {}
    for scan_count, source in rows:
        source_key = source if source is not None else "unknown"
        by_source_rows.setdefault(source_key, []).append((scan_count, source))

    by_source = [
        {
            "registry_source": source,
            "bands": _bands_for_rows(source_rows),
        }
        for source, source_rows in sorted(by_source_rows.items())
    ]

    never_scanned = sum(
        1
        for scan_count, _source in rows
        if scan_count is None or scan_count == 0
    )

    return {
        "bands": _bands_for_rows(rows),
        "by_source": by_source,
        "never_scanned": int(never_scanned),
        "total": int(len(rows)),
    }


compute_scan_count_histogram = scan_count_histogram
registry_scan_count_histogram = scan_count_histogram


def get_scan_count_histogram(
    registry_source: Optional[str] = None,
    db: Session = Depends(get_session),
) -> Dict[str, object]:
    """FastAPI dependency-aware entry point for the histogram."""
    return scan_count_histogram(db, registry_source)


if __name__ == "__main__":
    test_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpServerRegistry.__table__.create(test_engine)
    TestSession = sessionmaker(bind=test_engine)

    with TestSession() as session:
        session.add_all(
            [
                McpServerRegistry(server_id="one", scan_count=None, registry_source="alpha"),
                McpServerRegistry(server_id="two", scan_count=1, registry_source="alpha"),
                McpServerRegistry(server_id="three", scan_count=4, registry_source="beta"),
                McpServerRegistry(server_id="four", scan_count=60, registry_source="beta"),
            ]
        )
        session.commit()

    test_app = FastAPI()

    def override_get_session():
        with TestSession() as session:
            yield session

    test_app.dependency_overrides[get_session] = override_get_session

    @test_app.get("/api/registry/scan-count-histogram")
    def histogram_endpoint(
        registry_source: Optional[str] = None,
        db: Session = Depends(get_session),
    ):
        return scan_count_histogram(db, registry_source)

    from fastapi.testclient import TestClient

    response = TestClient(test_app).get("/api/registry/scan-count-histogram")
    assert response.status_code == 200
    payload = response.json()
    assert len(payload["bands"]) == 6
    assert payload["never_scanned"] == 1
    assert next(item for item in payload["bands"] if item["band"] == "51+")["count"] == 1
    assert payload["total"] == 4
    print("PASS")