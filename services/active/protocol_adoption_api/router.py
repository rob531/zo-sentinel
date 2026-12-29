"""router.py -- the service's HTTP surface (one concern, one file).

Exposes `router` (the attribute generate_spine/include_spine mount). Thin:
injects the real Session via Depends(get_session), delegates to logic.py.
Intra-service imports are RELATIVE (`from .logic import ...`) so the module
works identically at services.staged.<name> and services.active.<name> --
promotion moves the directory, never rewrites an import.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import get_protocol_adoption

router = APIRouter(prefix="/api/protocol-adoption", tags=["protocol-adoption"])


@router.get("")
def get_protocol_adoption_route(
    date: str | None = None,
    session: Session = Depends(get_session),
) -> dict:
    # Session fix 2026-12-29: a malformed date is the caller's error (400), not a 500.
    try:
        return get_protocol_adoption(session, date=date)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc