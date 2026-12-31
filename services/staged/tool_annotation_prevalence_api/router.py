from __future__ import annotations

from datetime import date, datetime, timezone

from fastapi import APIRouter, Depends
from fastapi.testclient import TestClient
from pydantic import BaseModel
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import get_session
from app.models import McpToolListSnapshot

from .logic import annotation_prevalence

router = APIRouter(prefix="/api", tags=["tool-annotation-prevalence"])


class AnnotationPrevalenceResponse(BaseModel):
    annotation_counts: dict[str, int]
    tools_total: int
    tools_annotated: int
    servers_covered: int


@router.get(
    "/tools/annotation-prevalence",
    response_model=AnnotationPrevalenceResponse,
)
def get_annotation_prevalence(
    server_id: str | None = None,
    db: Session = Depends(get_session),
) -> AnnotationPrevalenceResponse:
    result = annotation_prevalence(db, server_id=server_id)
    return AnnotationPrevalenceResponse(**result)


def _self_test() -> None:
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpToolListSnapshot.__table__.create(bind=engine)
    session_factory = sessionmaker(bind=engine, expire_on_commit=False)

    rows = [
        McpToolListSnapshot(
            server_id="server-a",
            tool_name="read_file",
            annotations={"readOnlyHint": True},
            observed_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
            read_date=date(2026, 1, 1),
        ),
        McpToolListSnapshot(
            server_id="server-a",
            tool_name="read_file",
            annotations={"readOnlyHint": True},
            observed_at=datetime(2026, 1, 2, tzinfo=timezone.utc),
            read_date=date(2026, 1, 2),
        ),
        McpToolListSnapshot(
            server_id="server-b",
            tool_name="delete_file",
            annotations={"destructiveHint": True},
            observed_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
            read_date=date(2026, 1, 1),
        ),
        McpToolListSnapshot(
            server_id="server-c",
            tool_name="search",
            annotations={},
            observed_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
            read_date=date(2026, 1, 1),
        ),
    ]

    with session_factory() as session:
        session.add_all(rows)
        session.commit()

    def override_get_session():
        with session_factory() as session:
            yield session

    from fastapi import FastAPI

    test_app = FastAPI()
    test_app.include_router(router)
    test_app.dependency_overrides[get_session] = override_get_session

    with TestClient(test_app) as client:
        response = client.get("/api/tools/annotation-prevalence")
        assert response.status_code == 200, response.text
        payload = response.json()
        assert payload["tools_total"] == 3, payload
        assert payload["tools_annotated"] == 2, payload
        assert payload["servers_covered"] == 3, payload
        assert payload["annotation_counts"]["readOnlyHint"] == 1, payload

    engine.dispose()
    print("PASS")


if __name__ == "__main__":
    _self_test()