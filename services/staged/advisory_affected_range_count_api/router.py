"""router.py -- the service's HTTP surface (one concern, one file).

Thin APIRouter exposing `router`. Injects the real Session via Depends(get_session),
delegates to logic.py. Includes a self‑test that runs with an in‑memory SQLite
database and prints PASS when the contract is satisfied.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import advisory_affected_range_count

router = APIRouter(prefix="/api", tags=["advisory-affected-range-count"])


class BucketCount(BaseModel):
    bucket: str
    count: int
    pct: float = Field(..., ge=0, le=100)


class AdvisoryRangeDepthResponse(BaseModel):
    total: int
    by_bucket: list[BucketCount]
    max_ranges: int
    multi_range_packages: int


@router.get(
    "/vuln/advisory-range-depth",
    response_model=AdvisoryRangeDepthResponse,
    name="advisory_range_depth",
)
def get_advisory_range_depth(db: Session = Depends(get_session)) -> AdvisoryRangeDepthResponse:
    result = advisory_affected_range_count(db)
    return AdvisoryRangeDepthResponse(**result)


# --------------------------------------------------------------------------- #
# Self‑test
# --------------------------------------------------------------------------- #
if __name__ == "__main__":
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.models import VulnAdvisory

    # In‑memory SQLite engine
    ENGINE = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    # Create tables for the models we need
    VulnAdvisory.metadata.create_all(ENGINE)

    TestSessionLocal = sessionmaker(bind=ENGINE)

    # Dependency override yielding a Session bound to the in‑memory engine
    def get_test_session() -> Session:  # type: ignore[override]
        db = TestSessionLocal()
        try:
            yield db
        finally:
            db.close()

    # Seed test data
    with TestSessionLocal() as db:
        advisories = [
            # NULL affected_ranges -> 0 ranges
            VulnAdvisory(
                id="adv-0",
                feed="test",
                source_url="http://example.com/0",
                ecosystem="npm",
                package="pkg-zero",
                severity="low",
                affected_ranges=None,
            ),
            # 1-element list -> bucket "1"
            VulnAdvisory(
                id="adv-1",
                feed="test",
                source_url="http://example.com/1",
                ecosystem="npm",
                package="pkg-one",
                severity="medium",
                affected_ranges='["range1"]',
            ),
            # 3-element list -> bucket "3+"
            VulnAdvisory(
                id="adv-3",
                feed="test",
                source_url="http://example.com/3",
                ecosystem="npm",
                package="pkg-three",
                severity="high",
                affected_ranges='["r1","r2","r3"]',
            ),
            # 2-element list -> bucket "2"
            VulnAdvisory(
                id="adv-2",
                feed="test",
                source_url="http://example.com/2",
                ecosystem="npm",
                package="pkg-two",
                severity="critical",
                affected_ranges='["a","b"]',
            ),
        ]
        db.add_all(advisories)
        db.commit()

    # Build FastAPI app with overridden dependency
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_session] = get_test_session

    client = TestClient(app)

    resp = client.get("/api/vuln/advisory-range-depth")
    assert resp.status_code == 200, f"Unexpected status {resp.status_code}"
    data = resp.json()
    assert data["total"] == 4, f"total mismatch: {data['total']}"
    # Find bucket entries
    bucket_map = {b["bucket"]: b["count"] for b in data["by_bucket"]}
    assert bucket_map.get("0", 0) == 1, f"bucket 0 count {bucket_map.get('0')}"
    assert bucket_map.get("3+", 0) == 1, f"bucket 3+ count {bucket_map.get('3+')}"
    print("PASS")