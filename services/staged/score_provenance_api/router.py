"""router.py -- the service's HTTP surface (one concern, one file).

Exposes `router` (the attribute generate_spine/include_spine mount). Thin:
injects the real Session via Depends(get_session), delegates to logic.py.
Intra-service imports are RELATIVE (`from .logic import ...`) so the module
works identically at services.staged.<name> and services.active.<name> --
promotion moves the directory, never rewrites an import.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import score_provenance

router = APIRouter(prefix="/api", tags=["scores"])


class ProvenanceEntry(BaseModel):
    model_version: str
    adapter_sha256: str
    decision_rule_version: str
    rows: int
    servers: int
    axes: list[str]


class ScoreProvenanceResponse(BaseModel):
    total_rows: int
    total_models: int
    provenance: list[ProvenanceEntry]


@router.get("/scores/provenance", response_model=ScoreProvenanceResponse)
def get_score_provenance(db: Session = Depends(get_session)) -> ScoreProvenanceResponse:
    return score_provenance(db)