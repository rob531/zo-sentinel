"""HTTP surface for tool snapshot read-date distribution."""
from __future__ import annotations

from fastapi import APIRouter, Depends, FastAPI, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpToolListSnapshot

from .logic import distribution_read_date

router = APIRouter(prefix="/api/tool-snapshot", tags=["tool-snapshot"])


class ReadDateBucket(BaseModel):
    read_date: str
    count: int
    share: float


class ReadDateDistributionResponse(BaseModel):
    total: int
    buckets: list[ReadDateBucket]


@router.get(
    "/read-date-distribution",
    response_model=ReadDateDistributionResponse,
)
def get_read_date_distribution(
    db: Session = Depends(get_session),
    source: str | None = Query(default=None),
) -> ReadDateDistributionResponse:
    return ReadDateDistributionResponse.model_validate(
        distribution_read_date(db, source)
    )


if __name__ == "__main__":
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    test_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpToolListSnapshot.__table__.create(test_engine)
    TestSession = sessionmaker(bind=test_engine, expire_on_commit=False)

    with TestSession() as session:
        session.add_all(
            [
                McpToolListSnapshot(
                    id=1,
                    read_date="2026-01-01",
                    server_id=1,
                    tool_name="alpha",
                    source="test",
                ),
                McpToolListSnapshot(
                    id=2,
                    read_date="2026-01-02",
                    server_id=1,
                    tool_name="beta",
                    source="test",
                ),
                McpToolListSnapshot(
                    id=3,
                    read_date="2026-01-02",
                    server_id=2,
                    tool_name="gamma",
                    source="test",
                ),
            ]
        )
        session.commit()

    test_app = FastAPI()
    test_app.include_router(router)
    test_app.dependency_overrides[get_session] = lambda: TestSession()

    response = TestClient(test_app).get(
        "/api/tool-snapshot/read-date-distribution"
    )
    payload = response.json()
    assert response.status_code == 200
    assert payload["total"] == 3
    assert len(payload["buckets"]) == 2
    assert payload["buckets"][0]["read_date"] == "2026-01-02"
    assert payload["buckets"][0]["count"] == 2
    print("PASS")