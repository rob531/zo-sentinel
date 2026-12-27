"""HTTP surface for the organization directory service."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends, FastAPI
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import Org, User

from .logic import get_org_directory

router = APIRouter(prefix="/api", tags=["orgs"])


class OrgDirectoryItem(BaseModel):
    org_id: int
    name: str
    created_at: datetime
    member_count: int
    role_counts: dict[str, int]
    newest_member_at: datetime | None


class OrgDirectoryResponse(BaseModel):
    orgs: list[OrgDirectoryItem]
    total_orgs: int


@router.get("/orgs/directory", response_model=OrgDirectoryResponse)
def org_directory(db: Session = Depends(get_session)) -> OrgDirectoryResponse:
    result: Any = get_org_directory(db)
    if isinstance(result, dict):
        orgs = result.get("orgs", [])
    else:
        orgs = result
    return OrgDirectoryResponse(
        orgs=[OrgDirectoryItem.model_validate(org) for org in orgs],
        total_orgs=len(orgs),
    )


def _self_test() -> None:
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    test_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Org.__table__.create(test_engine)
    User.__table__.create(test_engine)
    TestSession = sessionmaker(bind=test_engine, expire_on_commit=False)

    base_time = datetime(2025, 1, 1, tzinfo=timezone.utc)
    with TestSession() as db:
        db.add_all(
            [
                Org(id=1, name="Acme", created_at=base_time),
                Org(id=2, name="Beta", created_at=base_time),
                Org(id=3, name="Gamma", created_at=base_time),
                User(
                    id=1,
                    org_id=1,
                    email="one@example.test",
                    password_hash="hash-1",
                    role="admin",
                    created_at=base_time,
                ),
                User(
                    id=2,
                    org_id=1,
                    email="two@example.test",
                    password_hash="hash-2",
                    role="admin",
                    created_at=base_time,
                ),
                User(
                    id=3,
                    org_id=1,
                    email="three@example.test",
                    password_hash="hash-3",
                    role="member",
                    created_at=base_time,
                ),
                User(
                    id=4,
                    org_id=2,
                    email="four@example.test",
                    password_hash="hash-4",
                    role="admin",
                    created_at=base_time,
                ),
                User(
                    id=5,
                    org_id=3,
                    email="five@example.test",
                    password_hash="hash-5",
                    role="viewer",
                    created_at=base_time,
                ),
            ]
        )
        db.commit()

        that_app = FastAPI()
        that_app.include_router(router)
        that_app.dependency_overrides[get_session] = lambda: db

        response = TestClient(that_app).get("/api/orgs/directory")
        assert response.status_code == 200
        payload = response.json()
        assert payload["total_orgs"] == 3
        assert [org["member_count"] for org in payload["orgs"]] == [3, 1, 1]
        assert payload["orgs"][0]["role_counts"]["admin"] == 2
        assert payload["orgs"][0]["role_counts"]["member"] == 1

    test_engine.dispose()
    print("PASS")


if __name__ == "__main__":
    _self_test()