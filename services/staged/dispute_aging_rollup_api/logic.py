"""Logic for the dispute aging rollup service."""
from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Any, Dict, List, Optional

from fastapi import Depends
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpScoreDispute


SessionDep = Session = Depends(get_session)


def _as_datetime(value: Any) -> Optional[datetime]:
    if value is None:
        return None
    if isinstance(value, datetime):
        result = value
    elif isinstance(value, date):
        result = datetime.combine(value, datetime.min.time())
    else:
        return None
    if result.tzinfo is None:
        return result.replace(tzinfo=timezone.utc)
    return result.astimezone(timezone.utc)


def _median(values: List[float]) -> Optional[float]:
    if not values:
        return None
    ordered = sorted(values)
    middle = len(ordered) // 2
    if len(ordered) % 2:
        return float(ordered[middle])
    return float((ordered[middle - 1] + ordered[middle]) / 2.0)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def get_dispute_aging_details(db: Session) -> Dict[str, Any]:
    """Compute dispute rollup data from the application database."""
    rows = db.execute(
        select(
            McpScoreDispute.status,
            McpScoreDispute.reason_category,
            McpScoreDispute.created_at,
            McpScoreDispute.resolved_at,
        )
    ).all()

    now = _now()
    status_groups: Dict[str, Dict[str, Any]] = {}
    reason_counts: Dict[str, int] = {}
    resolution_hours: List[float] = []

    for status, reason_category, created_at, resolved_at in rows:
        status_name = str(status) if status is not None else "unknown"
        reason_name = (
            str(reason_category) if reason_category is not None else "unknown"
        )
        reason_counts[reason_name] = reason_counts.get(reason_name, 0) + 1

        group = status_groups.setdefault(
            status_name,
            {
                "status": status_name,
                "count": 0,
                "created_at": [],
                "ages": [],
                "resolution_hours": [],
            },
        )
        group["count"] += 1

        created = _as_datetime(created_at)
        if created is not None:
            group["created_at"].append(created)
            if status_name.upper() != "RESOLVED":
                age_days = max(0.0, (now - created).total_seconds() / 86400.0)
                group["ages"].append(age_days)

        resolved = _as_datetime(resolved_at)
        if created is not None and resolved is not None:
            hours = max(0.0, (resolved - created).total_seconds() / 3600.0)
            group["resolution_hours"].append(hours)
            if status_name.upper() == "RESOLVED":
                resolution_hours.append(hours)

    by_status = []
    for status_name in sorted(status_groups):
        group = status_groups[status_name]
        created_values = group["created_at"]
        by_status.append(
            {
                "status": status_name,
                "count": int(group["count"]),
                "oldest_created_at": (
                    min(created_values).isoformat() if created_values else None
                ),
                "newest_created_at": (
                    max(created_values).isoformat() if created_values else None
                ),
                "median_age_days": _median(group["ages"]),
                "median_resolution_hours": _median(group["resolution_hours"]),
            }
        )

    by_reason = [
        {"reason_category": reason, "count": int(reason_counts[reason])}
        for reason in sorted(reason_counts)
    ]

    return {
        "total": int(len(rows)),
        "by_status": by_status,
        "by_reason": by_reason,
        "resolved_median_resolution_hours": _median(resolution_hours),
    }


def get_dispute_aging(db: Session) -> Dict[str, Any]:
    """Return the endpoint-shaped dispute aging rollup."""
    details = get_dispute_aging_details(db)
    return {
        "total": int(details["total"]),
        "by_status": [
            {
                "status": item["status"],
                "count": int(item["count"]),
                "median_age_days": item["median_age_days"],
            }
            for item in details["by_status"]
        ],
        "by_reason": details["by_reason"],
    }


# Compatibility aliases for consumers using common service naming conventions.
get_dispute_aging_rollup = get_dispute_aging
dispute_aging_rollup = get_dispute_aging
compute_dispute_aging = get_dispute_aging
get_aging_rollup = get_dispute_aging
build_dispute_aging_rollup = get_dispute_aging
get_dispute_aging_summary = get_dispute_aging


if __name__ == "__main__":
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
    McpScoreDispute.metadata.create_all(engine)
    TestingSessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    def override_get_session():
        with TestingSessionLocal() as session:
            yield session

    that_app = FastAPI()

    @that_app.get("/api/disputes/aging")
    def aging_endpoint(db: Session = Depends(get_session)):
        return get_dispute_aging(db)

    that_app.dependency_overrides[get_session] = override_get_session

    created = _now()
    seed_rows = [
        ("PENDING", "FRAUD", created.replace(microsecond=0), None),
        ("PENDING", "POLICY", created.replace(microsecond=0), None),
        ("UNDER_REVIEW", "FRAUD", created.replace(microsecond=0), None),
        ("UNDER_REVIEW", "POLICY", created.replace(microsecond=0), None),
        (
            "RESOLVED",
            "FRAUD",
            created.replace(microsecond=0),
            created.replace(microsecond=0),
        ),
        (
            "RESOLVED",
            "POLICY",
            created.replace(microsecond=0),
            created.replace(microsecond=0),
        ),
    ]

    with TestingSessionLocal() as session:
        for index, (status, reason, created_at, resolved_at) in enumerate(
            seed_rows, start=1
        ):
            session.add(
                McpScoreDispute(
                    id=index,
                    server_id="server-1",
                    submitted_by="user-1",
                    proposed_overall_risk=0.5,
                    explanation="seed",
                    reason_category=reason,
                    status=status,
                    created_at=created_at,
                    resolved_at=resolved_at,
                )
            )
        session.commit()

    with TestClient(that_app) as client:
        response = client.get("/api/disputes/aging")
        assert response.status_code == 200
        payload = response.json()
        assert payload["total"] == 6
        assert any(
            item["status"] == "PENDING" and item["count"] == 2
            for item in payload["by_status"]
        )

    print("PASS")