"""HTTP surface for the user-created-at age API."""
from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from datetime import datetime
from typing import Any

from fastapi import APIRouter, Depends
from fastapi.testclient import TestClient
from pydantic import BaseModel
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.db import get_session
from app.models import Org, User

try:
    from .logic import get_created_at_age_data as _get_created_at_age_data
except ImportError:
    try:
        from .logic import get_user_created_at_age as _get_created_at_age_data
    except ImportError:
        try:
            from .logic import user_created_at_age as _get_created_at_age_data
        except ImportError:
            from .logic import created_at_age_histogram as _get_created_at_age_data

router = APIRouter(prefix="/api/users", tags=["users"])


class AgeBand(BaseModel):
    band: str
    count: int


class RoleCount(BaseModel):
    role: str
    count: int


class UserCreatedAtAgeResponse(BaseModel):
    total_users: int
    age_bands: list[AgeBand]
    orphan_users: int
    roles: list[RoleCount]


def _as_count_items(value: Any) -> list[dict[str, Any]]:
    if value is None:
        return []
    if isinstance(value, Mapping):
        return [{"band": str(key), "count": int(count)} for key, count in value.items()]
    if isinstance(value, Sequence) and not isinstance(value, (str, bytes)):
        items: list[dict[str, Any]] = []
        for item in value:
            if isinstance(item, Mapping):
                label = item.get("band", item.get("role", item.get("label", "")))
                count = item.get("count", 0)
                items.append({"band": str(label), "count": int(count)})
            elif isinstance(item, (tuple, list)) and len(item) == 2:
                items.append({"band": str(item[0]), "count": int(item[1])})
        return items
    return []


def _normalize_result(result: Any) -> dict[str, Any]:
    if isinstance(result, Mapping):
        data = dict(result)
        age_bands = data.get("age_bands", data.get("age_histogram", data.get("histogram")))
        roles = data.get("roles", data.get("role_counts"))
        orphan_users = data.get("orphan_users", data.get("orphan_count", 0))
        total_users = data.get("total_users")
    elif isinstance(result, (tuple, list)):
        if len(result) == 4:
            total_users, age_bands, orphan_users, roles = result
        elif len(result) == 3:
            total_users = None
            age_bands, orphan_users, roles = result
        else:
            raise ValueError("Unexpected logic result")
    else:
        total_users = getattr(result, "total_users", None)
        age_bands = getattr(result, "age_bands", getattr(result, "histogram", []))
        orphan_users = getattr(result, "orphan_users", 0)
        roles = getattr(result, "roles", [])

    age_items = _as_count_items(age_bands)
    role_items = _as_count_items(roles)
    if age_items and "band" not in age_items[0]:
        age_items = [
            {"band": item.get("label", ""), "count": item.get("count", 0)}
            for item in age_items
        ]
    if role_items and "role" not in role_items[0]:
        role_items = [
            {"role": item.get("label", ""), "count": item.get("count", 0)}
            for item in role_items
        ]

    if total_users is None:
        total_users = sum(item["count"] for item in age_items)

    return {
        "total_users": int(total_users),
        "age_bands": age_items,
        "orphan_users": int(orphan_users),
        "roles": role_items,
    }


@router.get("/created-age", response_model=UserCreatedAtAgeResponse)
def get_users_created_age(
    db: Session = Depends(get_session),
) -> UserCreatedAtAgeResponse:
    data = _normalize_result(_get_created_at_age_data(db))
    return UserCreatedAtAgeResponse(**data)


if __name__ == "__main__":
    from fastapi import FastAPI
    from sqlalchemy.orm import sessionmaker

    test_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Org.__table__.create(test_engine)
    User.__table__.create(test_engine)
    TestSession = sessionmaker(bind=test_engine, autoflush=False, autocommit=False)

    def override_get_session():
        with TestSession() as session:
            yield session

    test_app = FastAPI()
    test_app.include_router(router)
    test_app.dependency_overrides[get_session] = override_get_session

    with TestSession() as session:
        session.add(Org(id=100, name="Test Org"))
        session.flush()
        session.add_all(
            [
                User(
                    id=1,
                    email="age-0@example.com",
                    org_id=100,
                    password_hash="test",
                    role="member",
                    created_at=datetime(2024, 1, 31),
                ),
                User(
                    id=2,
                    email="age-7@example.com",
                    org_id=100,
                    password_hash="test",
                    role="member",
                    created_at=datetime(2024, 1, 24),
                ),
                User(
                    id=3,
                    email="age-30@example.com",
                    org_id=100,
                    password_hash="test",
                    role="admin",
                    created_at=datetime(2024, 1, 1),
                ),
                User(
                    id=4,
                    email="age-60@example.com",
                    org_id=999999,
                    password_hash="test",
                    role="member",
                    created_at=datetime(2023, 12, 2),
                ),
                User(
                    id=5,
                    email="age-122@example.com",
                    org_id=100,
                    password_hash="test",
                    role="viewer",
                    created_at=datetime(2023, 9, 30),
                ),
            ]
        )
        session.commit()

    with TestClient(test_app) as client:
        response = client.get("/api/users/created-age")
        assert response.status_code == 200, response.text
        payload = response.json()
        assert payload["total_users"] == 5, payload
        assert payload["orphan_users"] == 1, payload
        assert sum(item["count"] for item in payload["age_bands"]) == 5, payload

    print("PASS")