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

from .logic import creator_role_mix

router = APIRouter(prefix="/api/perspectives", tags=["perspectives"])


class OrphanedPerspectivesResponse(BaseModel):
    count: int
    sample: list[int]


class UnmatchedRoleResponse(BaseModel):
    count: int
    sample: list[int]


class RoleDistributionResponse(BaseModel):
    role: str
    perspectives: int
    orgs: int


class CreatorRoleMixResponse(BaseModel):
    perspectives: int
    orphaned: OrphanedPerspectivesResponse
    unmatched_role: UnmatchedRoleResponse
    by_role: list[RoleDistributionResponse]


@router.get(
    "/creator-roles",
    response_model=CreatorRoleMixResponse,
)
def get_creator_role_mix(
    db: Session = Depends(get_session),
) -> CreatorRoleMixResponse:
    result = creator_role_mix(db)
    return CreatorRoleMixResponse.model_validate(result)