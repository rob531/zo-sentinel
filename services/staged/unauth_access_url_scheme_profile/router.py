"""HTTP surface for the unauthenticated-access URL scheme distribution profile."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import url_scheme_profile

router = APIRouter(
    prefix="/api/unauth-access",
    tags=["unauth-access"],
)


class URLSchemeProfile(BaseModel):
    scheme: str
    rows: int
    servers: int
    sources: int
    unauth_access_values: list[str]


class URLSchemeProfileResponse(BaseModel):
    schemes: list[URLSchemeProfile]
    total_rows: int


@router.get("/url-schemes", response_model=URLSchemeProfileResponse)
def get_url_scheme_profile(
    db: Session = Depends(get_session),
) -> URLSchemeProfileResponse:
    profile = url_scheme_profile(db)
    return URLSchemeProfileResponse(**profile)