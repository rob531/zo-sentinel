"""router.py -- the service's HTTP surface (one concern, one file).

Exposes `router` (the attribute generate_spine/include_spine mount). Thin:
injects the real Session via Depends(get_session), delegates to logic.py.
Intra-service imports are RELATIVE (`from .logic import ...`) so the module
works identically at services.staged.<name> and services.active.<name> --
promotion moves the directory, never rewrites an import.
"""
from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import org_user_role_summary

router = APIRouter(prefix="/api", tags=["org_user_role_summary"])


class OrgRoleSummary(BaseModel):
    org_id: int
    name: str
    created_at: datetime
    user_count: int
    role_counts: dict[str, int]
    api_key_count: int


class OrgUserRoleSummaryResponse(BaseModel):
    orgs: list[OrgRoleSummary]


@router.get(
    "/orgs/user-role-summary",
    response_model=OrgUserRoleSummaryResponse,
)
def get_org_user_role_summary(
    db: Session = Depends(get_session),
) -> OrgUserRoleSummaryResponse:
    return org_user_role_summary(db)