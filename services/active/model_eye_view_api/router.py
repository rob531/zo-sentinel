"""HTTP surface for the model-eye-view service."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import get_model_eye_view

router = APIRouter(prefix="/api/model-view", tags=["model-eye-view"])


@router.get("/{server_id}")
def model_eye_view(
    server_id: str,
    read_date: str | None = None,
    session: Session = Depends(get_session),
) -> dict:
    try:
        return get_model_eye_view(
            session=session,
            server_id=server_id,
            read_date=read_date,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc