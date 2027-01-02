"""Read-only organisation API-key inventory over the real application models."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Dict, List, Optional

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import ApiKey, Org


class OrgKeyInventoryItem(BaseModel):
    org_id: str
    org_name: Optional[str]
    key_count: int
    oldest_key_age_days: int
    newest_key_age_days: int


class OrgWithoutKeysItem(BaseModel):
    org_id: str
    org_name: Optional[str]


class OrgKeyInventoryResponse(BaseModel):
    orgs: List[OrgKeyInventoryItem]
    orgs_with_zero_keys: List[OrgWithoutKeysItem]
    total_keys: int


def _age_days(created_at: datetime, now: datetime) -> int:
    if created_at.tzinfo is None:
        created_at = created_at.replace(tzinfo=timezone.utc)
    else:
        created_at = created_at.astimezone(timezone.utc)

    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    else:
        now = now.astimezone(timezone.utc)

    return max(0, (now - created_at).days)


def get_org_key_inventory(db: Session) -> Dict[str, object]:
    """Return key counts and key ages by organisation without reading key hashes."""
    now = datetime.now(timezone.utc)

    inventory_rows = db.execute(
        select(
            ApiKey.org_id,
            Org.id,
            Org.name,
            func.count(ApiKey.id),
            func.min(ApiKey.created_at),
            func.max(ApiKey.created_at),
        )
        .select_from(ApiKey)
        .outerjoin(Org, Org.id == ApiKey.org_id)
        .group_by(ApiKey.org_id, Org.id, Org.name)
    ).all()

    orgs = []
    total_keys = 0
    for org_id, org_row_id, org_name, key_count, oldest, newest in inventory_rows:
        count = int(key_count)
        total_keys += count
        orgs.append(
            {
                "org_id": str(org_id),
                "org_name": org_name,
                "key_count": count,
                "oldest_key_age_days": _age_days(oldest, now),
                "newest_key_age_days": _age_days(newest, now),
            }
        )
    orgs.sort(key=lambda item: item["org_id"])

    zero_key_rows = db.execute(
        select(Org.id, Org.name)
        .select_from(Org)
        .outerjoin(ApiKey, ApiKey.org_id == Org.id)
        .group_by(Org.id, Org.name)
        .having(func.count(ApiKey.id) == 0)
        .order_by(Org.id)
    ).all()

    orgs_with_zero_keys = [
        {"org_id": str(org_id), "org_name": org_name}
        for org_id, org_name in zero_key_rows
    ]

    return {
        "orgs": orgs,
        "orgs_with_zero_keys": orgs_with_zero_keys,
        "total_keys": total_keys,
    }


router = APIRouter(prefix="/api")


@router.get(
    "/api-keys/org-inventory",
    response_model=OrgKeyInventoryResponse,
)
def org_key_inventory(db: Session = Depends(get_session)) -> Dict[str, object]:
    return get_org_key_inventory(db)


if __name__ == "__main__":
    from datetime import timedelta
    from uuid import UUID

    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool
    from sqlalchemy.types import Uuid

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Org.metadata.create_all(
        engine,
        tables=[Org.__table__, ApiKey.__table__],
    )
    SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    def coerce_id(column, value):
        if isinstance(column.type, Uuid):
            return UUID(value)
        return value

    now = datetime.now(timezone.utc)
    with SessionLocal() as session:
        session.add(
            Org(
                id=coerce_id(Org.__table__.c.id, "org-1"),
                name="Organisation One",
            )
        )
        session.add(
            Org(
                id=coerce_id(Org.__table__.c.id, "org-2"),
                name="Organisation Two",
            )
        )
        session.add(
            ApiKey(
                id=coerce_id(ApiKey.__table__.c.id, "key-1"),
                org_id=coerce_id(ApiKey.__table__.c.org_id, "org-1"),
                label="first",
                key_hash="test-only-secret-1",
                created_at=now - timedelta(days=120),
            )
        )
        session.add(
            ApiKey(
                id=coerce_id(ApiKey.__table__.c.id, "key-2"),
                org_id=coerce_id(ApiKey.__table__.c.org_id, "org-1"),
                label="second",
                key_hash="test-only-secret-2",
                created_at=now - timedelta(days=2),
            )
        )
        session.add(
            ApiKey(
                id=coerce_id(ApiKey.__table__.c.id, "orphan-key"),
                org_id=coerce_id(ApiKey.__table__.c.org_id, "orphan-org"),
                label="orphan",
                key_hash="test-only-secret-3",
                created_at=now - timedelta(days=1),
            )
        )
        session.commit()

    def override_get_session():
        with SessionLocal() as session:
            yield session

    that_app = FastAPI()
    that_app.include_router(router)
    that_app.dependency_overrides[get_session] = override_get_session

    with TestClient(that_app) as client:
        response = client.get("/api/api-keys/org-inventory")
        assert response.status_code == 200
        body = response.json()

        first_org = next(item for item in body["orgs"] if item["org_id"] == "org-1")
        assert first_org["key_count"] == 2

        zero_org = next(
            item
            for item in body["orgs_with_zero_keys"]
            if item["org_id"] == "org-2"
        )
        assert zero_org["org_name"] == "Organisation Two"

        orphan = next(item for item in body["orgs"] if item["org_id"] == "orphan-org")
        assert orphan["org_name"] is None
        assert orphan["key_count"] == 1
        assert body["total_keys"] == 3
        assert "key_hash" not in response.text

    print("PASS")