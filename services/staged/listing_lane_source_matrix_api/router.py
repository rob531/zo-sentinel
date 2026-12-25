"""HTTP surface for the listing lane/source matrix service."""
from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpListingHistory

from .logic import lane_source_matrix

router = APIRouter(prefix="/api", tags=["listing-lane-source-matrix"])


class MatrixEntry(BaseModel):
    lane: str | None
    registry_source: str | None
    listings: int


class LaneSourceMatrixResponse(BaseModel):
    matrix: list[MatrixEntry]
    lanes: list[str | None]
    sources: list[str | None]


def _response_payload(result: Any) -> dict[str, Any]:
    if isinstance(result, Mapping):
        raw_matrix = result.get("matrix", [])
        lanes = result.get("lanes")
        sources = result.get("sources")
    elif isinstance(result, tuple) and len(result) == 3:
        raw_matrix, lanes, sources = result
    else:
        raw_matrix = result
        lanes = None
        sources = None

    matrix: list[MatrixEntry] = []
    for row in raw_matrix or []:
        if isinstance(row, Mapping):
            lane = row.get("lane")
            source = row.get("registry_source")
            listings = row.get("listings", row.get("count", 0))
        else:
            lane, source, listings = row
        matrix.append(
            MatrixEntry(
                lane=lane,
                registry_source=source,
                listings=int(listings),
            )
        )

    if lanes is None:
        lanes = sorted(
            {entry.lane for entry in matrix if entry.lane is not None},
            key=str,
        )
    if sources is None:
        sources = sorted(
            {entry.registry_source for entry in matrix if entry.registry_source is not None},
            key=str,
        )

    return {"matrix": matrix, "lanes": list(lanes), "sources": list(sources)}


@router.get("/registry/lane-source-matrix", response_model=LaneSourceMatrixResponse)
def get_lane_source_matrix(
    db: Session = Depends(get_session),
) -> LaneSourceMatrixResponse:
    return LaneSourceMatrixResponse(**_response_payload(lane_source_matrix(db)))


if __name__ == "__main__":
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    test_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpListingHistory.__table__.create(test_engine)
    TestingSession = sessionmaker(bind=test_engine, autoflush=False, autocommit=False)

    seed_rows = [
        ("lane-a", "source-a"),
        ("lane-a", "source-b"),
        ("lane-b", "source-a"),
        ("lane-b", "source-b"),
        ("lane-a", "source-a"),
    ]
    with TestingSession() as db:
        for listing_sha256, (lane, registry_source) in enumerate(
            (row for row in seed_rows),
            start=1,
        ):
            db.add(
                McpListingHistory(
                    id=listing_sha256,
                    listing_sha256=f"listing-{listing_sha256}",
                    server_id=f"server-{listing_sha256}",
                    lane=lane,
                    registry_source=registry_source,
                )
            )
        db.commit()

    test_app = FastAPI()
    test_app.include_router(router)

    def override_get_session():
        with TestingSession() as db:
            yield db

    test_app.dependency_overrides[get_session] = override_get_session
    client = TestClient(test_app)
    response = client.get("/api/registry/lane-source-matrix")

    assert response.status_code == 200
    payload = response.json()
    assert sum(item["listings"] for item in payload["matrix"]) == 5
    assert len(set(payload["lanes"])) == 2
    print("PASS")