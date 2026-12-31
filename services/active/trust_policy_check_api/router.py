"""POST /api/policy/check -- judge a list of servers against the caller's own trust policy."""
from __future__ import annotations

from typing import List, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import MAX_IDS, check

router = APIRouter(prefix="/api/policy", tags=["trust-policy-check"])

Decision = Literal["allow", "reject"]


class TrustPolicy(BaseModel):
    max_tier: Optional[Literal["LOW", "MEDIUM", "HIGH", "CRITICAL"]] = Field(
        default=None, description="highest served tier accepted; omit for no tier cap")
    unrated: Decision = "reject"
    unassessed: Decision = "reject"
    withheld: Decision = "reject"
    not_found: Decision = "reject"
    require_trusted: bool = False
    reject_masquerade: bool = False


class PolicyCheckRequest(BaseModel):
    policy: TrustPolicy
    server_ids: List[str]


@router.post("/check")
def policy_check(req: PolicyCheckRequest, db: Session = Depends(get_session)) -> dict:
    """Stateless: the policy is read from the request, judged against served tiers, never stored."""
    ids = [s.strip() for s in req.server_ids if s and s.strip()]
    if not ids:
        raise HTTPException(status_code=400, detail="Provide at least one server_id")
    if len(ids) > MAX_IDS:
        raise HTTPException(status_code=400, detail=f"Provide at most {MAX_IDS} server_ids")
    return check(db, req.policy.model_dump(), ids)
