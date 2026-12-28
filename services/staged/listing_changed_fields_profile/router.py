"""router.py -- the service's HTTP surface (one concern, one file).

Exposes `router` (the attribute generate_spine/include_spine mount). Thin:
injects the real Session via Depends(get_session), delegates to logic.py.
Intra-service imports are RELATIVE (`from .logic import ...`) so the module
works identically at services.staged.<name> and services.active.<name> --
promotion moves the directory, never rewrites an import.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import listing_changed_fields_profile

router = APIRouter(prefix="/api/listing", tags=["listing"])


class ChangedFieldProfile(BaseModel):
    field: str
    occurrences: int
    servers: int


class ListingChangedFieldsProfileResponse(BaseModel):
    total_history_rows: int
    distinct_servers: int
    fields: list[ChangedFieldProfile]


@router.get(
    "/changed-fields",
    response_model=ListingChangedFieldsProfileResponse,
)
def get_changed_fields(
    top: int = Query(25),
    db: Session = Depends(get_session),
) -> ListingChangedFieldsProfileResponse:
    profile = listing_changed_fields_profile(db, top)
    return ListingChangedFieldsProfileResponse(**profile)