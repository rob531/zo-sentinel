"""HTTP surface for perspective organisation fan-out reporting."""

from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import get_org_fanout

router = APIRouter(
    prefix="/api/perspectives",
    tags=["perspectives"],
)


class ChangeTypeCount(BaseModel):
    change_type: str
    count: int


class OrgFanout(BaseModel):
    org_id: str
    perspective_count: int
    event_count: int
    unseen_event_count: int
    change_types: list[ChangeTypeCount]
    last_event_at: datetime | None


class OrgFanoutResponse(BaseModel):
    orgs: list[OrgFanout]
    total_orgs: int
    total_events: int
    generated_at: datetime


@router.get("/org-fanout", response_model=OrgFanoutResponse)
def get_perspective_org_fanout(
    db: Session = Depends(get_session),
) -> OrgFanoutResponse:
    return OrgFanoutResponse.model_validate(get_org_fanout(db))