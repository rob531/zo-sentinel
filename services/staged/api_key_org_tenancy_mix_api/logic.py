"""logic.py -- the service's data/computation layer for API-key tenancy mix."""

from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timezone
from typing import Any, Dict, List

from fastapi import Depends, FastAPI
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import get_session
from app.models import ApiKey, Org


def build_org_tenancy_mix(db: Session) -> Dict[str, Any]:
    """Summarise API-key tenancy using the real app ORM models."""
    org_rows = db.execute(
        select(Org.id, Org.name).order_by(Org.id)
    ).all()
    key_rows = db.execute(
        select(ApiKey.org_id, ApiKey.created_at).order_by(ApiKey.id)
    ).all()

    keys_by_org: Dict[int, List[datetime]] = defaultdict(list)
    for org_id, created_at in key_rows:
        keys_by_org[org_id].append(created_at)

    orgs_with_keys: List[Dict[str, Any]] = []
    orgs_without_keys: List[Dict[str, Any]] = []

    for org_id, org_name in org_rows:
        key_times = keys_by_org.get(org_id, [])
        if key_times:
            orgs_with_keys.append(
                {
                    "org_id": org_id,
                    "org_name": org_name,
                    "key_count": len(key_times),
                    "oldest_key_at": min(key_times),
                    "newest_key_at": max(key_times),
                }
            )
        else:
            orgs_without_keys.append({"org_id": org_id, "org_name": org_name})

    histogram: Dict[str, int] = {
        "0": 0,
        "1": 0,
        "2-3": 0,
        "4-10": 0,
        "11+": 0,
    }
    for org in orgs_with_keys:
        count = org["key_count"]
        if count == 1:
            bucket = "1"
        elif 2 <= count <= 3:
            bucket = "2-3"
        elif 4 <= count <= 10:
            bucket = "4-10"
        else:
            bucket = "11+"
        histogram[bucket] += 1

    histogram["0"] = len(orgs_without_keys)

    return {
        "org_count": len(org_rows),
        "key_count": len(key_rows),
        "orgs_with_keys": orgs_with_keys,
        "orgs_without_keys": orgs_without_keys,
        "keys_per_org_histogram": [
            {"bucket": bucket, "count": histogram[bucket]}
            for bucket in ("0", "1", "2-3", "4-10", "11+")
        ],
        "generated_at": datetime.now(timezone.utc),
    }


def get_org_tenancy_mix(db: Session = Depends(get_session)) -> Dict[str, Any]:
    """FastAPI dependency-facing entry point for the tenancy summary."""
    return build_org_tenancy_mix(db)


def org_tenancy_mix(db: Session = Depends(get_session)) -> Dict[str, Any]:
    """Compatibility entry point for callers using the service noun."""
    return build_org_tenancy_mix(db)


def _self_test() -> None:
    from fastapi.testclient import TestClient

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Org.__table__.create(engine)
    ApiKey.__table__.create(engine)
    session_factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    db = session_factory()
    db.add_all(
        [
            Org(id=1, name="Alpha", created_at=datetime.now(timezone.utc)),
            Org(id=2, name="Beta", created_at=datetime.now(timezone.utc)),
            Org(id=3, name="Gamma", created_at=datetime.now(timezone.utc)),
        ]
    )
    db.commit()
    db.add_all(
        [
            ApiKey(
                id=1,
                org_id=1,
                label="alpha-one",
                key_hash="hash-one",
                created_at=datetime.now(timezone.utc),
            ),
            ApiKey(
                id=2,
                org_id=1,
                label="alpha-two",
                key_hash="hash-two",
                created_at=datetime.now(timezone.utc),
            ),
            ApiKey(
                id=3,
                org_id=2,
                label="beta-one",
                key_hash="hash-three",
                created_at=datetime.now(timezone.utc),
            ),
        ]
    )
    db.commit()

    def override_get_session():
        yield db

    test_app = FastAPI()
    test_app.dependency_overrides[get_session] = override_get_session

    @test_app.get("/api/api-keys/org-tenancy-mix")
    def endpoint(db: Session = Depends(get_session)):
        return build_org_tenancy_mix(db)

    with TestClient(test_app) as client:
        response = client.get("/api/api-keys/org-tenancy-mix")
        assert response.status_code == 200
        payload = response.json()
        assert payload["key_count"] == 3
        assert len(payload["orgs_without_keys"]) == 1
        assert "key_hash" not in response.text

    db.close()
    engine.dispose()
    print("PASS")


if __name__ == "__main__":
    _self_test()