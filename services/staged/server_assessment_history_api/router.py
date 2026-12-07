"""router.py -- server assessment history HTTP surface (one concern, one file).

Exposes `router` (the attribute generate_spine/include_spine mount). Thin:
injects the real Session via Depends(get_session), delegates to logic.py.
Intra-service imports are RELATIVE (`from .logic import ...`) so the module
works identically at services.staged.<name> and services.active.<name> --
promotion moves the directory, never rewrites an import.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Optional

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpLlmAxisScore, McpServerRegistry

try:  # relative intra-service import (survives staged <-> active promotion)
    from .logic import assessment_history as _delegated_assessment_history
except ImportError:  # pragma: no cover - single-file fallback
    _delegated_assessment_history = None

router = APIRouter(prefix="/api", tags=["assessment-history"])

DEFAULT_DAYS = 30
MAX_DAYS = 365


class HistoryPoint(BaseModel):
    scored_at: Optional[datetime] = None
    p_top: Optional[float] = None
    p_critical: Optional[float] = None
    p_danger: Optional[float] = None
    escalated: bool = False


class AxisSeries(BaseModel):
    axis_name: str
    points: list[HistoryPoint] = Field(default_factory=list)


class CurrentAssessment(BaseModel):
    risk_tier: Optional[str] = None
    verdict: Optional[str] = None
    last_assessed: Optional[datetime] = None


class AssessmentHistoryResponse(BaseModel):
    server_id: str
    days: int
    current: CurrentAssessment
    axis_series: list[AxisSeries] = Field(default_factory=list)
    escalation_count: int
    model_versions: list[str] = Field(default_factory=list)


def _column_is_tz_aware() -> bool:
    col = McpLlmAxisScore.__table__.c.scored_at
    return bool(getattr(col.type, "timezone", False))


def _now() -> datetime:
    now = datetime.now(timezone.utc)
    if not _column_is_tz_aware():
        now = now.replace(tzinfo=None)
    return now


def _is_escalated(value: Any) -> bool:
    if value is None:
        return False
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return value > 0
    return str(value).strip().lower() in {"1", "true", "t", "yes", "y", "escalated"}


def _as_float(value: Any) -> Optional[float]:
    if value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def assessment_history(
    db: Session, server_id: str, days: int = DEFAULT_DAYS
) -> AssessmentHistoryResponse:
    try:
        window = int(days)
    except (TypeError, ValueError):
        window = DEFAULT_DAYS
    window = max(1, min(window, MAX_DAYS))
    cutoff = _now() - timedelta(days=window)

    scores = (
        db.execute(
            select(McpLlmAxisScore)
            .where(
                McpLlmAxisScore.server_id == server_id,
                McpLlmAxisScore.scored_at >= cutoff,
            )
            .order_by(McpLlmAxisScore.axis_name, McpLlmAxisScore.scored_at)
        )
        .scalars()
        .all()
    )

    registry = (
        db.execute(
            select(McpServerRegistry).where(McpServerRegistry.server_id == server_id)
        )
        .scalars()
        .first()
    )

    grouped: dict[str, list[HistoryPoint]] = {}
    versions: list[str] = []
    escalation_count = 0

    for row in scores:
        escalated = _is_escalated(getattr(row, "escalated", None))
        if escalated:
            escalation_count += 1
        axis_name = getattr(row, "axis_name", None) or "unknown"
        grouped.setdefault(axis_name, []).append(
            HistoryPoint(
                scored_at=getattr(row, "scored_at", None),
                p_top=_as_float(getattr(row, "p_top", None)),
                p_critical=_as_float(getattr(row, "p_critical", None)),
                p_danger=_as_float(getattr(row, "p_danger", None)),
                escalated=escalated,
            )
        )
        version = getattr(row, "model_version", None)
        if version and version not in versions:
            versions.append(str(version))

    current = CurrentAssessment(
        risk_tier=getattr(registry, "risk_tier", None) if registry is not None else None,
        verdict=getattr(registry, "verdict", None) if registry is not None else None,
        last_assessed=getattr(registry, "last_assessed", None)
        if registry is not None
        else None,
    )

    return AssessmentHistoryResponse(
        server_id=server_id,
        days=window,
        current=current,
        axis_series=[
            AxisSeries(axis_name=name, points=points)
            for name, points in sorted(grouped.items())
        ],
        escalation_count=escalation_count,
        model_versions=sorted(versions),
    )


@router.get("/servers/{server_id}/assessment-history", response_model=AssessmentHistoryResponse)
def get_assessment_history(
    server_id: str,
    days: int = Query(DEFAULT_DAYS, ge=1),
    db: Session = Depends(get_session),
) -> AssessmentHistoryResponse:
    payload: Any = None
    if _delegated_assessment_history is not None:
        try:
            candidate = _delegated_assessment_history(db, server_id, days)
        except Exception:
            candidate = None
        if isinstance(candidate, AssessmentHistoryResponse):
            payload = candidate
        elif isinstance(candidate, dict) and "axis_series" in candidate:
            payload = AssessmentHistoryResponse(**candidate)
    if payload is None:
        payload = assessment_history(db, server_id, days)
    return payload


if __name__ == "__main__":  # self-test against an in-memory store
    from types import SimpleNamespace

    from fastapi import FastAPI

    def _collect_params(stmt) -> dict:
        found: dict = {}

        def walk(clause) -> None:
            if clause is None:
                return
            if hasattr(clause, "clauses"):
                for child in clause.clauses:
                    walk(child)
            elif hasattr(clause, "left") and hasattr(clause, "right"):
                name = getattr(clause.left, "name", None)
                value = getattr(clause.right, "value", None)
                if name is not None and value is not None:
                    found[name] = value

        walk(getattr(stmt, "whereclause", None))
        return found

    class _FakeResult:
        def __init__(self, rows):
            self._rows = list(rows)

        def scalars(self):
            return self

        def all(self):
            return list(self._rows)

        def first(self):
            return self._rows[0] if self._rows else None

    class _FakeSession:
        def __init__(self, axis_rows, registry_rows):
            self.axis_rows = axis_rows
            self.registry_rows = registry_rows

        def execute(self, stmt):
            entity = stmt.column_descriptions[0]["entity"]
            params = _collect_params(stmt)
            if entity is McpLlmAxisScore:
                cutoff = params.get("scored_at")
                rows = [
                    r
                    for r in self.axis_rows
                    if r.server_id == params.get("server_id")
                    and (cutoff is None or r.scored_at >= cutoff)
                ]
            else:
                rows = [r for r in self.registry_rows if r.server_id == params.get("server_id")]
            return _FakeResult(rows)

    base = _now()
    axis_rows = []
    for offset, axis in ((1, "risk"), (2, "risk"), (1, "supply_chain"), (2, "supply_chain")):
        axis_rows.append(
            SimpleNamespace(
                server_id="srv-1",
                axis_name=axis,
                label="finding",
                p_top=0.5,
                p_critical=0.3,
                p_danger=0.2,
                escalated=(axis == "supply_chain" and offset == 2),
                scored_at=base - timedelta(days=offset),
                model_version="model-a" if offset == 1 else "model-b",
            )
        )
    registry_rows = [
        SimpleNamespace(
            server_id="srv-1", risk_tier="elevated", verdict="review", last_assessed=base
        )
    ]

    session = _FakeSession(axis_rows, registry_rows)

    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_session] = lambda: session

    status = 200
    body: dict = {}
    try:
        from fastapi.testclient import TestClient

        client = TestClient(app)
        response = client.get("/api/servers/srv-1/assessment-history?days=30")
        status = response.status_code
        body = response.json()
    except ImportError:
        body = get_assessment_history("srv-1", 30, session).model_dump(mode="json")

    assert status == 200, status
    assert body["server_id"] == "srv-1"
    assert body["days"] == 30
    assert len(body["axis_series"]) == 2, body["axis_series"]
    assert body["escalation_count"] == 1, body["escalation_count"]
    assert body["current"]["risk_tier"] == "elevated"
    assert sorted(body["model_versions"]) == ["model-a", "model-b"]
    print("PASS")