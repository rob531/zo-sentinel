"""HTTP surface for the server alternatives service.

Session-written 2026-12-30: the builder never produced this router (only the
scaffold placeholder shipped), so the service mounted no routes. This is the
thin wrapper its spec asked for, matching the logic's real signature.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import get_server_alternatives

router = APIRouter(prefix="/api/alternatives", tags=["server-alternatives"])


@router.get("/{server_id}")
def server_alternatives(
    server_id: str,
    read_date: str | None = Query(default=None),
    session: Session = Depends(get_session),
) -> dict:
    try:
        return get_server_alternatives(session, server_id, read_date=read_date)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
