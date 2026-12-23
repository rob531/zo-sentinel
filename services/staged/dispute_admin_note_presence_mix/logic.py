"""logic.py -- the service's data/computation layer (one concern, one file).

Reads the authoritative dispute records through the application ORM and
computes administrative-note coverage grouped by dispute status.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Dict, List

from fastapi import Depends, FastAPI
from sqlalchemy import and_, case, create_engine, func, or_, select
from sqlalchemy.orm import Session, sessionmaker

from app.db import get_session
from app.models import McpScoreDispute


def admin_note_coverage(db: Session) -> List[Dict[str, object]]:
    """Return note-state counts and coverage percentages grouped by status."""
    admin_note = McpScoreDispute.admin_note
    trimmed_note = func.trim(admin_note)

    total = func.count(McpScoreDispute.id)
    note_missing = func.count(
        case((admin_note.is_(None), McpScoreDispute.id), else_=None)
    )
    note_empty = func.count(
        case(
            (
                and_(admin_note.is_not(None), trimmed_note == ""),
                McpScoreDispute.id,
            ),
            else_=None,
        )
    )
    note_present = func.count(
        case(
            (
                and_(admin_note.is_not(None), trimmed_note != ""),
                McpScoreDispute.id,
            ),
            else_=None,
        )
    )
    resolved_without_note = func.count(
        case(
            (
                and_(
                    McpScoreDispute.resolved_at.is_not(None),
                    or_(admin_note.is_(None), trimmed_note == ""),
                ),
                McpScoreDispute.id,
            ),
            else_=None,
        )
    )
    note_without_resolved = func.count(
        case(
            (
                and_(
                    admin_note.is_not(None),
                    McpScoreDispute.resolved_at.is_(None),
                ),
                McpScoreDispute.id,
            ),
            else_=None,
        )
    )

    rows = db.execute(
        select(
            McpScoreDispute.status,
            total.label("total"),
            note_missing.label("note_missing"),
            note_empty.label("note_empty"),
            note_present.label("note_present"),
            resolved_without_note.label("resolved_without_note"),
            note_without_resolved.label("note_without_resolved"),
        )
        .group_by(McpScoreDispute.status)
        .order_by(McpScoreDispute.status)
    ).all()

    statuses: List[Dict[str, object]] = []
    for row in rows:
        total_count = int(row.total or 0)
        present_count = int(row.note_present or 0)
        coverage_pct = (
            round((present_count / total_count) * 100, 2) if total_count else 0.0
        )
        statuses.append(
            {
                "status": row.status,
                "total": total_count,
                "note_missing": int(row.note_missing or 0),
                "note_empty": int(row.note_empty or 0),
                "note_present": present_count,
                "resolved_without_note": int(row.resolved_without_note or 0),
                "note_without_resolved": int(row.note_without_resolved or 0),
                "note_coverage_pct": coverage_pct,
            }
        )
    return statuses


def get_admin_note_coverage(db: Session) -> List[Dict[str, object]]:
    """Compatibility name for the grouped administrative-note report."""
    return admin_note_coverage(db)


def build_admin_note_coverage(db: Session) -> List[Dict[str, object]]:
    """Compatibility name for the grouped administrative-note report."""
    return admin_note_coverage(db)


def _self_test() -> None:
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
    )
    McpScoreDispute.__table__.create(engine)
    SessionLocal = sessionmaker(bind=engine)

    with SessionLocal() as session:
        session.add_all(
            [
                McpScoreDispute(
                    server_id=1,
                    status="OPEN",
                    admin_note=None,
                    explanation="Missing note",
                    proposed_overall_risk=0.8,
                    reason_category="access",
                    submitted_by=1,
                ),
                McpScoreDispute(
                    server_id=1,
                    status="OPEN",
                    admin_note="   ",
                    explanation="Empty note",
                    proposed_overall_risk=0.7,
                    reason_category="access",
                    submitted_by=1,
                ),
                McpScoreDispute(
                    server_id=1,
                    status="OPEN",
                    admin_note="Reviewed manually",
                    explanation="Substantive note",
                    proposed_overall_risk=0.6,
                    reason_category="access",
                    submitted_by=1,
                ),
                McpScoreDispute(
                    server_id=1,
                    status="RESOLVED",
                    admin_note=None,
                    explanation="Resolved without note",
                    proposed_overall_risk=0.9,
                    reason_category="integrity",
                    submitted_by=1,
                    resolved_at=datetime.now(timezone.utc),
                ),
            ]
        )
        session.commit()

        that_app = FastAPI()

        def override_get_session():
            with SessionLocal() as db:
                yield db

        that_app.dependency_overrides[get_session] = override_get_session

        @that_app.get("/api/disputes/admin-note-coverage")
        def coverage_endpoint(db: Session = Depends(get_session)):
            return {
                "generated_at": datetime.now(timezone.utc).isoformat(),
                "statuses": admin_note_coverage(db),
            }

        statuses = admin_note_coverage(session)
        by_status = {item["status"]: item for item in statuses}
        assert by_status["OPEN"]["total"] == 3
        assert by_status["OPEN"]["note_missing"] == 1
        assert by_status["OPEN"]["note_empty"] == 1
        assert by_status["OPEN"]["note_present"] == 1
        assert by_status["RESOLVED"]["total"] == 1
        assert by_status["RESOLVED"]["resolved_without_note"] == 1
        assert by_status["OPEN"]["note_coverage_pct"] == 33.33
        assert get_session in that_app.dependency_overrides

    print("PASS")


if __name__ == "__main__":
    _self_test()