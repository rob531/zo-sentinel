"""HTTP surface for advisory identity conflict discovery."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import find_identity_conflicts

router = APIRouter(
    prefix="/api/vuln-advisories",
    tags=["vuln-advisories"],
)


class IdentityConflict(BaseModel):
    identity: str
    advisory_ids: list[int]
    advisories: list[dict[str, Any]]
    severity_values: list[str]
    feeds: list[str]
    linked_servers: int
    max_match_confidence: float | None


class IdentityConflictResponse(BaseModel):
    limit: int
    min_occurrences: int
    conflicts: list[IdentityConflict]
    total: int


@router.get("/identity-conflicts", response_model=IdentityConflictResponse)
def get_identity_conflicts(
    limit: int = Query(50),
    min_occurrences: int = Query(2),
    db: Session = Depends(get_session),
) -> IdentityConflictResponse:
    result = find_identity_conflicts(
        db,
        limit=limit,
        min_occurrences=min_occurrences,
    )

    if isinstance(result, tuple):
        conflicts = result[0]
        total = result[1] if len(result) > 1 else len(conflicts)
    elif isinstance(result, dict):
        conflicts = result.get("conflicts", [])
        total = result.get("total", len(conflicts))
    else:
        conflicts = result
        total = len(conflicts)

    normalized_conflicts = []
    for conflict in conflicts:
        if not isinstance(conflict, dict):
            conflict = {
                "identity": getattr(conflict, "identity", ""),
                "advisory_ids": getattr(conflict, "advisory_ids", []),
                "advisories": getattr(conflict, "advisories", []),
                "severity_values": getattr(conflict, "severity_values", []),
                "feeds": getattr(conflict, "feeds", []),
                "linked_servers": getattr(conflict, "linked_servers", 0),
                "max_match_confidence": getattr(
                    conflict, "max_match_confidence", None
                ),
            }

        advisories = []
        for advisory in conflict.get("advisories", []):
            if isinstance(advisory, dict):
                advisories.append(advisory)
            elif hasattr(advisory, "model_dump"):
                advisories.append(advisory.model_dump())
            elif hasattr(advisory, "__table__"):
                advisories.append(
                    {
                        column.name: getattr(advisory, column.name)
                        for column in advisory.__table__.columns
                    }
                )
            else:
                advisories.append(dict(advisory))

        conflict["advisories"] = advisories
        normalized_conflicts.append(conflict)

    return IdentityConflictResponse(
        limit=limit,
        min_occurrences=min_occurrences,
        conflicts=normalized_conflicts,
        total=total,
    )