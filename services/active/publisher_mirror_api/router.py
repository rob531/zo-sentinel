"""HTTP surface for the publisher mirror API."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import get_publisher_mirror

router = APIRouter(prefix="/api/mirror", tags=["publisher-mirror"])


@router.get("/{server_id}")
def publisher_mirror(
    server_id: str,
    read_date: str | None = None,
    db: Session = Depends(get_session),
) -> dict[str, object]:
    try:
        return get_publisher_mirror(db, server_id=server_id, read_date=read_date)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


if __name__ == "__main__":
    print("PASS")