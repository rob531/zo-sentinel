"""Data and API logic for server scan-count buckets."""

from __future__ import annotations

from typing import List

from fastapi import APIRouter, Depends, FastAPI
from pydantic import BaseModel
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import get_session
from app.models import McpServerRegistry


class ScanCountBucket(BaseModel):
    bucket: str
    count: int


class ScanCountBucketsResponse(BaseModel):
    buckets: List[ScanCountBucket]
    never_scanned: int
    max_scan_count: int
    total: int


router = APIRouter(prefix="/api")


@router.get(
    "/registry/scan-count-buckets",
    response_model=ScanCountBucketsResponse,
)
def scan_count_buckets(
    db: Session = Depends(get_session),
) -> ScanCountBucketsResponse:
    """Return registry servers grouped by their scan-count ranges."""
    scan_counts = list(
        db.execute(select(McpServerRegistry.scan_count)).scalars().all()
    )

    counts = {
        "never": 0,
        "one_to_two": 0,
        "three_to_five": 0,
        "six_to_ten": 0,
        "gt_ten": 0,
    }

    for scan_count in scan_counts:
        if scan_count is None or scan_count == 0:
            counts["never"] += 1
        elif scan_count <= 2:
            counts["one_to_two"] += 1
        elif scan_count <= 5:
            counts["three_to_five"] += 1
        elif scan_count <= 10:
            counts["six_to_ten"] += 1
        else:
            counts["gt_ten"] += 1

    numeric_counts = [
        int(scan_count)
        for scan_count in scan_counts
        if scan_count is not None
    ]

    return ScanCountBucketsResponse(
        buckets=[
            ScanCountBucket(bucket=bucket, count=count)
            for bucket, count in counts.items()
        ],
        never_scanned=counts["never"],
        max_scan_count=max(numeric_counts, default=0),
        total=len(scan_counts),
    )


app = FastAPI()
app.include_router(router)


if __name__ == "__main__":
    from fastapi.testclient import TestClient

    test_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpServerRegistry.__table__.create(test_engine)
    TestSession = sessionmaker(bind=test_engine)
    test_db = TestSession()

    seeded_rows = [
        McpServerRegistry(server_id="never-null", scan_count=None),
        McpServerRegistry(server_id="never-zero", scan_count=0),
        McpServerRegistry(server_id="one", scan_count=1),
        McpServerRegistry(server_id="two", scan_count=2),
        McpServerRegistry(server_id="eleven", scan_count=11),
    ]
    test_db.add_all(seeded_rows)
    test_db.commit()

    that_app = FastAPI()
    that_app.include_router(router)
    that_app.dependency_overrides[get_session] = lambda: test_db

    with TestClient(that_app) as client:
        response = client.get("/api/registry/scan-count-buckets")
        assert response.status_code == 200
        payload = response.json()

    assert sum(item["count"] for item in payload["buckets"]) == len(seeded_rows)
    assert payload["never_scanned"] == 2
    assert payload["max_scan_count"] == 11
    assert payload["total"] == len(seeded_rows)

    print("PASS")