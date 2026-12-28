"""logic.py -- the service's data/computation layer (one concern, one file).

Uses the real application database session and the real dispute model. The
router can therefore remain thin while this module owns the aggregation rules.
"""
from __future__ import annotations

from collections import defaultdict
from datetime import datetime
from typing import Any, Dict, Iterable, List, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpScoreDispute


def _has_text(value: Any) -> bool:
    """Return whether a text field contains meaningful, non-whitespace text."""
    return value is not None and str(value).strip() != ""


def _resolution_hours(created_at: Any, resolved_at: Any) -> Optional[float]:
    """Return the elapsed resolution time in hours, or None if unavailable."""
    if created_at is None or resolved_at is None:
        return None
    if not isinstance(created_at, datetime) or not isinstance(resolved_at, datetime):
        return None
    return (resolved_at - created_at).total_seconds() / 3600.0


def get_resolution_hygiene(db: Session) -> Dict[str, Any]:
    """Compute resolution hygiene grouped by dispute status."""
    rows = db.execute(
        select(
            McpScoreDispute.status,
            McpScoreDispute.admin_note,
            McpScoreDispute.public_reason,
            McpScoreDispute.explanation,
            McpScoreDispute.created_at,
            McpScoreDispute.resolved_at,
        )
    ).all()

    grouped: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for status, admin_note, public_reason, explanation, created_at, resolved_at in rows:
        status_key = "unknown" if status is None else str(status)
        grouped[status_key].append(
            {
                "admin_note": admin_note,
                "public_reason": public_reason,
                "explanation": explanation,
                "created_at": created_at,
                "resolved_at": resolved_at,
            }
        )

    statuses: List[Dict[str, Any]] = []
    for status, disputes in grouped.items():
        resolution_hours = [
            hours
            for dispute in disputes
            if (hours := _resolution_hours(
                dispute["created_at"], dispute["resolved_at"]
            )) is not None
        ]
        mean_resolution_hours = (
            round(sum(resolution_hours) / len(resolution_hours), 2)
            if resolution_hours
            else None
        )
        statuses.append(
            {
                "status": status,
                "count": len(disputes),
                "with_admin_note": sum(
                    1 for dispute in disputes if _has_text(dispute["admin_note"])
                ),
                "with_public_reason": sum(
                    1 for dispute in disputes if _has_text(dispute["public_reason"])
                ),
                "with_explanation": sum(
                    1 for dispute in disputes if _has_text(dispute["explanation"])
                ),
                "resolved": sum(
                    1 for dispute in disputes if dispute["resolved_at"] is not None
                ),
                "mean_resolution_hours": mean_resolution_hours,
            }
        )

    statuses.sort(key=lambda item: (-item["count"], item["status"]))
    return {
        "total_disputes": sum(item["count"] for item in statuses),
        "statuses": statuses,
    }


def resolution_hygiene(db: Session) -> Dict[str, Any]:
    """Alias for :func:`get_resolution_hygiene`."""
    return get_resolution_hygiene(db)


def get_dispute_resolution_hygiene(db: Session) -> Dict[str, Any]:
    """Alias for :func:`get_resolution_hygiene`."""
    return get_resolution_hygiene(db)


if __name__ == "__main__":
    from datetime import timedelta

    from fastapi import FastAPI, Depends
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpScoreDispute.__table__.create(bind=engine)
    TestingSession = sessionmaker(bind=engine)
    test_db = TestingSession()

    created = datetime(2025, 1, 1, 12, 0, 0)
    test_db.add_all(
        [
            McpScoreDispute(
                id=1,
                server_id=1,
                submitted_by=1,
                proposed_overall_risk=0.8,
                proposed_axes={},
                reason_category="uncertainty",
                explanation="Needs review",
                status="OPEN",
                created_at=created,
            ),
            McpScoreDispute(
                id=2,
                server_id=1,
                submitted_by=1,
                proposed_overall_risk=0.7,
                proposed_axes={},
                reason_category="false_positive",
                explanation="Resolved",
                status="RESOLVED",
                admin_note="Internal note",
                public_reason="Public explanation",
                created_at=created,
                resolved_at=created + timedelta(hours=3),
            ),
            McpScoreDispute(
                id=3,
                server_id=1,
                submitted_by=1,
                proposed_overall_risk=0.6,
                proposed_axes={},
                reason_category="false_positive",
                explanation="Resolved without an admin note",
                status="RESOLVED",
                created_at=created,
                resolved_at=created + timedelta(hours=1),
            ),
        ]
    )
    test_db.commit()

    that_app = FastAPI()

    @that_app.get("/api/disputes/resolution-notes")
    def read_resolution_notes(db: Session = Depends(get_session)):
        return get_resolution_hygiene(db)

    def override_get_session():
        yield test_db

    that_app.dependency_overrides[get_session] = override_get_session
    response = TestClient(that_app).get("/api/disputes/resolution-notes")
    assert response.status_code == 200
    payload = response.json()
    assert payload["total_disputes"] == 3
    resolved = next(row for row in payload["statuses"] if row["status"] == "RESOLVED")
    assert resolved["count"] == 2
    assert resolved["with_admin_note"] == 1
    assert resolved["mean_resolution_hours"] is not None
    print("PASS")