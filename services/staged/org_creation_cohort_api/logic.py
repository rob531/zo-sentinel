"""logic.py -- organization creation cohort data and computation layer."""

from __future__ import annotations

from collections import Counter
from datetime import date, datetime, timezone
from typing import Any, Dict, Iterable, List

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import Org, User


def _month(value: Any) -> str:
    """Return the YYYY-MM representation of a date or datetime value."""
    if isinstance(value, (datetime, date)):
        return value.strftime("%Y-%m")
    if isinstance(value, str):
        return value[:7]
    return "unknown"


def get_org_creation_cohort(db: Session) -> Dict[str, Any]:
    """Build the organization creation cohort distribution and user counts."""
    org_rows = db.execute(
        select(Org.id, Org.name, Org.created_at).order_by(Org.id)
    ).all()
    user_rows = db.execute(
        select(User.id, User.org_id, User.created_at)
    ).all()

    user_counts = Counter(int(user.org_id) for user in user_rows if user.org_id is not None)
    cohort_counts = Counter(_month(org.created_at) for org in org_rows)

    cohorts: List[Dict[str, Any]] = [
        {"month": month, "org_count": int(cohort_counts[month])}
        for month in sorted(cohort_counts)
    ]
    orgs: List[Dict[str, Any]] = [
        {
            "org_id": int(org.id),
            "name": org.name,
            "created_at": org.created_at,
            "user_count": int(user_counts.get(int(org.id), 0)),
        }
        for org in org_rows
    ]

    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "total_orgs": len(orgs),
        "cohorts": cohorts,
        "orgs": orgs,
    }


def get_creation_cohort(db: Session) -> Dict[str, Any]:
    """Compatibility alias for the creation cohort computation."""
    return get_org_creation_cohort(db)


def get_org_creation_cohort_distribution(db: Session) -> Dict[str, Any]:
    """Compatibility alias for the creation cohort computation."""
    return get_org_creation_cohort(db)


if __name__ == "__main__":
    from fastapi import Depends, FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Org.metadata.create_all(engine)
    User.metadata.create_all(engine)
    SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    with SessionLocal() as session:
        session.add_all(
            [
                Org(id=1, name="Acme", created_at=datetime(2025, 1, 15)),
                Org(id=2, name="Beta", created_at=datetime(2025, 2, 10)),
                Org(id=3, name="Gamma", created_at=datetime(2025, 2, 20)),
            ]
        )
        session.add_all(
            [
                User(
                    id=1,
                    org_id=1,
                    email="one@example.test",
                    password_hash="test",
                    created_at=datetime(2025, 3, 1),
                ),
                User(
                    id=2,
                    org_id=1,
                    email="two@example.test",
                    password_hash="test",
                    created_at=datetime(2025, 3, 2),
                ),
                User(
                    id=3,
                    org_id=1,
                    email="three@example.test",
                    password_hash="test",
                    created_at=datetime(2025, 3, 3),
                ),
                User(
                    id=4,
                    org_id=2,
                    email="four@example.test",
                    password_hash="test",
                    created_at=datetime(2025, 3, 4),
                ),
            ]
        )
        session.commit()

    def override_get_session():
        with SessionLocal() as session:
            yield session

    that_app = FastAPI()

    @that_app.get("/api/orgs/creation-cohort")
    def creation_cohort(db: Session = Depends(get_session)):
        return get_org_creation_cohort(db)

    that_app.dependency_overrides[get_session] = override_get_session

    with TestClient(that_app) as client:
        response = client.get("/api/orgs/creation-cohort")
        assert response.status_code == 200
        payload = response.json()
        assert payload["total_orgs"] == 3
        assert sum(item["org_count"] for item in payload["cohorts"]) == 3
        assert next(item for item in payload["orgs"] if item["org_id"] == 1)[
            "user_count"
        ] == 3

    print("PASS")