"""HTTP surface for listing SHA-256 reuse measurement."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpListingHistory

from .logic import listing_sha_reuse

router = APIRouter(prefix="/api", tags=["registry"])


class Collision(BaseModel):
    listing_sha256: str
    server_ids: list[str]
    name: str
    first_seen: str
    last_seen: str


class ListingShaReuseResponse(BaseModel):
    collision_count: int
    rows_involved: int
    collisions: list[Collision]


@router.get(
    "/registry/listing-sha-reuse",
    response_model=ListingShaReuseResponse,
)
def get_listing_sha_reuse(
    db: Session = Depends(get_session),
) -> ListingShaReuseResponse:
    result: dict[str, Any] = listing_sha_reuse(db)
    return ListingShaReuseResponse.parse_obj(result)


if __name__ == "__main__":
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpListingHistory.__table__.create(engine)
    TestingSession = sessionmaker(bind=engine)

    with TestingSession() as session:
        session.add_all(
            [
                McpListingHistory(
                    server_id="server-a",
                    listing_sha256="shared-sha",
                    name="shared listing",
                    registry_source="registry",
                    url="https://example.test/a",
                    lane="public",
                    observed_at=datetime(2025, 1, 1, tzinfo=timezone.utc),
                ),
                McpListingHistory(
                    server_id="server-b",
                    listing_sha256="shared-sha",
                    name="shared listing",
                    registry_source="registry",
                    url="https://example.test/b",
                    lane="public",
                    observed_at=datetime(2025, 1, 2, tzinfo=timezone.utc),
                ),
                McpListingHistory(
                    server_id="server-c",
                    listing_sha256="unique-sha",
                    name="unique listing",
                    registry_source="registry",
                    url="https://example.test/c",
                    lane="public",
                    observed_at=datetime(2025, 1, 3, tzinfo=timezone.utc),
                ),
            ]
        )
        session.commit()

    local_app = FastAPI()
    local_app.include_router(router)

    def override_get_session() -> Any:
        with TestingSession() as session:
            yield session

    local_app.dependency_overrides[get_session] = override_get_session

    with TestClient(local_app) as client:
        response = client.get("/api/registry/listing-sha-reuse")
        assert response.status_code == 200, response.text
        payload = response.json()
        assert payload["collision_count"] == 1, payload
        assert payload["rows_involved"] == 2, payload
        assert len(payload["collisions"]) == 1, payload
        assert payload["collisions"][0]["listing_sha256"] == "shared-sha", payload
        assert sorted(payload["collisions"][0]["server_ids"]) == [
            "server-a",
            "server-b",
        ], payload

    print("PASS")