"""HTTP surface for statement tie-out analysis."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import get_statement_tie_out

router = APIRouter(prefix="/api/tie-out", tags=["statement-tie-out"])


@router.get("/{server_id}")
def statement_tie_out(
    server_id: str,
    read_date: str | None = Query(default=None),
    session: Session = Depends(get_session),
) -> dict:
    try:
        return get_statement_tie_out(
            session,
            server_id=server_id,
            read_date=read_date,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc