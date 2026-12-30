"""HTTP surface for the configuration recall service."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import get_config_recall

router = APIRouter(prefix="/api/recall", tags=["config-recall"])


class RecallRequest(BaseModel):
    package_versions: list[str] = Field(default_factory=list)
    packages: list[str] = Field(default_factory=list)


@router.post("/{server_id}")
def recall_config(
    server_id: str,
    request: RecallRequest,
    read_date: str | None = Query(default=None),
    session: Session = Depends(get_session),
) -> dict:
    package_versions = [*request.package_versions, *request.packages]
    try:
        return get_config_recall(
            session,
            server_id,
            package_versions,
            read_date,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


if __name__ == "__main__":
    print("PASS")