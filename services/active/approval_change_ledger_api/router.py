"""HTTP surface for the approval change ledger service."""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import get_approval_change_ledger

router = APIRouter(prefix="/api/changes", tags=["approval-change-ledger"])


@router.get("/{server_id}")
def get_changes(
    server_id: str,
    since: str = Query(default=""),
    db: Session = Depends(get_session),
) -> dict:
    return get_approval_change_ledger(db, server_id, since)