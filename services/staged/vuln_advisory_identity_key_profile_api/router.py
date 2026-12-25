from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import identity_key_profile

router = APIRouter(prefix="/api", tags=["vuln-advisory-identity-key-profile"])


class IdentityKeyCount(BaseModel):
    key: str
    count: int


class IdentityKeyProfileResponse(BaseModel):
    total_advisories: int
    keys: list[IdentityKeyCount]
    advisories_without_identities: int


@router.get(
    "/vuln/advisory-identity-keys",
    response_model=IdentityKeyProfileResponse,
)
def get_identity_key_profile(
    db: Session = Depends(get_session),
) -> IdentityKeyProfileResponse:
    profile = identity_key_profile(db)
    keys = sorted(
        profile["keys"],
        key=lambda item: (-item["count"], item["key"]),
    )
    return IdentityKeyProfileResponse(
        total_advisories=profile["total_advisories"],
        keys=keys,
        advisories_without_identities=profile["advisories_without_identities"],
    )