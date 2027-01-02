"""HTTP surface for unauthenticated-access field coverage."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpUnauthAccess

from .logic import field_coverage

router = APIRouter(prefix="/api", tags=["unauth-access"])


class FieldCoverage(BaseModel):
    field: str
    populated: int
    missing: int


class FieldCoverageResponse(BaseModel):
    total_rows: int
    distinct_servers: int
    fields: list[FieldCoverage]


@router.get(
    "/unauth-access/field-coverage",
    response_model=FieldCoverageResponse,
)
def get_field_coverage(db: Session = Depends(get_session)) -> FieldCoverageResponse:
    return field_coverage(db)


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
    SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    McpUnauthAccess.__table__.create(engine)

    with SessionLocal() as session:
        session.add_all(
            [
                McpUnauthAccess(
                    server_id="server-1",
                    url="https://example.test/one",
                    unauth_access="allowed",
                    source="scan",
                ),
                McpUnauthAccess(
                    server_id="server-2",
                    url="https://example.test/two",
                    unauth_access="allowed",
                    source="scan",
                ),
                McpUnauthAccess(
                    server_id="server-3",
                    url="https://example.test/three",
                    unauth_access="denied",
                    source="",
                ),
            ]
        )
        session.commit()

    def override_get_session():
        with SessionLocal() as session:
            yield session

    that_app = FastAPI()
    that_app.include_router(router)
    that_app.dependency_overrides[get_session] = override_get_session

    response = TestClient(that_app).get("/api/unauth-access/field-coverage")
    response.raise_for_status()
    payload = response.json()
    assert payload["total_rows"] == 3
    assert payload["distinct_servers"] == 3
    source = next(item for item in payload["fields"] if item["field"] == "source")
    assert source["missing"] == 1
    assert source["populated"] == 2
    print("PASS")