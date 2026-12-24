"""router.py -- the service's HTTP surface (one concern, one file).

Thin APIRouter exposing `router`. Injects the real Session via Depends(get_session)
and delegates to the service's logic module.
"""
from __future__ import annotations

from datetime import datetime
from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.db import get_session

# Service‑specific logic
from .logic import compute_seconds_bands

router = APIRouter(prefix="/api", tags=["freshness"])


class BandCount(BaseModel):
    band: str
    count: int


class SlowestSurface(BaseModel):
    surface: str
    compute_seconds: float


class FreshnessStatResponse(BaseModel):
    bands: list[BandCount]
    surfaces: int
    slowest: list[SlowestSurface]
    generated_at: datetime = Field(default_factory=datetime.utcnow)


@router.get(
    "/freshness/compute-seconds-bands",
    response_model=FreshnessStatResponse,
    name="freshness_compute_seconds_bands",
)
def get_freshness_compute_seconds_bands(
    db: Session = Depends(get_session),
) -> FreshnessStatResponse:
    """Return compute‑seconds band statistics for freshness data."""
    result = compute_seconds_bands(db)
    return FreshnessStatResponse(**result)


# --------------------------------------------------------------------------- #
# Self‑test (executed when running this module directly)
# --------------------------------------------------------------------------- #
if __name__ == "__main__":
    import sys
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.models import FreshnessStat

    # --------------------------------------------------------------------- #
    # In‑memory SQLite setup (mirrors the real app's session handling)
    # --------------------------------------------------------------------- #
    ENGINE = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    TestSessionLocal = sessionmaker(bind=ENGINE, autoflush=False, autocommit=False)

    # Create tables for the models we need
    FreshnessStat.metadata.create_all(bind=ENGINE)

    # Dependency override
    def get_test_session() -> Session:  # pragma: no cover
        return TestSessionLocal()

    # --------------------------------------------------------------------- #
    # FastAPI app with router mounted
    # --------------------------------------------------------------------- #
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_session] = get_test_session

    client = TestClient(app)

    # --------------------------------------------------------------------- #
    # Seed test data
    # --------------------------------------------------------------------- #
    test_data = [
        FreshnessStat(
            surface="surf_a",
            payload={},
            compute_seconds=0.5,
            computed_at=datetime.utcnow(),
        ),
        FreshnessStat(
            surface="surf_b",
            payload={},
            compute_seconds=0.9,
            computed_at=datetime.utcnow(),
        ),
        FreshnessStat(
            surface="surf_c",
            payload={},
            compute_seconds=2.0,
            computed_at=datetime.utcnow(),
        ),
        FreshnessStat(
            surface="surf_d",
            payload={},
            compute_seconds=10.0,
            computed_at=datetime.utcnow(),
        ),
        FreshnessStat(
            surface="surf_e",
            payload={},
            compute_seconds=45.0,
            computed_at=datetime.utcnow(),
        ),
        FreshnessStat(
            surface="surf_f",
            payload={},
            compute_seconds=200.0,
            computed_at=datetime.utcnow(),
        ),
    ]

    with TestSessionLocal() as sess:
        sess.add_all(test_data)
        sess.commit()

    # --------------------------------------------------------------------- #
    # Perform request and validate response
    # --------------------------------------------------------------------- #
    resp = client.get("/api/freshness/compute-seconds-bands")
    if resp.status_code != 200:
        print(f"❌ Unexpected status code: {resp.status_code}", file=sys.stderr)
        sys.exit(1)

    payload = resp.json()

    # Expected band counts
    expected_counts = {
        "[0,1)": 2,
        "[1,5)": 1,
        "[5,30)": 1,
        "[30,120)": 1,
        "[120,inf)": 1,
    }

    # Validate band aggregation
    band_dict = {b["band"]: b["count"] for b in payload["bands"]}
    if band_dict != expected_counts:
        print(f"❌ Band counts mismatch: {band_dict} != {expected_counts}", file=sys.stderr)
        sys.exit(1)

    # Validate distinct surface count
    if payload["surfaces"] != 6:
        print(f"❌ Surface count mismatch: {payload['surfaces']} != 6", file=sys.stderr)
        sys.exit(1)

    # Validate slowest surfaces ordering
    if not payload["slowest"]:
        print("❌ Slowest list empty", file=sys.stderr)
        sys.exit(1)
    if payload["slowest"][0]["surface"] != "surf_f":
        print(
            f"❌ Top slowest surface mismatch: {payload['slowest'][0]['surface']} != surf_f",
            file=sys.stderr,
        )
        sys.exit(1)

    print("PASS")