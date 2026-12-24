"""Logic for the user signup cohort service."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Dict, List

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import User


router = APIRouter(prefix="/users", tags=["users"])


def _month_start(value: datetime) -> datetime:
    """Return the first day of the month containing value."""
    return value.replace(day=1, hour=0, minute=0, second=0, microsecond=0)


def _shift_month(value: datetime, offset: int) -> datetime:
    """Shift a month-start datetime by a number of calendar months."""
    month_number = value.year * 12 + value.month - 1 + offset
    year, month_index = divmod(month_number, 12)
    return datetime(year, month_index + 1, 1)


def _role_name(role: str | None) -> str:
    """Normalize a user role into the service's role categories."""
    normalized = (role or "").strip().lower()
    if normalized in {"admin", "member"}:
        return normalized
    return "other"


def signup_cohort(db: Session, months: int = 12) -> Dict:
    """Build signup cohorts for the most recent requested number of months."""
    months = max(1, min(int(months), 36))

    rows = db.execute(
        select(User.created_at, User.role, User.clerk_id)
    ).all()

    now = datetime.now(timezone.utc).replace(tzinfo=None)
    current_month = _month_start(now)
    cutoff = _shift_month(current_month, -(months - 1))

    role_counts: Dict[str, int] = {"admin": 0, "member": 0, "other": 0}
    cohort_users: Dict[str, List[Dict]] = {}

    for created_at, role, clerk_id in rows:
        normalized_role = _role_name(role)
        role_counts[normalized_role] += 1

        if created_at is None:
            continue
        if created_at.tzinfo is not None:
            created_at = created_at.astimezone(timezone.utc).replace(tzinfo=None)

        month = _month_start(created_at)
        if month < cutoff or month > current_month:
            continue

        month_key = month.strftime("%Y-%m")
        cohort_users.setdefault(month_key, []).append(
            {
                "role": normalized_role,
                "unprovisioned": clerk_id is None,
            }
        )

    cohorts = []
    for month_key in sorted(cohort_users):
        entries = cohort_users[month_key]
        by_role_counts: Dict[str, int] = {"admin": 0, "member": 0, "other": 0}
        for entry in entries:
            by_role_counts[entry["role"]] += 1

        by_role = [
            {"role": role, "count": count}
            for role, count in by_role_counts.items()
            if count
        ]
        cohorts.append(
            {
                "month": month_key,
                "count": len(entries),
                "by_role": by_role,
                "unprovisioned": sum(1 for entry in entries if entry["unprovisioned"]),
            }
        )

    return {
        "months": months,
        "total_users": len(rows),
        "cohorts": cohorts,
        "roles": [
            {"role": role, "count": count}
            for role, count in role_counts.items()
            if count
        ],
    }


@router.get("/signup-cohort")
def get_signup_cohort(
    months: int = Query(default=12, ge=1, le=36),
    db: Session = Depends(get_session),
) -> Dict:
    """Return monthly signup cohorts split by role."""
    return signup_cohort(db, months)


def _self_test() -> None:
    """Exercise the service against an isolated local SQLite database."""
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
    User.__table__.create(engine)
    SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    now = datetime.now(timezone.utc).replace(tzinfo=None)
    current_month = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    previous_month = _shift_month(current_month, -1)
    two_months_ago = _shift_month(current_month, -2)

    seeded = [
        (1, "admin", current_month, "clerk_1"),
        (2, "member", current_month, "clerk_2"),
        (3, "member", previous_month, None),
        (4, "admin", previous_month, "clerk_4"),
        (5, "member", two_months_ago, "clerk_5"),
    ]

    with SessionLocal() as session:
        for user_id, role, created_at, clerk_id in seeded:
            session.add(
                User(
                    id=user_id,
                    org_id=1,
                    email=f"user{user_id}@example.com",
                    password_hash="test-password-hash",
                    role=role,
                    created_at=created_at,
                    clerk_id=clerk_id,
                )
            )
        session.commit()

    application = FastAPI()
    application.include_router(router, prefix="/api")

    def override_get_session():
        with SessionLocal() as session:
            yield session

    application.dependency_overrides[get_session] = override_get_session

    with TestClient(application) as client:
        response = client.get("/api/users/signup-cohort?months=12")

    assert response.status_code == 200
    payload = response.json()
    assert payload["total_users"] == 5

    expected = {
        current_month.strftime("%Y-%m"): 2,
        previous_month.strftime("%Y-%m"): 2,
        two_months_ago.strftime("%Y-%m"): 1,
    }
    cohorts = payload["cohorts"]
    assert [cohort["month"] for cohort in cohorts] == sorted(expected)
    assert {cohort["month"]: cohort["count"] for cohort in cohorts} == expected
    assert sum(cohort["unprovisioned"] for cohort in cohorts) == 1

    print("PASS")


if __name__ == "__main__":
    _self_test()