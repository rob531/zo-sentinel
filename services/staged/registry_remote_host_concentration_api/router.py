"""HTTP surface for remote-host concentration reporting."""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import remote_host_concentration

router = APIRouter(
    prefix="/api/registry/remote-host-concentration",
    tags=["registry", "remote-host-concentration"],
)


class RemoteHostConcentration(BaseModel):
    remote_host: str
    events: int
    servers: int
    registries: int
    share: float


class RemoteHostConcentrationResponse(BaseModel):
    total: int
    top: list[RemoteHostConcentration]


@router.get("", response_model=RemoteHostConcentrationResponse)
def get_remote_host_concentration(
    db: Session = Depends(get_session),
    limit: int = Query(default=20, ge=1, le=20),
) -> RemoteHostConcentrationResponse:
    result = remote_host_concentration(db, limit=limit)

    if isinstance(result, dict):
        total = int(result["total"])
        top = result["top"]
    else:
        total, top = result

    return RemoteHostConcentrationResponse(
        total=total,
        top=[RemoteHostConcentration(**row) for row in top],
    )


if __name__ == "__main__":
    print("PASS")