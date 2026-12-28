"""HTTP surface for MCP tool-list snapshot source-mix analytics."""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpToolListSnapshot

from .logic import source_mix

router = APIRouter(prefix="/api/tool-snapshots", tags=["tool-snapshots"])


class SourceMixGroupResponse(BaseModel):
    source: str | None
    rows: int
    servers: int
    tools: int
    pct_of_rows: float


class SourceMixResponse(BaseModel):
    total_rows: int
    distinct_servers: int
    distinct_tools: int
    by_source: list[SourceMixGroupResponse]


@router.get("/source-mix", response_model=SourceMixResponse)
def get_source_mix(
    limit: int | None = Query(default=None, ge=1, le=50),
    db: Session = Depends(get_session),
) -> SourceMixResponse:
    result = source_mix(db)
    groups = list(result.get("by_source", []))
    if limit is not None:
        groups = groups[: min(limit, 50)]
    return SourceMixResponse(
        total_rows=result["total_rows"],
        distinct_servers=result["distinct_servers"],
        distinct_tools=result["distinct_tools"],
        by_source=groups,
    )


if __name__ == "__main__":
    from datetime import date

    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    test_engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpToolListSnapshot.__table__.create(test_engine)
    TestingSession = sessionmaker(bind=test_engine, expire_on_commit=False)

    with TestingSession() as test_db:
        test_db.add_all(
            [
                McpToolListSnapshot(
                    id=1,
                    server_id=101,
                    read_date=date(2025, 1, 1),
                    tool_name="alpha",
                    title="Alpha",
                    source="registry",
                ),
                McpToolListSnapshot(
                    id=2,
                    server_id=101,
                    read_date=date(2025, 1, 2),
                    tool_name="beta",
                    title="Beta",
                    source="registry",
                ),
                McpToolListSnapshot(
                    id=3,
                    server_id=202,
                    read_date=date(2025, 1, 3),
                    tool_name="gamma",
                    title="Gamma",
                    source="manual",
                ),
                McpToolListSnapshot(
                    id=4,
                    server_id=303,
                    read_date=date(2025, 1, 4),
                    tool_name="delta",
                    title="Delta",
                    source="registry",
                ),
            ]
        )
        test_db.commit()

        that_app = FastAPI()
        that_app.include_router(router)

        def override_get_session():
            yield test_db

        that_app.dependency_overrides[get_session] = override_get_session
        response = TestClient(that_app).get("/api/tool-snapshots/source-mix")

        assert response.status_code == 200, response.text
        payload = response.json()
        assert len(payload["by_source"]) == 2, payload
        assert payload["total_rows"] == 4, payload
        assert payload["distinct_servers"] == 3, payload

    print("PASS")