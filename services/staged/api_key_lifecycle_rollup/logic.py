"""Logic for API key lifecycle rollups over the real application models."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import ApiKey


AGE_BANDS = ("0-30d", "31-90d", "91-180d", "180d+")


def _utc_datetime(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _age_band(created_at: datetime, now: datetime) -> str:
    age_days = max(0, (now - _utc_datetime(created_at)).days)
    if age_days <= 30:
        return "0-30d"
    if age_days <= 90:
        return "31-90d"
    if age_days <= 180:
        return "91-180d"
    return "180d+"


def api_key_lifecycle_rollup(db: Session) -> Dict[str, Any]:
    """Return key counts, age bands, and duplicate-hash groups by organisation."""
    api_keys = list(db.execute(select(ApiKey)).scalars().all())
    now = datetime.now(timezone.utc)

    by_org: Dict[Any, list[ApiKey]] = {}
    for api_key in api_keys:
        by_org.setdefault(api_key.org_id, []).append(api_key)

    orgs: list[Dict[str, Any]] = []
    for org_id in sorted(by_org, key=lambda value: str(value)):
        keys = by_org[org_id]
        age_bands = {band: 0 for band in AGE_BANDS}
        hash_counts: Dict[Any, int] = {}

        for api_key in keys:
            age_bands[_age_band(api_key.created_at, now)] += 1
            hash_counts[api_key.key_hash] = hash_counts.get(api_key.key_hash, 0) + 1

        orgs.append(
            {
                "org_id": org_id,
                "keys": len(keys),
                "age_bands": age_bands,
                "duplicate_hash_groups": sum(
                    count > 1 for count in hash_counts.values()
                ),
            }
        )

    oldest_created_at = (
        _utc_datetime(min((key.created_at for key in api_keys), key=_utc_datetime))
        if api_keys
        else None
    )

    return {
        "total_keys": len(api_keys),
        "orgs": orgs,
        "oldest_created_at": oldest_created_at,
    }


# Compatibility names for routers using the service-specific or verb-first form.
lifecycle_rollup = api_key_lifecycle_rollup
get_lifecycle_rollup = api_key_lifecycle_rollup
build_lifecycle_rollup = api_key_lifecycle_rollup


if __name__ == "__main__":
    from datetime import timedelta

    from fastapi import Depends, FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.models import Org

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Org.__table__.create(engine)
    ApiKey.__table__.create(engine)
    session_factory = sessionmaker(bind=engine, expire_on_commit=False)

    with session_factory() as db:
        now = datetime.now(timezone.utc)
        db.add_all(
            [
                Org(id="test-org-a", name="Test Org A"),
                Org(id="test-org-b", name="Test Org B"),
            ]
        )
        db.add_all(
            [
                ApiKey(
                    id="test-key-a1",
                    org_id="test-org-a",
                    key_hash="shared-hash",
                    label="key a1",
                    created_at=now - timedelta(days=10),
                ),
                ApiKey(
                    id="test-key-a2",
                    org_id="test-org-a",
                    key_hash="shared-hash",
                    label="key a2",
                    created_at=now - timedelta(days=60),
                ),
                ApiKey(
                    id="test-key-b1",
                    org_id="test-org-b",
                    key_hash="unique-hash-b1",
                    label="key b1",
                    created_at=now - timedelta(days=120),
                ),
                ApiKey(
                    id="test-key-b2",
                    org_id="test-org-b",
                    key_hash="unique-hash-b2",
                    label="key b2",
                    created_at=now - timedelta(days=240),
                ),
            ]
        )
        db.commit()

        def override_get_session():
            yield db

        that_app = FastAPI()
        that_app.dependency_overrides[get_session] = override_get_session

        @that_app.get("/api/api-keys/lifecycle-rollup")
        def read_lifecycle_rollup(db: Session = Depends(get_session)):
            return api_key_lifecycle_rollup(db)

        response = TestClient(that_app).get("/api/api-keys/lifecycle-rollup")
        assert response.status_code == 200
        payload = response.json()
        assert payload["total_keys"] == 4
        assert len(payload["orgs"]) == 2
        shared_org = next(
            org for org in payload["orgs"] if org["org_id"] == "test-org-a"
        )
        assert shared_org["duplicate_hash_groups"] == 1

    print("PASS")