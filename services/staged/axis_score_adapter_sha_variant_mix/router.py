"""router.py -- the service's HTTP surface (one concern, one file).

Exposes `router` (the attribute generate_spine/include_spine mount). Thin:
injects the real Session via Depends(get_session), delegates to logic.py.
Intra-service imports are RELATIVE (`from .logic import ...`) so the module
works identically at services.staged.<name> and services.active.<name> --
promotion moves the directory, never rewrites an import.
"""
from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import adapter_variant_mix

router = APIRouter(prefix="/api", tags=["axis_score_adapter_sha_variant_mix"])


class VariantItem(BaseModel):
    model_version: str
    adapter_sha256: str | None = Field(default=None)
    adapter_sha256_prefix: str | None = Field(default=None)
    decision_rule_version: str
    n: int
    servers: int
    axes: int
    first_seen: datetime
    last_seen: datetime


class ShaPrefixItem(BaseModel):
    prefix: str
    n: int


class AdapterVariantMixResponse(BaseModel):
    total_rows: int
    variants: list[VariantItem]
    sha_prefix_mix: list[ShaPrefixItem]
    generated_at: datetime


@router.get("/scoring/adapter-variants", response_model=AdapterVariantMixResponse)
def get_adapter_variant_mix_endpoint(db: Session = Depends(get_session)) -> AdapterVariantMixResponse:
    """Return a breakdown of axis‑score adapter variants."""
    result = adapter_variant_mix(db)
    return AdapterVariantMixResponse(**result)