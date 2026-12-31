"""HTTP surface for tool description length bucket analytics."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpToolListSnapshot

from .logic import tool_description_length_buckets

router = APIRouter(
    prefix="/api",
    tags=["tool-description-length-buckets"],
)


class DescriptionLengthBucket(BaseModel):
    band: str
    count: int
    pct: float


class TopTool(BaseModel):
    server_id: str
    tool_name: str
    length: int


class DescriptionLengthBucketsResponse(BaseModel):
    total_tools: int
    buckets: list[DescriptionLengthBucket]
    empty_description_tools: int
    median_length: float
    top_tools: list[TopTool]
    as_of: str


@router.get(
    "/tools/description-length-buckets",
    response_model=DescriptionLengthBucketsResponse,
)
def get_description_length_buckets(
    server_id: str | None = None,
    db: Session = Depends(get_session),
) -> DescriptionLengthBucketsResponse:
    result = tool_description_length_buckets(db, server_id)
    return DescriptionLengthBucketsResponse(**result)