"""HTTP surface for unauthenticated-access staleness reporting."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import unauth_access_staleness

router = APIRouter(prefix="/api/unauth-access", tags=["unauth-access"])


class BandCount(BaseModel):
    band: str
    count: int


class FlagCount(BaseModel):
    unauth_access: bool
    count: int


class StalenessResponse(BaseModel):
    bands: list[BandCount]
    flags: list[FlagCount]
    total: int


@router.get("/staleness", response_model=StalenessResponse)
def get_staleness(db: Session = Depends(get_session)) -> StalenessResponse:
    result: Any = unauth_access_staleness(db)

    if isinstance(result, dict):
        bands = result.get("bands", result.get("band_counts", []))
        flags = result.get("flags", result.get("flag_counts", []))
        total = result.get("total", sum(item.get("count", 0) for item in bands))
    elif isinstance(result, (tuple, list)):
        if len(result) == 2:
            bands, flags = result
            total = sum(item.get("count", 0) for item in bands)
        elif len(result) == 3:
            bands, flags, total = result
        else:
            raise ValueError("Unexpected unauth-access staleness result")
    else:
        raise ValueError("Unexpected unauth-access staleness result")

    return StalenessResponse(bands=bands, flags=flags, total=total)