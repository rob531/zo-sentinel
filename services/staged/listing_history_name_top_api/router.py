"""HTTP surface for the listing history name top API."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import top_names

router = APIRouter(prefix="/api", tags=["listing-history"])


class NameObservation(BaseModel):
    name: str
    observations: int
    servers: int


class TopNamesResponse(BaseModel):
    names: list[NameObservation]
    total_names: int


@router.get("/listing-history/top-names", response_model=TopNamesResponse)
def get_top_names(
    limit: int = Query(25, ge=1, le=200),
    db: Session = Depends(get_session),
) -> TopNamesResponse:
    result = top_names(db, limit)
    if isinstance(result, dict):
        return TopNamesResponse(**result)
    return TopNamesResponse(names=result, total_names=len(result))


def _self_test() -> None:
    from datetime import datetime, timezone

    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.models import McpListingHistory

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpListingHistory.__table__.create(engine)
    Session = sessionmaker(bind=engine, expire_on_commit=False)

    with Session() as db:
        db.add_all(
            [
                McpListingHistory(
                    id=1,
                    listing_sha256="sha-1",
                    server_id="server-1",
                    name="fetch-server",
                    observed_at=datetime.now(timezone.utc),
                ),
                McpListingHistory(
                    id=2,
                    listing_sha256="sha-2",
                    server_id="server-1",
                    name="fetch-server",
                    observed_at=datetime.now(timezone.utc),
                ),
                McpListingHistory(
                    id=3,
                    listing_sha256="sha-3",
                    server_id="server-2",
                    name="fetch-server",
                    observed_at=datetime.now(timezone.utc),
                ),
                McpListingHistory(
                    id=4,
                    listing_sha256="sha-4",
                    server_id="server-3",
                    name="other-server",
                    observed_at=datetime.now(timezone.utc),
                ),
                McpListingHistory(
                    id=5,
                    listing_sha256="sha-5",
                    server_id="server-4",
                    name="third-server",
                    observed_at=datetime.now(timezone.utc),
                ),
            ]
        )
        db.commit()

    test_app = FastAPI()
    test_app.include_router(router)

    def override_get_session():
        with Session() as db:
            yield db

    test_app.dependency_overrides[get_session] = override_get_session

    response = TestClient(test_app).get("/api/listing-history/top-names?limit=25")
    assert response.status_code == 200
    payload = response.json()
    assert len(payload["names"]) == 3
    assert next(item for item in payload["names"] if item["name"] == "fetch-server")[
        "observations"
    ] == 3
    print("PASS")


if __name__ == "__main__":
    _self_test()