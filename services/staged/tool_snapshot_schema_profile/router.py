"""router.py -- the service's HTTP surface (one concern, one file).

Exposes `router` (the attribute generate_spine/include_spine mount). Thin:
injects the real Session via Depends(get_session), delegates to logic.py.
Intra-service imports are RELATIVE (`from .logic import ...`) so the module
works identically at services.staged.<name> and services.active.<name> --
promotion moves the directory, never rewrites an import.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import schema_profile

router = APIRouter(prefix="/api/tools", tags=["tool_snapshot_schema_profile"])


class TopTool(BaseModel):
    tool_name: str
    server_count: int
    max_param_count: int
    annotation_keys: list[str]


class BySource(BaseModel):
    source: str
    count: int


class SchemaProfileResponse(BaseModel):
    servers_covered: int
    tools_observed: int
    top_tools: list[TopTool]
    duplicate_tool_sha256: int
    empty_param_tools: int
    by_source: list[BySource]


@router.get("/schema-profile", response_model=SchemaProfileResponse)
def get_schema_profile(db: Session = Depends(get_session)) -> SchemaProfileResponse:
    result = schema_profile(db)
    return SchemaProfileResponse(**result)