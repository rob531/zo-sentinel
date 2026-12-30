"""HTTP surface for the configuration recall service.

Session-written 2026-12-30: the builder's router passed a list of package strings
positionally into a logic function that takes one package, one version and a
read_date by keyword, so every call failed. This router matches the logic's
real signature.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import get_config_recall

router = APIRouter(prefix="/api/recall", tags=["config-recall"])


class RecallRequest(BaseModel):
    package: str | None = None
    version: str | None = None
    ecosystem: str | None = None
    tool_name: str | None = None


@router.post("/{server_id}")
def recall_config(
    server_id: str,
    request: RecallRequest | None = None,
    read_date: str | None = Query(default=None),
    session: Session = Depends(get_session),
) -> dict:
    request = request or RecallRequest()
    try:
        return get_config_recall(
            session,
            server_id=server_id,
            package=request.package,
            version=request.version,
            ecosystem=request.ecosystem,
            tool_name=request.tool_name,
            read_date=read_date,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
