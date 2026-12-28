"""HTTP surface for the listing-history changed-fields distribution service."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import changed_fields_distribution

router = APIRouter(
    prefix="/api",
    tags=["mcp-listing-history-changed-fields-distribution"],
)


class FieldCount(BaseModel):
    field: str
    count: int


class LaneCount(BaseModel):
    lane: str
    count: int


class ChangedFieldsDistributionResponse(BaseModel):
    total_rows: int
    distinct_fields: list[FieldCount]
    by_lane: list[LaneCount]


@router.get(
    "/listing-history/changed-fields-distribution",
    response_model=ChangedFieldsDistributionResponse,
)
def get_changed_fields_distribution(
    db: Session = Depends(get_session),
) -> ChangedFieldsDistributionResponse:
    result = changed_fields_distribution(db)
    return ChangedFieldsDistributionResponse(**result)


if __name__ == "__main__":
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
    McpListingHistory.__table__.create(test_engine)
    TestSession = sessionmaker(bind=test_engine, autoflush=False, autocommit=False)

    with TestSession() as session:
        session.add_all(
            [
                McpListingHistory(
                    id=1,
                    server_id=101,
                    listing_sha256="sha-1",
                    name="server-one",
                    registry_source="test",
                    url="https://example.test/one",
                    description="first",
                    changed_fields="name,url",
                    lane="public",
                ),
                McpListingHistory(
                    id=2,
                    server_id=102,
                    listing_sha256="sha-2",
                    name="server-two",
                    registry_source="test",
                    url="https://example.test/two",
                    description="second",
                    changed_fields="description",
                    lane="private",
                ),
                McpListingHistory(
                    id=3,
                    server_id=103,
                    listing_sha256="sha-3",
                    name="server-three",
                    registry_source="test",
                    url="https://example.test/three",
                    description="third",
                    changed_fields="name",
                    lane="public",
                ),
                McpListingHistory(
                    id=4,
                    server_id=104,
                    listing_sha256="sha-4",
                    name="server-four",
                    registry_source="test",
                    url="https://example.test/four",
                    description="fourth",
                    changed_fields="",
                    lane="public",
                ),
            ]
        )
        session.commit()

        test_app = FastAPI()
        test_app.include_router(router)

        def override_get_session():
            yield session

        test_app.dependency_overrides[get_session] = override_get_session
        response = TestClient(test_app).get(
            "/api/listing-history/changed-fields-distribution"
        )

        assert response.status_code == 200
        payload = response.json()
        assert payload["total_rows"] == 4
        fields = {item["field"]: item["count"] for item in payload["distinct_fields"]}
        assert fields["name"] == 2
        assert fields["url"] == 1
        assert "description" in fields
        assert "" not in fields
        print("PASS")