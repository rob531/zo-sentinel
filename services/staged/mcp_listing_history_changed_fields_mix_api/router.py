"""HTTP surface for listing-history changed-field aggregation."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpListingHistory

from .logic import changed_fields_mix

router = APIRouter(prefix="/api", tags=["listing-history"])


class ChangedField(BaseModel):
    field: str
    count: int
    servers: int


class ChangedFieldsMixResponse(BaseModel):
    total_rows: int
    fields: list[ChangedField]
    top_field: str | None


@router.get(
    "/listing-history/changed-fields-mix",
    response_model=ChangedFieldsMixResponse,
)
def get_changed_fields_mix(
    db: Session = Depends(get_session),
) -> ChangedFieldsMixResponse:
    result = changed_fields_mix(db)
    return ChangedFieldsMixResponse(**result)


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
    session_factory = sessionmaker(bind=engine, expire_on_commit=False)

    with session_factory() as session:
        session.add_all(
            [
                McpListingHistory(
                    id=1,
                    listing_sha256="listing-1",
                    server_id="server-1",
                    changed_fields="name",
                    lane="primary",
                    registry_source="test",
                ),
                McpListingHistory(
                    id=2,
                    listing_sha256="listing-2",
                    server_id="server-1",
                    changed_fields="name,url",
                    lane="primary",
                    registry_source="test",
                ),
                McpListingHistory(
                    id=3,
                    listing_sha256="listing-3",
                    server_id="server-2",
                    changed_fields="description",
                    lane="primary",
                    registry_source="test",
                ),
            ]
        )
        session.commit()

        test_app = FastAPI()
        test_app.include_router(router)
        test_app.dependency_overrides[get_session] = lambda: session

        response = TestClient(test_app).get(
            "/api/listing-history/changed-fields-mix"
        )
        assert response.status_code == 200
        payload = response.json()
        assert any(
            item["field"] == "name" and item["count"] == 2
            for item in payload["fields"]
        )
        assert payload["total_rows"] == 3

    print("PASS")