"""logic.py -- the service's data/computation layer.

Reads the authoritative MCP server registry through the app SQLAlchemy session,
buckets lifetime scan counts, and computes tier mixes and medians in Python.
"""

from __future__ import annotations

from collections import Counter
from statistics import median
from typing import Dict, List, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpServerRegistry


BAND_ORDER = ("0", "1-2", "3-9", "10-49", "50+", "unknown")
MAX_LIMIT = 1000


def scan_count_band_summary(
    db: Session,
    registry_source: Optional[str] = None,
    limit: int = 200,
) -> Dict[str, object]:
    """Return scan-count bands for registered servers."""
    if limit < 1 or limit > MAX_LIMIT:
        raise ValueError(f"limit must be between 1 and {MAX_LIMIT}")

    statement = select(
        McpServerRegistry.server_id,
        McpServerRegistry.scan_count,
        McpServerRegistry.risk_tier,
    )
    if registry_source is not None:
        statement = statement.where(
            McpServerRegistry.registry_source == registry_source
        )
    statement = statement.order_by(McpServerRegistry.server_id).limit(limit)

    rows = db.execute(statement).all()

    counts = {band: 0 for band in BAND_ORDER}
    values: Dict[str, List[int]] = {band: [] for band in BAND_ORDER}
    tier_mix: Dict[str, Counter[str]] = {band: Counter() for band in BAND_ORDER}

    for _server_id, scan_count, risk_tier in rows:
        if scan_count is None:
            band = "unknown"
        elif scan_count == 0:
            band = "0"
        elif scan_count <= 2:
            band = "1-2"
        elif scan_count <= 9:
            band = "3-9"
        elif scan_count <= 49:
            band = "10-49"
        else:
            band = "50+"

        counts[band] += 1
        tier_mix[band][risk_tier or "unknown"] += 1
        if scan_count is not None:
            values[band].append(int(scan_count))

    bands = []
    for band in BAND_ORDER:
        band_values = values[band]
        bands.append(
            {
                "band": band,
                "server_count": counts[band],
                "median_scan_count": (
                    median(band_values) if band_values else None
                ),
                "risk_tier_mix": dict(tier_mix[band]),
            }
        )

    return {"bands": bands, "total_servers": len(rows)}


get_scan_count_bands = scan_count_band_summary
get_scan_count_band_summary = scan_count_band_summary


if __name__ == "__main__":
    from fastapi import Depends, FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    engine = create_engine(
        "sqlite+pysqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpServerRegistry.__table__.create(engine)
    SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)

    with SessionLocal() as session:
        session.add_all(
            [
                McpServerRegistry(
                    server_id="scan-band-test-0",
                    name="Scan band test 0",
                    registry_source="test",
                    scan_count=0,
                    risk_tier="low",
                ),
                McpServerRegistry(
                    server_id="scan-band-test-2",
                    name="Scan band test 2",
                    registry_source="test",
                    scan_count=2,
                    risk_tier="medium",
                ),
                McpServerRegistry(
                    server_id="scan-band-test-7",
                    name="Scan band test 7",
                    registry_source="test",
                    scan_count=7,
                    risk_tier="high",
                ),
                McpServerRegistry(
                    server_id="scan-band-test-100",
                    name="Scan band test 100",
                    registry_source="test",
                    scan_count=100,
                    risk_tier="critical",
                ),
            ]
        )
        session.commit()

    that_app = FastAPI()

    def override_session():
        with SessionLocal() as session:
            yield session

    that_app.dependency_overrides[get_session] = override_session

    @that_app.get("/api/servers/scan-count-band")
    def scan_count_band_endpoint(db: Session = Depends(get_session)):
        return scan_count_band_summary(db)

    response = TestClient(that_app).get("/api/servers/scan-count-band")
    assert response.status_code == 200
    payload = response.json()
    assert payload["total_servers"] == 4
    band_50_plus = next(
        band for band in payload["bands"] if band["band"] == "50+"
    )
    assert band_50_plus["server_count"] == 1
    assert all(
        isinstance(band["risk_tier_mix"], dict) for band in payload["bands"]
    )
    print("PASS")