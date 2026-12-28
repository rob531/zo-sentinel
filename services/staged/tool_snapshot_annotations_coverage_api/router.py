from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpToolListSnapshot

from .logic import annotation_coverage

router = APIRouter(
    prefix="/api/tool-snapshots/annotation-coverage",
    tags=["tool-snapshots"],
)


class ServerCoverage(BaseModel):
    server_id: str
    tool_count: int
    annotated: int
    coverage_ratio: float


class AnnotationCoverageResponse(BaseModel):
    total_tool_rows: int
    with_annotations: int
    with_hints: int
    with_param_names: int
    with_description: int
    coverage_ratio: float
    by_server: list[ServerCoverage]
    generated_at: str


def _as_mapping(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _has_hint(value: Any) -> bool:
    annotations = _as_mapping(value)
    for key in ("destructiveHint", "readOnlyHint"):
        hint = annotations.get(key)
        if hint is not None and hint is not False and hint != "":
            return True
    return False


def _coverage(total: int, annotated: int) -> float:
    return annotated / total if total else 0.0


@router.get("", response_model=AnnotationCoverageResponse)
def get_annotation_coverage(
    db: Session = Depends(get_session),
) -> AnnotationCoverageResponse:
    result = annotation_coverage(db)

    if isinstance(result, AnnotationCoverageResponse):
        return result
    if not isinstance(result, dict):
        result = {
            "total_tool_rows": 0,
            "with_annotations": 0,
            "with_hints": 0,
            "with_param_names": 0,
            "with_description": 0,
            "coverage_ratio": 0.0,
            "by_server": [],
        }

    rows = db.execute(
        select(
            McpToolListSnapshot.server_id,
            McpToolListSnapshot.description,
            McpToolListSnapshot.param_names,
            McpToolListSnapshot.annotations,
        )
    ).all()

    total = len(rows)
    annotated = sum(1 for row in rows if _as_mapping(row.annotations))
    with_hints = sum(1 for row in rows if _has_hint(row.annotations))
    with_param_names = sum(
        1
        for row in rows
        if isinstance(row.param_names, list) and bool(row.param_names)
    )
    with_description = sum(
        1
        for row in rows
        if isinstance(row.description, str) and bool(row.description.strip())
    )

    by_server: dict[str, dict[str, int]] = {}
    for row in rows:
        server = by_server.setdefault(
            str(row.server_id) if row.server_id is not None else "",
            {"tool_count": 0, "annotated": 0},
        )
        server["tool_count"] += 1
        if _as_mapping(row.annotations):
            server["annotated"] += 1

    server_rows = [
        ServerCoverage(
            server_id=server_id,
            tool_count=values["tool_count"],
            annotated=values["annotated"],
            coverage_ratio=_coverage(values["tool_count"], values["annotated"]),
        )
        for server_id, values in sorted(
            by_server.items(),
            key=lambda item: (-item[1]["tool_count"], item[0]),
        )[:20]
    ]

    return AnnotationCoverageResponse(
        total_tool_rows=total,
        with_annotations=annotated,
        with_hints=with_hints,
        with_param_names=with_param_names,
        with_description=with_description,
        coverage_ratio=_coverage(total, annotated),
        by_server=server_rows,
        generated_at=datetime.now(timezone.utc).isoformat(),
    )