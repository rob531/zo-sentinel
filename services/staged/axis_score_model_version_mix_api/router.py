"""HTTP surface for the axis score model-version mix service."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpLlmAxisScore

from .logic import model_version_mix

router = APIRouter(
    prefix="/api/scores",
    tags=["axis-score-model-version-mix"],
)


class ModelVersionMixItem(BaseModel):
    model_version: str
    score_rows: int
    servers: int
    axes: int


class ModelVersionMixResponse(BaseModel):
    model_versions: list[ModelVersionMixItem]


@router.get("/model-version-mix", response_model=ModelVersionMixResponse)
def get_model_version_mix(
    db: Session = Depends(get_session),
) -> ModelVersionMixResponse:
    rows = model_version_mix(db)
    if isinstance(rows, dict):
        rows = rows.get("model_versions", [])
    return ModelVersionMixResponse(
        model_versions=[ModelVersionMixItem(**row) for row in rows]
    )