"""logic.py -- read-only signup activity computation over the real app database."""
from __future__ import annotations

from collections import Counter, defaultdict
from datetime import date, datetime, timezone
from typing import Dict, List, Optional

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker

from app.db import get_session
from app.models import ApiKey, Org, User


class UsersByRole(BaseModel):
    counts: Dict[str, int] = Field(default_factory=dict)


class OrgSignupActivity(BaseModel):
    org_id: int
    org_name: str
    created_at: Optional[datetime]
    user_count: int
    users_by_role: Dict[str, int]
    api_key_count: int
    first_user_created_at: Optional[datetime]
    last_user_created_at: Optional[datetime]
    days_since_last_user: Optional[int]


class SignupActivityResponse(BaseModel):
    orgs: List[OrgSignupActivity]
    series: List[Dict[str, object]]
    total_orgs: int
    total_users: int
    generated_at: datetime


router = APIRouter(prefix="/api", tags=["signup-activity"])


def _as_utc(value: Optional[datetime]) -> Optional[datetime]:
    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _month_key(value: Optional[datetime]) -> Optional[str]:
    value = _as_utc(value)
    return value.strftime("%Y-%m") if value is not None else None


def _monthly_series(
    org_created_at: List[datetime], user_created_at: List[datetime]
) -> List[Dict[str, object]]:
    orgs_by_month = Counter(
        month for month in (_month_key(value) for value in org_created_at) if month
    )
    users_by_month = Counter(
        month for month in (_month_key(value) for value in user_created_at) if month
    )

    months = sorted(set(orgs_by_month) | set(users_by_month))
    return [
        {
            "month": month,
            "orgs_created": int(orgs_by_month.get(month, 0)),
            "users_created": int(users_by_month.get(month, 0)),
        }
        for month in months
    ]


def signup_activity(db: Session) -> Dict[str, object]:
    """Return per-organisation signup activity and an all-organisation monthly series."""
    orgs = list(db.execute(select(Org)).scalars().all())
    users = list(db.execute(select(User)).scalars().all())
    api_key_org_ids = list(db.execute(select(ApiKey.org_id)).scalars().all())

    users_by_org: Dict[int, List[User]] = defaultdict(list)
    for user in users:
        users_by_org[user.org_id].append(user)

    key_counts = Counter(
        org_id for org_id in api_key_org_ids if org_id is not None
    )
    now = datetime.now(timezone.utc)

    org_activity: List[Dict[str, object]] = []
    for org in orgs:
        org_users = users_by_org.get(org.id, [])
        role_counts = Counter(
            str(user.role) if user.role is not None else "unknown"
            for user in org_users
        )
        user_times = sorted(
            (_as_utc(user.created_at) for user in org_users),
            key=lambda value: value is not None,
        )
        user_times = [value for value in user_times if value is not None]
        first_user = user_times[0] if user_times else None
        last_user = user_times[-1] if user_times else None
        days_since_last_user = (
            (now.date() - last_user.date()).days if last_user is not None else None
        )

        org_activity.append(
            {
                "org_id": int(org.id),
                "org_name": str(org.name),
                "created_at": _as_utc(org.created_at),
                "user_count": len(org_users),
                "users_by_role": dict(role_counts),
                "api_key_count": int(key_counts.get(org.id, 0)),
                "first_user_created_at": first_user,
                "last_user_created_at": last_user,
                "days_since_last_user": days_since_last_user,
            }
        )

    org_activity.sort(key=lambda item: (item["org_name"], item["org_id"]))
    series = _monthly_series(
        [org.created_at for org in orgs],
        [user.created_at for user in users],
    )

    return {
        "orgs": org_activity,
        "series": series,
        "total_orgs": len(orgs),
        "total_users": len(users),
        "generated_at": now,
    }


@router.get(
    "/orgs/signup-activity",
    response_model=SignupActivityResponse,
)
def get_signup_activity(db: Session = Depends(get_session)) -> Dict[str, object]:
    """Expose read-only tenant and user adoption activity."""
    return signup_activity(db)


def _self_test() -> None:
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy.pool import StaticPool

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Org.__table__.create(engine)
    User.__table__.create(engine)
    ApiKey.__table__.create(engine)
    TestingSession = sessionmaker(bind=engine)

    session = TestingSession()
    try:
        first_org = Org(id=1, name="Acme", created_at=datetime(2026, 11, 1, tzinfo=timezone.utc))
        second_org = Org(id=2, name="Beta", created_at=datetime(2026, 12, 2, tzinfo=timezone.utc))
        session.add_all([first_org, second_org])
        session.flush()
        session.add_all(
            [
                User(
                    id=1,
                    email="one@example.test",
                    password_hash="hash-1",
                    org_id=1,
                    role="admin",
                    created_at=datetime(2026, 11, 3, tzinfo=timezone.utc),
                ),
                User(
                    id=2,
                    email="two@example.test",
                    password_hash="hash-2",
                    org_id=1,
                    role="member",
                    created_at=datetime(2026, 11, 20, tzinfo=timezone.utc),
                ),
                User(
                    id=3,
                    email="three@example.test",
                    password_hash="hash-3",
                    org_id=2,
                    role="admin",
                    created_at=datetime(2026, 12, 4, tzinfo=timezone.utc),
                ),
                User(
                    id=4,
                    email="four@example.test",
                    password_hash="hash-4",
                    org_id=2,
                    role="member",
                    created_at=datetime(2026, 12, 12, tzinfo=timezone.utc),
                ),
            ]
        )
        session.commit()
    finally:
        session.close()

    application = FastAPI()
    application.include_router(router)
    application.dependency_overrides[get_session] = lambda: TestingSession()

    with TestClient(application) as client:
        response = client.get("/api/orgs/signup-activity")
        assert response.status_code == 200
        payload = response.json()
        assert payload["total_users"] == 4
        assert payload["total_orgs"] == 2
        for org in payload["orgs"]:
            assert sum(org["users_by_role"].values()) == org["user_count"]
        months = {item["month"] for item in payload["series"]}
        assert {"2026-11", "2026-12"}.issubset(months)
        response_text = response.text
        for email in (
            "one@example.test",
            "two@example.test",
            "three@example.test",
            "four@example.test",
        ):
            assert email not in response_text

    print("PASS")


if __name__ == "__main__":
    _self_test()