"""HTTP surface for listing-history SHA-256 duplicate analysis."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import sha256_duplicate_profile

router = APIRouter(prefix="/api", tags=["listing-history"])


class Collision(BaseModel):
    listing_sha256: str
    server_ids: list[str]
    observations: int


class Repeat(BaseModel):
    listing_sha256: str
    server_id: str
    observations: int


class Sha256DuplicateProfileResponse(BaseModel):
    collision_hashes: int
    repeat_hashes: int
    collisions: list[Collision]
    repeats: list[Repeat]


@router.get(
    "/listing-history/sha256-duplicates",
    response_model=Sha256DuplicateProfileResponse,
)
def get_sha256_duplicate_profile(
    db: Session = Depends(get_session),
) -> Sha256DuplicateProfileResponse:
    result = sha256_duplicate_profile(db)
    return Sha256DuplicateProfileResponse(**result)