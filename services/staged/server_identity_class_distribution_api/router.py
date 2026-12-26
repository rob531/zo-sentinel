"""HTTP surface for identity-class distribution reporting."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import identity_class_distribution

router = APIRouter(prefix="/api", tags=["identity"])


class IdentityClassCount(BaseModel):
    identity_class: str
    server_count: int
    distinct_servers: int


class IdentityClassDistributionResponse(BaseModel):
    total: int
    classes: list[IdentityClassCount]


@router.get(
    "/identity/classes",
    response_model=IdentityClassDistributionResponse,
)
def get_identity_class_distribution(
    db: Session = Depends(get_session),
) -> IdentityClassDistributionResponse:
    distribution = identity_class_distribution(db)

    if isinstance(distribution, dict):
        raw_classes = distribution.get("classes", [])
    else:
        raw_classes = distribution

    classes = [
        IdentityClassCount(
            identity_class=str(item["identity_class"]),
            server_count=int(item["server_count"]),
            distinct_servers=int(item["distinct_servers"]),
        )
        for item in raw_classes
    ]
    classes.sort(key=lambda item: (-item.server_count, item.identity_class))

    return IdentityClassDistributionResponse(
        total=sum(item.server_count for item in classes),
        classes=classes,
    )