"""router.py -- the service's HTTP surface for handshake WWW-Auth scheme statistics."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import www_auth_scheme_distribution

router = APIRouter(prefix="/api", tags=["handshake"])


class SchemeCount(BaseModel):
    scheme: str
    count: int
    pct: float


class WwwAuthSchemeResponse(BaseModel):
    total: int
    schemes: list[SchemeCount]
    observed_servers: int


@router.get(
    "/handshake/www-auth-scheme",
    response_model=WwwAuthSchemeResponse,
)
def get_www_auth_scheme_distribution(
    db: Session = Depends(get_session),
) -> WwwAuthSchemeResponse:
    return www_auth_scheme_distribution(db)