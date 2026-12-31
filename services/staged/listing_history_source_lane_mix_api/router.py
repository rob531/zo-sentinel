"""HTTP surface for listing-history source/lane mix analytics."""
from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import source_lane_mix

router = APIRouter(prefix="/api", tags=["listing-history"])


class SourceLaneMixPair(BaseModel):
    registry_source: str
    lane: str
    server_count: int
    latest_observed_at: datetime | None = None


class SourceLaneMixResponse(BaseModel):
    total_pairs: int
    pairs: list[SourceLaneMixPair]


@router.get(
    "/registry/listing-history/source-lane-mix",
    response_model=SourceLaneMixResponse,
)
def get_source_lane_mix(
    db: Session = Depends(get_session),
) -> SourceLaneMixResponse:
    rows = source_lane_mix(db)
    pairs = [
        SourceLaneMixPair(
            registry_source=row["registry_source"],
            lane=row["lane"],
            server_count=row["server_count"],
            latest_observed_at=row.get(
                "latest_observed_at", row.get("median_observed_at")
            ),
        )
        for row in rows
    ]
    return SourceLaneMixResponse(total_pairs=len(pairs), pairs=pairs)


if __name__ == "__main__":
    from datetime import timezone

    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.models import McpListingHistory

    test_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpListingHistory.__table__.create(bind=test_engine)
    test_session_factory = sessionmaker(bind=test_engine, expire_on_commit=False)

    with test_session_factory() as session:
        session.add_all(
            [
                McpListingHistory(
                    id=1,
                    server_id="server-a",
                    listing_sha256="a" * 64,
                    name="server-a",
                    registry_source="github",
                    changed_fields="{}",
                    lane="primary",
                    observed_at=datetime(2025, 1, 1, tzinfo=timezone.utc),
                    url="https://example.test/server-a",
                ),
                McpListingHistory(
                    id=2,
                    server_id="server-b",
                    listing_sha256="b" * 64,
                    name="server-b",
                    registry_source="github",
                    changed_fields="{}",
                    lane="primary",
                    observed_at=datetime(2025, 1, 2, tzinfo=timezone.utc),
                    url="https://example.test/server-b",
                ),
                McpListingHistory(
                    id=3,
                    server_id="server-c",
                    listing_sha256="c" * 64,
                    name="server-c",
                    registry_source="npm",
                    changed_fields="{}",
                    lane="community",
                    observed_at=datetime(2025, 1, 3, tzinfo=timezone.utc),
                    url="https://example.test/server-c",
                ),
                McpListingHistory(
                    id=4,
                    server_id="server-d",
                    listing_sha256="d" * 64,
                    name="server-d",
                    registry_source="pypi",
                    changed_fields="{}",
                    lane="primary",
                    observed_at=datetime(2025, 1, 4, tzinfo=timezone.utc),
                    url="https://example.test/server-d",
                ),
            ]
        )
        session.commit()

    test_app = FastAPI()
    test_app.include_router(router)

    def override_get_session():
        with test_session_factory() as session:
            yield session

    test_app.dependency_overrides[get_session] = override_get_session

    with TestClient(test_app) as client:
        response = client.get("/api/registry/listing-history/source-lane-mix")
        assert response.status_code == 200
        payload = response.json()
        assert payload["total_pairs"] == 3
        assert any(
            pair["registry_source"] == "github"
            and pair["lane"] == "primary"
            and pair["server_count"] == 2
            for pair in payload["pairs"]
        )

    print("PASS")