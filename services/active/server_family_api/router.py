"""HTTP surface for server family and tool-set comparisons."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import get_server_family

router = APIRouter(prefix="/api/families", tags=["server-family"])


@router.get("/{server_id}")
def server_family(
    server_id: str,
    date: str | None = Query(default=None),
    session: Session = Depends(get_session),
) -> dict:
    try:
        return get_server_family(session=session, server_id=server_id, date=date)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc