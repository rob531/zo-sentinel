from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

try:
    from .logic import tool_annotation_mix as _tool_annotation_mix
except ImportError:
    try:
        from .logic import get_tool_annotation_mix as _tool_annotation_mix
    except ImportError:
        from .logic import annotation_mix as _tool_annotation_mix

router = APIRouter(prefix="/api/tools/annotation-mix", tags=["tool-annotation-mix"])


class AnnotationFlagResponse(BaseModel):
    flag: str
    count: int
    pct: float


class UnannotatedResponse(BaseModel):
    count: int
    pct: float


class SourceAnnotationResponse(BaseModel):
    source: str | None
    total: int
    unannotated: int


class AnnotationMixResponse(BaseModel):
    days: int
    total_tools: int
    flags: list[AnnotationFlagResponse]
    unannotated: UnannotatedResponse
    by_source: list[SourceAnnotationResponse]


@router.get("", response_model=AnnotationMixResponse)
def get_annotation_mix(
    days: int = Query(default=30, ge=1, le=365),
    db: Session = Depends(get_session),
) -> AnnotationMixResponse:
    report = _tool_annotation_mix(db, days)
    if not isinstance(report, Mapping):
        report = {
            "total_tools": report[0],
            "flags": report[1],
            "unannotated": report[2],
            "by_source": report[3],
        }
    return AnnotationMixResponse(
        days=days,
        total_tools=report["total_tools"],
        flags=report["flags"],
        unannotated=report["unannotated"],
        by_source=report["by_source"],
    )


def _self_test() -> None:
    from datetime import date, timedelta

    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.models import McpToolListSnapshot

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpToolListSnapshot.__table__.create(engine)
    SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)
    session = SessionLocal()

    rows = [
        ("alpha", "tool-a", {"read_only": True}),
        ("alpha", "tool-b", {"destructive": True}),
        ("alpha", "tool-c", {}),
        ("beta", "tool-d", {"read_only": True}),
        ("beta", "tool-e", {}),
    ]
    for index, (source, tool_name, annotations) in enumerate(rows):
        session.add(
            McpToolListSnapshot(
                server_id=f"server-{index}",
                read_date=date.today() - timedelta(days=index),
                tool_name=tool_name,
                annotations=annotations,
                source=source,
            )
        )
    session.commit()

    def override_get_session():
        yield session

    application = FastAPI()
    application.include_router(router)
    application.dependency_overrides[get_session] = override_get_session

    response = TestClient(application).get("/api/tools/annotation-mix?days=30")
    assert response.status_code == 200
    payload = response.json()
    assert payload["total_tools"] == 5
    assert any(
        flag["flag"] == "read_only" and flag["count"] == 2
        for flag in payload["flags"]
    )
    assert payload["unannotated"]["count"] == 2
    assert len(payload["by_source"]) == 2
    print("PASS")


if __name__ == "__main__":
    _self_test()