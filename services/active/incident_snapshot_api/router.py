"""router.py -- HTTP surface for incident_snapshot_api.

Thin wrapper that injects a real SQLAlchemy Session via Depends(get_session)
and delegates to the service logic.
"""
from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, Path, Query
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import get_incident_snapshot

router = APIRouter(prefix="/api/incident", tags=["incident_snapshot"])


@router.get("/{server_id}", response_model=dict)
def incident_snapshot(
    server_id: str = Path(..., description="Identifier of the server"),
    at: Optional[str] = Query(
        None,
        description="Snapshot date in YYYY‑MM‑DD format; if omitted, the latest view is returned",
    ),
    db: Session = Depends(get_session),
) -> dict:
    """Return a snapshot of incident‑related data for a given server.

    Delegates to :func:`services.staged.incident_snapshot_api.logic.get_incident_snapshot`.
    """
    return get_incident_snapshot(db, server_id=server_id, at=at)