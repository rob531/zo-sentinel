"""logic.py -- the service's data/computation layer (one concern, one file).

Mirrors the exemplar doctrine: import the REAL data layer (app.db/app.models),
never an inline/stub/SQLite-dict model. Pure functions over a Session so the
router stays thin and the contract can exercise this directly.
"""
from __future__ import annotations

from datetime import date, datetime
from typing import Any, Dict, Iterable, List, Optional, Set

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import Org, User


def _month(created_at: Any) -> str:
    """Return an ISO month key from a model created_at value."""
    if created_at is None:
        return "unknown"
    if isinstance(created_at, (datetime, date)):
        return created_at.isoformat()[:7]
    return str(created_at)[:7]


def _sorted_role_counts(users: Iterable[Any]) -> List[Dict[str, Any]]:
    counts: Dict[str, int] = {}
    for user in users:
        role = getattr(user, "role", None) or "unknown"
        counts[role] = counts.get(role, 0) + 1
    return [
        {"role": role, "count": count}
        for role, count in sorted(counts.items(), key=lambda item: (-item[1], item[0]))
    ]


def compute_signup_timeline(db: Session) -> Dict[str, Any]:
    """Compute organization and user signup metrics from the real app tables."""
    org_rows = db.execute(
        select(Org.id, Org.created_at)
    ).all()
    user_rows = db.execute(
        select(User.id, User.org_id, User.role, User.created_at)
    ).all()

    org_ids: Set[Any] = set()
    org_months: Dict[str, int] = {}
    for org_id, created_at in org_rows:
        org_ids.add(org_id)
        month = _month(created_at)
        org_months[month] = org_months.get(month, 0) + 1

    user_months: Dict[str, int] = {}
    orgs_with_users: Set[Any] = set()
    role_counts: Dict[str, int] = {}
    users_missing_org = 0

    for user_id, org_id, role, created_at in user_rows:
        month = _month(created_at)
        user_months[month] = user_months.get(month, 0) + 1

        if org_id not in org_ids:
            users_missing_org += 1
        else:
            orgs_with_users.add(org_id)

        role_name = role or "unknown"
        role_counts[role_name] = role_counts.get(role_name, 0) + 1

    months = []
    for month in sorted(set(org_months) | set(user_months)):
        months.append(
            {
                "month": month,
                "orgs": org_months.get(month, 0),
                "users": user_months.get(month, 0),
            }
        )

    top_role_counts = [
        {"role": role, "count": count}
        for role, count in sorted(
            role_counts.items(), key=lambda item: (-item[1], item[0])
        )
    ]

    return {
        "months": months,
        "total_orgs": len(org_rows),
        "total_users": len(user_rows),
        "orgs_without_users": len(org_ids - orgs_with_users),
        "top_role_counts": top_role_counts,
        "users_missing_org": users_missing_org,
    }


def get_signup_timeline(db: Session) -> Dict[str, Any]:
    """Return the organization signup timeline."""
    return compute_signup_timeline(db)


def signup_timeline(db: Session) -> Dict[str, Any]:
    """Return the organization signup timeline."""
    return compute_signup_timeline(db)


def get_org_signup_timeline(db: Session) -> Dict[str, Any]:
    """Return the organization signup timeline."""
    return compute_signup_timeline(db)


def _self_test() -> None:
    from fastapi import Depends, FastAPI
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Org.metadata.create_all(engine)
    TestingSessionLocal = sessionmaker(bind=engine, autocommit=False, autoflush=False)

    def override_get_session():
        with TestingSessionLocal() as session:
            yield session

    that_app = FastAPI()
    that_app.dependency_overrides[get_session] = override_get_session

    @that_app.get("/api/orgs/signup-timeline")
    def signup_timeline_endpoint(db: Session = Depends(get_session)):
        return compute_signup_timeline(db)

    with TestingSessionLocal() as session:
        session.add_all(
            [
                Org(id=1, name="January Org", created_at=datetime(2024, 1, 15)),
                Org(id=2, name="February Org", created_at=datetime(2024, 2, 20)),
                User(
                    id=1,
                    email="one@example.com",
                    password_hash="not-returned",
                    org_id=1,
                    role="admin",
                    created_at=datetime(2024, 1, 16),
                ),
                User(
                    id=2,
                    email="two@example.com",
                    password_hash="not-returned",
                    org_id=1,
                    role="member",
                    created_at=datetime(2024, 2, 18),
                ),
                User(
                    id=3,
                    email="unknown@example.com",
                    password_hash="not-returned",
                    org_id=999,
                    role="member",
                    created_at=datetime(2024, 2, 19),
                ),
            ]
        )
        session.commit()

        result = compute_signup_timeline(session)
        assert result["total_orgs"] == 2
        assert result["total_users"] == 3
        assert result["users_missing_org"] == 1
        assert result["orgs_without_users"] == 1
        assert isinstance(result["months"], list)
        assert all(
            isinstance(month, dict)
            and set(month) == {"month", "orgs", "users"}
            for month in result["months"]
        )

    print("PASS")


if __name__ == "__main__":
    _self_test()