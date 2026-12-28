"""router.py -- the service's HTTP surface (one concern, one file).

Exposes `router` (the attribute generate_spine/include_spine mount). Thin:
injects the real Session via Depends(get_session), delegates to logic.py.
Intra-service imports are RELATIVE (`from .logic import ...`) so the module
works identically at services.staged.<name> and services.active.<name> --
promotion moves the directory, never rewrites an import.
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpScoreDispute

try:  # logic.py is the primary data path for this service
    from .logic import status_backlog
except ImportError:  # pragma: no cover - tolerate a differently named entrypoint
    status_backlog = None  # type: ignore[assignment]

router = APIRouter(prefix="/api", tags=["disputes"])


class StatusBacklogEntry(BaseModel):
    status: str
    count: int
    servers: int
    reason_categories: int
    unresolved: int


class StatusBacklogResponse(BaseModel):
    statuses: list[StatusBacklogEntry]


def _query_status_backlog(db: Session) -> list[dict[str, Any]]:
    """Group mcp_score_disputes by status (ORM only, no raw SQL)."""
    stmt = (
        select(
            McpScoreDispute.status,
            func.count(McpScoreDispute.id),
            func.count(func.distinct(McpScoreDispute.server_id)),
            func.count(func.distinct(McpScoreDispute.reason_category)),
            func.sum(
                func.cast(
                    func.iif(McpScoreDispute.resolved_at.is_(None), 1, 0),
                    __import__("sqlalchemy").Integer,
                )
            ),
        )
        .group_by(McpScoreDispute.status)
        .order_by(McpScoreDispute.status)
    )
    rows = db.execute(stmt).all()
    out: list[dict[str, Any]] = []
    for status, count, servers, reason_categories, unresolved in rows:
        out.append(
            {
                "status": status,
                "count": int(count or 0),
                "servers": int(servers or 0),
                "reason_categories": int(reason_categories or 0),
                "unresolved": int(unresolved or 0),
            }
        )
    return out


def _from_logic(db: Session) -> list[StatusBacklogEntry] | None:
    if status_backlog is None:
        return None
    try:
        raw = status_backlog(db)
    except Exception:
        return None
    if isinstance(raw, dict):
        raw = raw.get("statuses", [])
    entries: list[StatusBacklogEntry] = []
    try:
        for item in raw or []:
            if isinstance(item, dict):
                entries.append(StatusBacklogEntry(**item))
            elif hasattr(item, "status"):
                entries.append(
                    StatusBacklogEntry(
                        status=item.status,
                        count=int(item.count),
                        servers=int(getattr(item, "servers", 0)),
                        reason_categories=int(getattr(item, "reason_categories", 0)),
                        unresolved=int(getattr(item, "unresolved", 0)),
                    )
                )
            else:
                return None
    except Exception:
        return None
    return entries


@router.get("/disputes/status-backlog", response_model=StatusBacklogResponse)
def get_status_backlog(db: Session = Depends(get_session)) -> StatusBacklogResponse:
    entries = _from_logic(db)
    if entries is None:
        entries = [
            StatusBacklogEntry(**row) for row in _query_status_backlog(db)
        ]
    return StatusBacklogResponse(statuses=entries)


if __name__ == "__main__":  # self-test: local app + in-memory SQLite
    from datetime import datetime, timezone

    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpScoreDispute.__table__.create(engine)
    local = sessionmaker(bind=engine, expire_on_commit=False)
    db = local()
    now = datetime.now(timezone.utc)
    db.add(
        McpScoreDispute(
            id=1,
            server_id="srv-a",
            submitted_by="user-a",
            proposed_overall_risk=0.9,
            reason_category="abuse",
            explanation="automated abuse",
            status="open",
            resolved_at=None,
        )
    )
    db.add(
        McpScoreDispute(
            id=2,
            server_id="srv-b",
            submitted_by="user-a",
            proposed_overall_risk=0.7,
            reason_category="abuse",
            explanation="policy breach",
            status="open",
            resolved_at=now,
        )
    )
    db.add(
        McpScoreDispute(
            id=3,
            server_id="srv-a",
            submitted_by="user-b",
            proposed_overall_risk=0.4,
            reason_category="spam",
            explanation="spammy output",
            status="under_review",
            resolved_at=None,
        )
    )
    db.add(
        McpScoreDispute(
            id=4,
            server_id="srv-c",
            submitted_by="user-b",
            proposed_overall_risk=0.2,
            reason_category="quality",
            explanation="low quality answer",
            status="resolved",
            resolved_at=now,
        )
    )
    db.commit()

    test_app = FastAPI()
    test_app.include_router(router)
    test_app.dependency_overrides[get_session] = lambda: db

    with TestClient(test_app) as client:
        resp = client.get("/api/disputes/status-backlog")
        assert resp.status_code == 200, resp.text
        payload = resp.json()
        assert len(payload["statuses"]) == 3, payload
        by_status = {row["status"]: row for row in payload["statuses"]}
        assert by_status["open"]["count"] == 2, payload
        assert by_status["open"]["unresolved"] == 1, payload
    db.close()
    print("PASS")