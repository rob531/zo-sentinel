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

from .logic import get_vuln_link_basis_breakdown

router = APIRouter(prefix="/api/vuln/links", tags=["vuln"])


class TopMatchValue(BaseModel):
    value: str
    count: int


class BasisBreakdown(BaseModel):
    match_basis: str
    links: int
    servers: int
    advisories: int
    avg_confidence: float
    top_values: list[TopMatchValue]


class BasisBreakdownResponse(BaseModel):
    bases: list[BasisBreakdown]
    total_links: int


@router.get("/basis", response_model=BasisBreakdownResponse)
def get_basis(
    db: Session = Depends(get_session),
) -> BasisBreakdownResponse:
    return get_vuln_link_basis_breakdown(db)