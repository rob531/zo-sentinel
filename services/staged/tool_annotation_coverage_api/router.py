"""HTTP surface for tool annotation coverage."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, FastAPI, Query
from fastapi.testclient import TestClient
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpToolListSnapshot

from .logic import annotation_coverage

router = APIRouter(prefix="/api", tags=["tool-annotation-coverage"])


class ServerAnnotationCoverage(BaseModel):
    server_id: str | int | None
    total: int
    annotated: int
    coverage_pct: float


class AnnotationCoverageResponse(BaseModel):
    days: int
    total_tools: int
    annotated: int
    unannotated: int
    coverage_pct: float
    by_server: list[ServerAnnotationCoverage]


@router.get(
    "/tools/annotation-coverage",
    response_model=AnnotationCoverageResponse,
)
def get_annotation_coverage(
    days: int = Query(30, ge=1, le=365),
    db: Session = Depends(get_session),
) -> AnnotationCoverageResponse:
    payload = annotation_coverage(db, days=days)
    return AnnotationCoverageResponse(**payload)


def _self_test() -> None:
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    test_app = FastAPI()
    test_app.include_router(router)

    engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpToolListSnapshot.__table__.create(engine)
    session_factory = sessionmaker(bind=engine, expire_on_commit=False)
    now = datetime.now(timezone.utc)

    with session_factory() as session:
        session.add_all(
            [
                McpToolListSnapshot(
                    id=1,
                    server_id="seeded-server",
                    read_date=now,
                    tool_name="annotated_one",
                    annotations={"readOnlyHint": True},
                    tool_sha256="sha-annotated-one",
                    observed_at=now,
                ),
                McpToolListSnapshot(
                    id=2,
                    server_id="seeded-server",
                    read_date=now,
                    tool_name="annotated_two",
                    annotations={"destructiveHint": False},
                    tool_sha256="sha-annotated-two",
                    observed_at=now,
                ),
                McpToolListSnapshot(
                    id=3,
                    server_id="seeded-server",
                    read_date=now,
                    tool_name="empty_annotations",
                    annotations={},
                    tool_sha256="sha-empty",
                    observed_at=now,
                ),
                McpToolListSnapshot(
                    id=4,
                    server_id="seeded-server",
                    read_date=now,
                    tool_name="null_annotations",
                    annotations=None,
                    tool_sha256="sha-null",
                    observed_at=now,
                ),
            ]
        )
        session.commit()

    def override_get_session():
        with session_factory() as session:
            yield session

    test_app.dependency_overrides[get_session] = override_get_session

    with TestClient(test_app) as client:
        response = client.get("/api/tools/annotation-coverage", params={"days": 30})

    assert response.status_code == 200
    payload = response.json()
    assert payload["total_tools"] == 4
    assert payload["annotated"] == 2
    assert payload["unannotated"] == 2
    assert any(
        server["server_id"] == "seeded-server"
        for server in payload["by_server"]
    )
    print("PASS")


if __name__ == "__main__":
    _self_test()