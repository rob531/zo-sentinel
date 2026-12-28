"""HTTP surface for model-version score summaries."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpLlmAxisScore

from .logic import model_version_scores

router = APIRouter(prefix="/api", tags=["mcp-llm-axis-scores"])


class ModelVersionScore(BaseModel):
    model_version: str
    score_rows: int
    servers: int
    mean_p_top: float


class ModelVersionScoresResponse(BaseModel):
    days: int
    versions: list[ModelVersionScore]


@router.get(
    "/scores/model-version",
    response_model=ModelVersionScoresResponse,
)
def get_model_version_scores(
    days: int = 30,
    db: Session = Depends(get_session),
) -> ModelVersionScoresResponse:
    if days < 1 or days > 365:
        raise HTTPException(
            status_code=400,
            detail="days must be between 1 and 365",
        )

    versions = model_version_scores(db, days)
    return ModelVersionScoresResponse(
        days=days,
        versions=[ModelVersionScore(**version) for version in versions],
    )