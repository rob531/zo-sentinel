"""HTTP surface for the approval change ledger API."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import get_approval_change_ledger

router = APIRouter(prefix="/api/changes", tags=["approval-change-ledger"])


@router.get("/{server_id}")
def get_changes(
    server_id: str,
    since: str | None = None,
    db: Session = Depends(get_session),
) -> dict:
    # Session repair 2026-12-30: since is optional (the logic falls back to the previous reading).
    try:
        return get_approval_change_ledger(db, server_id=server_id, since=since)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc