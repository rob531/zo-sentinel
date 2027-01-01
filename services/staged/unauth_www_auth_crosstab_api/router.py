"""HTTP surface for unauthenticated access and WWW-Authenticate crosstabs."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import unauth_www_auth_crosstab

router = APIRouter(prefix="/api", tags=["unauth_www_auth_crosstab_api"])


class WwwAuthCrosstabCell(BaseModel):
    unauth_access: str
    www_auth_state: str
    servers: int
    protocol_versions: list[str]


class UnauthWwwAuthCrosstabResponse(BaseModel):
    total_servers: int
    cells: list[WwwAuthCrosstabCell]


@router.get(
    "/access/unauth-www-auth-crosstab",
    response_model=UnauthWwwAuthCrosstabResponse,
)
def get_unauth_www_auth_crosstab(
    db: Session = Depends(get_session),
) -> UnauthWwwAuthCrosstabResponse:
    result = unauth_www_auth_crosstab(db)
    return UnauthWwwAuthCrosstabResponse(
        total_servers=result["total_servers"],
        cells=result["cells"],
    )