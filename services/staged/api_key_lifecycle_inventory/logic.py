"""logic.py -- the service's data/computation layer.

Provides a non-secret lifecycle view of API keys using the real application
session and ORM models.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, List

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import ApiKey, Org


AGE_BANDS = ("0-7", "8-30", "31-90", "91+")


def _as_utc(value: datetime) -> datetime:
    """Return a timezone-aware UTC datetime for ORM DateTime values."""
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _age_days(created_at: datetime, now: datetime) -> int:
    """Calculate a key's age in completed days, clamped at zero."""
    return max(0, (now - _as_utc(created_at)).days)


def get_api_key_inventory(db: Session) -> Dict[str, Any]:
    """Build the API-key inventory without selecting or returning key hashes."""
    rows = db.execute(
        select(
            ApiKey.id,
            ApiKey.org_id,
            ApiKey.label,
            ApiKey.created_at,
            Org.name.label("org_name"),
        )
        .select_from(ApiKey)
        .outerjoin(Org, Org.id == ApiKey.org_id)
        .order_by(ApiKey.org_id, ApiKey.created_at, ApiKey.id)
    ).all()

    now = datetime.now(timezone.utc)
    keys: List[Dict[str, Any]] = []
    by_org: Dict[str, Dict[str, Any]] = {}
    age_counts = {band: 0 for band in AGE_BANDS}

    for key_id, org_id, label, created_at, org_name in rows:
        age_days = _age_days(created_at, now)

        if age_days <= 7:
            band = "0-7"
        elif age_days <= 30:
            band = "8-30"
        elif age_days <= 90:
            band = "31-90"
        else:
            band = "91+"
        age_counts[band] += 1

        keys.append(
            {
                "id": key_id,
                "org_id": org_id,
                "org_name": org_name or "",
                "label": label,
                "created_at": created_at,
                "age_days": age_days,
            }
        )

        if org_id not in by_org:
            by_org[org_id] = {
                "org_id": org_id,
                "org_name": org_name or "",
                "key_count": 0,
                "oldest_created_at": created_at,
            }

        org = by_org[org_id]
        org["key_count"] += 1
        if created_at < org["oldest_created_at"]:
            org["oldest_created_at"] = created_at

    return {
        "total_keys": len(keys),
        "by_org": list(by_org.values()),
        "age_bands": [
            {"band": band, "count": age_counts[band]} for band in AGE_BANDS
        ],
        "keys": keys,
        "generated_at": now.isoformat(),
    }


# Keep a concise alias for callers that use the shorter builder name.
build_inventory = get_api_key_inventory


if __name__ == "__main__":
    from datetime import timedelta

    from fastapi import Depends, FastAPI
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
    ApiKey.__table__.create(test_engine)
    SessionLocal = sessionmaker(bind=test_engine)

    with SessionLocal() as test_session:
        test_session.add_all(
            [
                Org(id="org-a", name="Organization A", created_at=datetime.now(timezone.utc)),
                Org(id="org-b", name="Organization B", created_at=datetime.now(timezone.utc)),
                ApiKey(
                    id="key-a",
                    org_id="org-a",
                    key_hash="secret-hash-a",
                    label="primary",
                    created_at=datetime.now(timezone.utc) - timedelta(days=3),
                ),
                ApiKey(
                    id="key-b",
                    org_id="org-a",
                    key_hash="secret-hash-b",
                    label="secondary",
                    created_at=datetime.now(timezone.utc) - timedelta(days=20),
                ),
                ApiKey(
                    id="key-c",
                    org_id="org-b",
                    key_hash="secret-hash-c",
                    label="reporting",
                    created_at=datetime.now(timezone.utc) - timedelta(days=120),
                ),
            ]
        )
        test_session.commit()

        test_app = FastAPI()

        @test_app.get("/api/api-keys/inventory")
        def api_key_inventory(session: Session = Depends(get_session)):
            return get_api_key_inventory(session)

        test_app.dependency_overrides[get_session] = lambda: test_session

        response = TestClient(test_app).get("/api/api-keys/inventory")
        assert response.status_code == 200
        payload = response.json()
        assert payload["total_keys"] == 3
        assert len(payload["by_org"]) == 2
        assert sum(band["count"] for band in payload["age_bands"]) == 3
        assert all("key_hash" not in key for key in payload["keys"])
        assert all(
            "secret-hash-" not in str(value)
            for key in payload["keys"]
            for value in key.values()
        )

    print("PASS")