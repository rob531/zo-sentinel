"""HTTP surface for the MCP registry events ecosystem mix service."""
from __future__ import annotations

from datetime import datetime
from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpRegistryEvent

from .logic import ecosystem_mix

router = APIRouter(prefix="/api", tags=["mcp-registry-events"])


class EcosystemMixItem(BaseModel):
    ecosystem: str | None
    events: int
    distinct_servers: int
    first_seen: datetime | None
    last_seen: datetime | None


class EcosystemMixResponse(BaseModel):
    total: int
    ecosystems: list[EcosystemMixItem]


@router.get(
    "/registry-events/ecosystem-mix",
    response_model=EcosystemMixResponse,
)
def get_ecosystem_mix(db: Session = Depends(get_session)) -> EcosystemMixResponse:
    result: Any = ecosystem_mix(db)

    if isinstance(result, dict):
        raw_ecosystems = result.get("ecosystems", [])
        total = result.get("total")
    else:
        raw_ecosystems = result
        total = None

    ecosystems = [EcosystemMixItem.model_validate(item) for item in raw_ecosystems]
    if total is None:
        total = sum(item.events for item in ecosystems)

    return EcosystemMixResponse(total=total, ecosystems=ecosystems)