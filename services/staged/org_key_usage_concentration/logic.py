"""Data and computation layer for organization API-key usage concentration."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Dict, List

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import ApiKey, Org


def _age_in_days(value: datetime, now: datetime) -> int:
    """Return a non-negative whole-day age for a timestamp."""
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    else:
        value = value.astimezone(timezone.utc)
    return max(0, (now - value).days)


def org_key_usage_concentration(db: Session) -> Dict[str, object]:
    """Compute API-key counts, ages, and concentration across organizations."""
    org_rows = db.execute(
        select(Org.id, Org.name).order_by(Org.id)
    ).all()
    key_rows = db.execute(
        select(ApiKey.org_id, ApiKey.created_at).order_by(ApiKey.org_id, ApiKey.created_at)
    ).all()

    key_times_by_org: Dict[str, List[datetime]] = {}
    for org_id, created_at in key_rows:
        key_times_by_org.setdefault(str(org_id), []).append(created_at)

    now = datetime.now(timezone.utc)
    per_org: List[Dict[str, object]] = []
    for org_id, name in org_rows:
        key_times = key_times_by_org.get(str(org_id), [])
        per_org.append(
            {
                "org_id": str(org_id),
                "name": str(name),
                "key_count": len(key_times),
                "oldest_key_days": _age_in_days(min(key_times), now) if key_times else 0,
                "newest_key_days": _age_in_days(max(key_times), now) if key_times else 0,
            }
        )

    per_org.sort(key=lambda item: (-int(item["key_count"]), str(item["org_id"])))
    total_keys = len(key_rows)
    top_key_count = int(per_org[0]["key_count"]) if per_org else 0
    concentration_share = (top_key_count / total_keys) if total_keys else 0.0

    return {
        "total_orgs": len(org_rows),
        "total_keys": total_keys,
        "orgs_with_no_keys": sum(1 for item in per_org if int(item["key_count"]) == 0),
        "top_orgs": per_org[:10],
        "concentration_share": concentration_share,
    }


# Keep the computation available under the names used by service routers and
# direct contract exercises.
compute_org_key_usage_concentration = org_key_usage_concentration
get_org_key_usage_concentration = org_key_usage_concentration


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
    TestingSession = sessionmaker(bind=test_engine, expire_on_commit=False)
    test_db = TestingSession()

    fixed_now = datetime(2024, 1, 1, tzinfo=timezone.utc)
    test_db.add_all(
        [
            Org(id="org-1", name="First Organization", created_at=fixed_now),
            Org(id="org-2", name="Second Organization", created_at=fixed_now),
            Org(id="org-3", name="Third Organization", created_at=fixed_now),
            ApiKey(
                id="key-1",
                org_id="org-1",
                key_hash="hash-1",
                label="key one",
                created_at=fixed_now - timedelta(days=10),
            ),
            ApiKey(
                id="key-2",
                org_id="org-1",
                key_hash="hash-2",
                label="key two",
                created_at=fixed_now - timedelta(days=2),
            ),
            ApiKey(
                id="key-3",
                org_id="org-2",
                key_hash="hash-3",
                label="key three",
                created_at=fixed_now - timedelta(days=5),
            ),
        ]
    )
    test_db.commit()

    that_app = FastAPI()
    that_app.dependency_overrides[get_session] = lambda: test_db

    @that_app.get("/api/orgs/key-concentration")
    def key_concentration(db: Session = Depends(get_session)):
        return org_key_usage_concentration(db)

    response = TestClient(that_app).get("/api/orgs/key-concentration")
    assert response.status_code == 200
    payload = response.json()
    assert payload["total_keys"] == 3
    assert payload["orgs_with_no_keys"] == 1
    assert payload["top_orgs"][0]["key_count"] == 2
    assert 0.5 <= payload["concentration_share"] <= 0.7
    print("PASS")
    test_db.close()
    test_engine.dispose()