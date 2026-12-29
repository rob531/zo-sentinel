"""HTTP surface for unauthenticated-access class mix reporting."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpUnauthAccess

from .logic import unauth_access_class_mix

router = APIRouter(prefix="/api", tags=["unauth-access"])


class UnauthAccessClass(BaseModel):
    unauth_access: str | None
    rows: int
    servers: int
    sources: int


class UnauthAccessClassMixResponse(BaseModel):
    total_rows: int
    distinct_servers: int
    classes: list[UnauthAccessClass]


@router.get(
    "/unauth-access/class-mix",
    response_model=UnauthAccessClassMixResponse,
)
def get_unauth_access_class_mix(
    source: str | None = None,
    db: Session = Depends(get_session),
) -> UnauthAccessClassMixResponse:
    return UnauthAccessClassMixResponse(
        **unauth_access_class_mix(db, source=source)
    )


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
    McpUnauthAccess.__table__.create(test_engine)
    TestSession = sessionmaker(bind=test_engine)

    with TestSession() as session:
        session.add_all(
            [
                McpUnauthAccess(
                    server_id="contract-server-1",
                    source="contract",
                    unauth_access="known-class",
                    url="https://example.test/one",
                ),
                McpUnauthAccess(
                    server_id="contract-server-2",
                    source="contract",
                    unauth_access="known-class",
                    url="https://example.test/two",
                ),
                McpUnauthAccess(
                    server_id="contract-server-3",
                    source="other",
                    unauth_access="other-class",
                    url="https://example.test/three",
                ),
            ]
        )
        session.commit()

    def override_get_session():
        with TestSession() as session:
            yield session

    test_app = FastAPI()
    test_app.include_router(router)
    test_app.dependency_overrides[get_session] = override_get_session

    with TestClient(test_app) as client:
        response = client.get("/api/unauth-access/class-mix")
        assert response.status_code == 200, response.text
        payload = response.json()
        assert payload["total_rows"] == 3, payload
        assert payload["distinct_servers"] == 3, payload
        known = next(
            item
            for item in payload["classes"]
            if item["unauth_access"] == "known-class"
        )
        assert known["rows"] == 2, payload

    print("PASS")