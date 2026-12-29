"""Read-only API surface for tool-description length bands."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpToolListSnapshot

from .logic import description_length_band

router = APIRouter(
    prefix="/api/tool-snapshot",
    tags=["tool-snapshot"],
)


class BandCount(BaseModel):
    band: str
    count: int
    servers: int


class LongestDescription(BaseModel):
    tool_name: str
    server_id: str
    length: int


class DescriptionLengthBandResponse(BaseModel):
    total: int
    bands: list[BandCount]
    longest: list[LongestDescription]


@router.get(
    "/description-length-band",
    response_model=DescriptionLengthBandResponse,
)
def get_description_length_band(
    db: Session = Depends(get_session),
) -> DescriptionLengthBandResponse:
    try:
        rows = db.execute(
            select(
                McpToolListSnapshot.tool_name,
                McpToolListSnapshot.server_id,
                func.coalesce(
                    func.length(func.trim(McpToolListSnapshot.description)),
                    0,
                ).label("description_length"),
            )
        ).all()
    except SQLAlchemyError:
        return DescriptionLengthBandResponse(total=0, bands=[], longest=[])

    band_counts: dict[str, dict[str, object]] = {}
    longest: list[LongestDescription] = []

    for tool_name, server_id, description_length in rows:
        band = description_length_band(int(description_length or 0))
        counts = band_counts.setdefault(
            band,
            {"count": 0, "servers": set()},
        )
        counts["count"] = int(counts["count"]) + 1
        counts["servers"].add(server_id)

        longest.append(
            LongestDescription(
                tool_name=tool_name,
                server_id=server_id,
                length=int(description_length or 0),
            )
        )

    longest.sort(key=lambda item: item.length, reverse=True)
    bands = [
        BandCount(
            band=band,
            count=int(values["count"]),
            servers=len(values["servers"]),
        )
        for band, values in band_counts.items()
    ]

    return DescriptionLengthBandResponse(
        total=len(rows),
        bands=bands,
        longest=longest[:10],
    )