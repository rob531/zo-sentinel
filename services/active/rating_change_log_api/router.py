from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import DEFAULT_LIMIT, MAX_LIMIT, get_day_log, get_latest, parse_day

router = APIRouter()


@router.get("/rating-changes/log")
def rating_change_log_index(session: Session = Depends(get_session)):
    """Pointer to the most recent day that has rating-change records."""
    try:
        return get_latest(session)
    except SQLAlchemyError:
        raise HTTPException(status_code=503, detail="rating-change log unavailable")


@router.get("/rating-changes/log/{day}")
def rating_change_log_day(
    day: str,
    server_id: str | None = Query(default=None, max_length=128),
    after_position: int = Query(default=0, ge=0),
    limit: int = Query(default=DEFAULT_LIMIT, ge=1, le=MAX_LIMIT),
    session: Session = Depends(get_session),
):
    """Append-only, hash-chained list of rating (label) changes for one UTC day."""
    try:
        parse_day(day)
    except ValueError:
        raise HTTPException(status_code=422, detail="day must be YYYY-MM-DD")
    try:
        return get_day_log(session, day, server_id, after_position, limit)
    except SQLAlchemyError:
        raise HTTPException(status_code=503, detail="rating-change log unavailable")
