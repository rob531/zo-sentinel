"""HTTP surface for server identity base-key collision reporting."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import base_key_collision_report

router = APIRouter(prefix="/api", tags=["identity"])


class BaseKeyCollisionGroup(BaseModel):
    base_key: str
    identity_keys: list[str]
    identity_classes: list[str]
    rows: int
    canonical_servers: int


class BaseKeyCollisionResponse(BaseModel):
    colliding_base_keys: int
    groups: list[BaseKeyCollisionGroup]


@router.get(
    "/identity/base-key-collisions",
    response_model=BaseKeyCollisionResponse,
)
def get_base_key_collisions(
    db: Session = Depends(get_session),
) -> BaseKeyCollisionResponse:
    return BaseKeyCollisionResponse(**base_key_collision_report(db))