"""router.py -- the service's HTTP surface (one concern, one file).

Exposes `router` for spine generation and mounts the role-headcount endpoint.
The real application session is injected and all data access is delegated to
logic.py.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import org_user_role_headcount

router = APIRouter(prefix="/api/orgs", tags=["org_user_role_headcount"])


class OrgRoleHeadcount(BaseModel):
    org_id: int
    org_name: str
    users: int
    roles: dict[str, int]
    created_at: str


class OrgRoleHeadcountResponse(BaseModel):
    orgs: list[OrgRoleHeadcount]
    total_orgs: int
    total_users: int


@router.get("/role-headcount", response_model=OrgRoleHeadcountResponse)
def get_org_role_headcount(
    db: Session = Depends(get_session),
) -> OrgRoleHeadcountResponse:
    orgs = org_user_role_headcount(db)
    return OrgRoleHeadcountResponse(
        orgs=orgs,
        total_orgs=len(orgs),
        total_users=sum(org["users"] for org in orgs),
    )