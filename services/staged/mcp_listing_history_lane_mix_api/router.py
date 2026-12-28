"""HTTP surface for listing-history lane mix reporting."""
from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import listing_history_lane_mix

router = APIRouter(
    prefix="/api/registry/listing-history",
    tags=["mcp-listing-history"],
)


class LaneMixItem(BaseModel):
    lane: str | None
    listing_count: int
    distinct_servers: int
    distinct_registry_sources: int
    changed_field_count: int
    latest_observed_at: datetime | None


class LaneMixResponse(BaseModel):
    lanes: list[LaneMixItem]
    total_listings: int
    lanes_count: int


@router.get("/lane-mix", response_model=LaneMixResponse)
def get_lane_mix(db: Session = Depends(get_session)) -> LaneMixResponse:
    return LaneMixResponse(**listing_history_lane_mix(db))


if __name__ == "__main__":
    from fastapi import FastAPI
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.models import McpListingHistory

    test_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpListingHistory.__table__.create(test_engine)
    SessionLocal = sessionmaker(bind=test_engine, expire_on_commit=False)

    with SessionLocal() as session:
        session.add_all(
            [
                McpListingHistory(
                    id=1,
                    server_id="server-a",
                    listing_sha256="sha-1",
                    name="Listing 1",
                    registry_source="source-a",
                    url="https://example.test/1",
                    description=None,
                    changed_fields="name,url",
                    lane="alpha",
                    observed_at=datetime(2024, 1, 1),
                ),
                McpListingHistory(
                    id=2,
                    server_id="server-a",
                    listing_sha256="sha-2",
                    name="Listing 2",
                    registry_source="source-a",
                    url="https://example.test/2",
                    description=None,
                    changed_fields="description",
                    lane="alpha",
                    observed_at=datetime(2024, 1, 2),
                ),
                McpListingHistory(
                    id=3,
                    server_id="server-b",
                    listing_sha256="sha-3",
                    name="Listing 3",
                    registry_source="source-b",
                    url="https://example.test/3",
                    description=None,
                    changed_fields=None,
                    lane="alpha",
                    observed_at=datetime(2024, 1, 3),
                ),
                McpListingHistory(
                    id=4,
                    server_id="server-c",
                    listing_sha256="sha-4",
                    name="Listing 4",
                    registry_source="source-a",
                    url="https://example.test/4",
                    description=None,
                    changed_fields="url",
                    lane="beta",
                    observed_at=datetime(2024, 1, 4),
                ),
                McpListingHistory(
                    id=5,
                    server_id="server-d",
                    listing_sha256="sha-5",
                    name="Listing 5",
                    registry_source="source-c",
                    url="https://example.test/5",
                    description=None,
                    changed_fields="",
                    lane="beta",
                    observed_at=datetime(2024, 1, 5),
                ),
            ]
        )
        session.commit()

        def override_get_session():
            yield session

        test_app = FastAPI()
        test_app.dependency_overrides[get_session] = override_get_session
        test_app.include_router(router)

        from fastapi.testclient import TestClient

        response = TestClient(test_app).get(
            "/api/registry/listing-history/lane-mix"
        )
        assert response.status_code == 200, response.text
        payload = response.json()
        assert payload["lanes_count"] == 2, payload
        assert payload["total_listings"] == 5, payload
        alpha = next(item for item in payload["lanes"] if item["lane"] == "alpha")
        assert alpha["listing_count"] == 3, payload
        assert alpha["distinct_servers"] == 2, payload

    print("PASS")