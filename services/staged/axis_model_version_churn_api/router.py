"""router.py -- the service's HTTP surface (one concern, one file).

Exposes `router` for the service spine. Thin: injects the real Session via
Depends(get_session), reads the authoritative ORM rows, and delegates to
logic.py. Intra-service imports are relative.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpLlmAxisScore

from .logic import build_model_version_churn

router = APIRouter(prefix="/api/axis/model-version-churn", tags=["axis"])


class ModelVersionChurnEntry(BaseModel):
    model_version: str
    adapter_sha256: str
    rows: int
    distinct_servers: int
    axes_covered: list[str]
    first_scored_at: str | None
    last_scored_at: str | None


class AdapterCount(BaseModel):
    model_version: str
    adapters: int


class ModelVersionChurnResponse(BaseModel):
    total_rows: int
    models: list[ModelVersionChurnEntry]
    adapter_counts: list[AdapterCount]


@router.get("", response_model=ModelVersionChurnResponse)
def get_model_version_churn(
    db: Session = Depends(get_session),
    limit: int = Query(default=200, ge=1),
) -> ModelVersionChurnResponse:
    statement = select(
        McpLlmAxisScore.id,
        McpLlmAxisScore.server_id,
        McpLlmAxisScore.axis_name,
        McpLlmAxisScore.model_version,
        McpLlmAxisScore.adapter_sha256,
        McpLlmAxisScore.scored_at,
    )
    rows = db.execute(statement).mappings().all()
    payload = build_model_version_churn([dict(row) for row in rows])

    payload["models"] = sorted(
        payload["models"],
        key=lambda entry: (-entry["rows"], entry["model_version"]),
    )[:limit]
    return ModelVersionChurnResponse(**payload)