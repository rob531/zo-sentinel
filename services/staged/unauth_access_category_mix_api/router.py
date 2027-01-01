"""router.py -- unauthenticated-access category mix HTTP surface.

Exposes `router` for spine mounting and delegates all data access to the
service logic through the shared application database session.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import unauth_access_category_mix

router = APIRouter(prefix="/api", tags=["unauth-access"])


class CategoryMixItem(BaseModel):
    unauth_access: str | None
    servers: int
    rows: int
    share: float
    sources: int


class CategoryMixResponse(BaseModel):
    total_rows: int
    distinct_servers: int
    categories: list[CategoryMixItem]


@router.get(
    "/registry/unauth-access/category-mix",
    response_model=CategoryMixResponse,
)
def get_category_mix(
    db: Session = Depends(get_session),
) -> CategoryMixResponse:
    result = unauth_access_category_mix(db)
    return CategoryMixResponse(
        total_rows=result["total_rows"],
        distinct_servers=result["distinct_servers"],
        categories=[CategoryMixItem(**category) for category in result["categories"]],
    )


if __name__ == "__main__":
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.models import McpUnauthAccess

    test_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpUnauthAccess.__table__.create(test_engine)
    TestSession = sessionmaker(bind=test_engine, autoflush=False, autocommit=False)

    with TestSession() as db:
        db.add_all(
            [
                McpUnauthAccess(
                    server_id="server-public-1",
                    source="registry-a",
                    unauth_access="public",
                    url="https://example.test/public-1",
                ),
                McpUnauthAccess(
                    server_id="server-public-2",
                    source="registry-b",
                    unauth_access="public",
                    url="https://example.test/public-2",
                ),
                McpUnauthAccess(
                    server_id="server-private-1",
                    source="registry-a",
                    unauth_access="private",
                    url="https://example.test/private-1",
                ),
                McpUnauthAccess(
                    server_id="server-private-2",
                    source="registry-b",
                    unauth_access="private",
                    url="https://example.test/private-2",
                ),
            ]
        )
        db.commit()

    def override_get_session():
        db = TestSession()
        try:
            yield db
        finally:
            db.close()

    application = FastAPI()
    application.include_router(router)
    application.dependency_overrides[get_session] = override_get_session

    with TestClient(application) as client:
        response = client.get("/api/registry/unauth-access/category-mix")
        assert response.status_code == 200
        payload = response.json()
        assert len(payload["categories"]) == 2
        assert any(
            category["servers"] == 2
            for category in payload["categories"]
        )
        assert abs(sum(category["share"] for category in payload["categories"]) - 1.0) < 1e-9

    print("PASS")