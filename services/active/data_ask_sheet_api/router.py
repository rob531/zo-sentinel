"""HTTP surface for the data ask sheet API."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import get_data_ask_sheet

router = APIRouter(prefix="/api/asks", tags=["data-ask-sheet"])


@router.get("/{server_id:path}")
def get_ask_sheet(
    server_id: str,
    read_date: str | None = Query(default=None),
    db: Session = Depends(get_session),
) -> dict:
    # Session fix 2026-12-29: a malformed date is the caller's error (400), not a 500.
    try:
        return get_data_ask_sheet(db, server_id=server_id, read_date=read_date)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc