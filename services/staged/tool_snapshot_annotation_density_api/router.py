"""HTTP surface for tool snapshot annotation density."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpToolListSnapshot

from .logic import annotation_density

router = APIRouter(prefix="/api", tags=["tool-snapshot-annotation-density"])


class ServerAnnotationDensity(BaseModel):
    server_id: str
    tool_count: int
    annotated_tools: int
    param_annotated_tools: int
    avg_description_chars: float
    density_band: str


class AnnotationDensityTotals(BaseModel):
    servers: int
    tools: int
    annotated_tools: int


class AnnotationDensityBand(BaseModel):
    band: str
    count: int


class AnnotationDensityResponse(BaseModel):
    servers: list[ServerAnnotationDensity]
    totals: AnnotationDensityTotals
    bands: list[AnnotationDensityBand]


@router.get(
    "/tools/annotation-density",
    response_model=AnnotationDensityResponse,
)
def get_annotation_density(
    db: Session = Depends(get_session),
) -> AnnotationDensityResponse:
    return AnnotationDensityResponse.parse_obj(annotation_density(db))


if __name__ == "__main__":
    from datetime import datetime, timezone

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
    McpToolListSnapshot.__table__.create(engine)
    TestingSession = sessionmaker(bind=engine)

    with TestingSession() as session:
        session.add_all(
            [
                McpToolListSnapshot(
                    id=1,
                    server_id="server-a",
                    read_date=datetime.now(timezone.utc),
                    tool_name="tool-a1",
                    title="Tool A1",
                    description="Alpha",
                    param_names=["value"],
                    annotations={"category": "read"},
                    tool_sha256="sha-a1",
                    source="test",
                ),
                McpToolListSnapshot(
                    id=2,
                    server_id="server-a",
                    read_date=datetime.now(timezone.utc),
                    tool_name="tool-a2",
                    title="Tool A2",
                    description="Beta",
                    param_names=["value"],
                    annotations={"category": "write"},
                    tool_sha256="sha-a2",
                    source="test",
                ),
                McpToolListSnapshot(
                    id=3,
                    server_id="server-a",
                    read_date=datetime.now(timezone.utc),
                    tool_name="tool-a3",
                    title="Tool A3",
                    description="Gamma",
                    param_names=["value"],
                    annotations={"category": "execute"},
                    tool_sha256="sha-a3",
                    source="test",
                ),
                McpToolListSnapshot(
                    id=4,
                    server_id="server-b",
                    read_date=datetime.now(timezone.utc),
                    tool_name="tool-b1",
                    title="Tool B1",
                    description="Delta",
                    param_names=[],
                    annotations=[],
                    tool_sha256="sha-b1",
                    source="test",
                ),
            ]
        )
        session.commit()

    test_app = FastAPI()
    test_app.include_router(router)
    test_app.dependency_overrides[get_session] = lambda: TestingSession()

    response = TestClient(test_app).get("/api/tools/annotation-density")
    assert response.status_code == 200
    payload = response.json()
    assert payload["totals"]["servers"] == 2
    assert payload["totals"]["tools"] == 4
    assert payload["totals"]["annotated_tools"] == 3
    print("PASS")