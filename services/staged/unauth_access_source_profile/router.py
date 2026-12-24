"""HTTP surface for the unauthenticated-access source profile service."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import unauth_access_source_profile

router = APIRouter(
    prefix="/api",
    tags=["unauth-access-source-profile"],
)


class SourceProfile(BaseModel):
    source: str
    rows: int
    servers: int
    share: float


class SourceProfileResponse(BaseModel):
    total_rows: int
    distinct_servers: int
    sources: list[SourceProfile]


@router.get(
    "/unauth-access/sources",
    response_model=SourceProfileResponse,
)
def get_unauth_access_sources(
    db: Session = Depends(get_session),
) -> SourceProfileResponse:
    return SourceProfileResponse.model_validate(
        unauth_access_source_profile(db)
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
    TestSession = sessionmaker(bind=test_engine, expire_on_commit=False)

    with TestSession() as session:
        session.add_all(
            [
                McpUnauthAccess(
                    server_id="server-1",
                    source="source-a",
                    unauth_access="enabled",
                    url="http://server-1",
                ),
                McpUnauthAccess(
                    server_id="server-2",
                    source="source-a",
                    unauth_access="enabled",
                    url="http://server-2",
                ),
                McpUnauthAccess(
                    server_id="server-3",
                    source="source-b",
                    unauth_access="enabled",
                    url="http://server-3",
                ),
            ]
        )
        session.commit()

    test_app = FastAPI()
    test_app.include_router(router)

    def override_get_session():
        with TestSession() as session:
            yield session

    test_app.dependency_overrides[get_session] = override_get_session

    response = TestClient(test_app).get("/api/unauth-access/sources")
    response.raise_for_status()
    payload = response.json()
    assert payload["total_rows"] == 3
    assert payload["distinct_servers"] == 3
    assert len(payload["sources"]) == 2
    assert any(
        item["source"] == "source-a" and item["rows"] == 2
        for item in payload["sources"]
    )
    assert abs(sum(item["share"] for item in payload["sources"]) - 1.0) < 1e-9
    print("PASS")