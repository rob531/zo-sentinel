"""HTTP surface for the approval change ledger service."""
from __future__ import annotations

from datetime import date
from typing import Any

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.db import get_session

try:
    from .logic import change_ledger
except ImportError:
    try:
        from .logic import get_change_ledger as change_ledger
    except ImportError:
        from .logic import build_change_ledger as change_ledger


router = APIRouter(prefix="/api", tags=["approval-change-ledger"])


@router.get("/changes/{server_id}")
def get_changes(
    server_id: str,
    since: date = Query(..., description="ISO date of the earlier snapshot"),
    db: Session = Depends(get_session),
) -> dict[str, Any]:
    """Return changes between dated tool-list snapshots for a server."""
    result = change_ledger(db, server_id, since)
    if isinstance(result, dict):
        return result
    return {"server_id": server_id, "since": since.isoformat(), "changes": result}


if __name__ == "__main__":
    from fastapi import FastAPI

    test_app = FastAPI()
    test_app.include_router(router)
    assert any(route.path == "/api/changes/{server_id}" for route in test_app.routes)
    print("PASS")