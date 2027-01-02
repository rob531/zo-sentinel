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
from app.models import ApiKey

from .logic import label_fanout

router = APIRouter(prefix="/api", tags=["api_key_label_fanout"])


class OrgLabelFanout(BaseModel):
    org_id: str
    key_count: int
    distinct_labels: int
    modal_label: str
    modal_count: int


class LabelFanoutResponse(BaseModel):
    orgs: list[OrgLabelFanout]
    total_orgs: int
    total_keys: int


@router.get(
    "/keys/label-fanout",
    response_model=LabelFanoutResponse,
)
def get_label_fanout(
    db: Session = Depends(get_session),
) -> LabelFanoutResponse:
    result = label_fanout(db)
    return LabelFanoutResponse(
        orgs=[OrgLabelFanout(**org) for org in result["orgs"]],
        total_orgs=result["total_orgs"],
        total_keys=result["total_keys"],
    )