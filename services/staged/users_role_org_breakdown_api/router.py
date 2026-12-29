"""HTTP surface for the users role and organisation breakdown service."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import users_role_org_breakdown

router = APIRouter(prefix="/api", tags=["users_role_org_breakdown_api"])


class OrgUserCount(BaseModel):
    org_id: int
    org_name: str
    count: int


class UsersRoleOrgBreakdownResponse(BaseModel):
    total: int
    by_org: list[OrgUserCount]
    by_role: dict[str, int]
    orphan_users: int


@router.get(
    "/org/users/role-breakdown",
    response_model=UsersRoleOrgBreakdownResponse,
)
def get_users_role_org_breakdown(
    db: Session = Depends(get_session),
) -> UsersRoleOrgBreakdownResponse:
    return UsersRoleOrgBreakdownResponse(**users_role_org_breakdown(db))