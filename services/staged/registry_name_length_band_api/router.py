"""HTTP surface for registry server name length bands."""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpServerRegistry

from .logic import name_length_band

router = APIRouter(prefix="/api", tags=["registry"])


class NameLengthBand(BaseModel):
    band: str
    count: int
    sources: int


class RegistryNameLengthBandResponse(BaseModel):
    total: int = 0
    bands: list[NameLengthBand] = Field(default_factory=list)
    unnamed: int = 0


@router.get(
    "/registry/name-length-band",
    response_model=RegistryNameLengthBandResponse,
)
def get_registry_name_length_band(
    limit: int = Query(default=500, ge=1),
    db: Session = Depends(get_session),
) -> RegistryNameLengthBandResponse:
    try:
        statement = select(
            McpServerRegistry.server_id,
            McpServerRegistry.name,
            McpServerRegistry.registry_source,
            McpServerRegistry.risk_tier,
        ).limit(limit)
        rows = db.execute(statement).all()
    except SQLAlchemyError:
        return RegistryNameLengthBandResponse()

    counts = {"terse": 0, "standard": 0, "verbose": 0}
    sources = {"terse": set(), "standard": set(), "verbose": set()}
    unnamed = 0

    for row in rows:
        name = row.name
        if name is None or not name.strip():
            unnamed += 1
            continue

        band = name_length_band(name)
        if band not in counts:
            continue
        counts[band] += 1
        sources[band].add(row.registry_source)

    bands = [
        NameLengthBand(
            band=band,
            count=counts[band],
            sources=len(sources[band]),
        )
        for band in ("terse", "standard", "verbose")
        if counts[band]
    ]

    return RegistryNameLengthBandResponse(
        total=len(rows),
        bands=bands,
        unnamed=unnamed,
    )