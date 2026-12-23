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

from .logic import org_member_role_breakdown

router = APIRouter(prefix="/api", tags=["org_member_role_breakdown"])


class OrgRoleBreakdown(BaseModel):
    org_id: str | int
    org_name: str
    total_members: int
    roles: dict[str, int]


class OrgMemberRoleBreakdownResponse(BaseModel):
    orgs: list[OrgRoleBreakdown]
    role_totals: dict[str, int]
    orgs_without_members: int


@router.get(
    "/orgs/members/roles",
    response_model=OrgMemberRoleBreakdownResponse,
)
def get_org_member_role_breakdown(
    db: Session = Depends(get_session),
) -> OrgMemberRoleBreakdownResponse:
    result = org_member_role_breakdown(db)
    return OrgMemberRoleBreakdownResponse(
        orgs=result["orgs"],
        role_totals=result["role_totals"],
        orgs_without_members=result["orgs_without_members"],
    )