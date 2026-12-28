"""logic.py -- the service's data/computation layer for API key ageing audits."""

from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Any, Dict, List

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import ApiKey, Org


_BANDS = ("0-30d", "31-90d", "91-180d", "181-365d", "over-365d")


def _normalise_months(months: Any) -> int:
    try:
        value = int(months)
    except (TypeError, ValueError):
        value = 12
    return max(1, min(60, value))


def _age_days(created_at: Any, now: datetime) -> int:
    if isinstance(created_at, datetime):
        created = created_at
    elif isinstance(created_at, date):
        created = datetime.combine(created_at, datetime.min.time())
    else:
        return 0

    if created.tzinfo is None:
        created = created.replace(tzinfo=timezone.utc)
    else:
        created = created.astimezone(timezone.utc)

    return max(0, int((now - created).total_seconds() // 86400))


def _band_for_age(age_days: int) -> str:
    if age_days <= 30:
        return "0-30d"
    if age_days <= 90:
        return "31-90d"
    if age_days <= 180:
        return "91-180d"
    if age_days <= 365:
        return "181-365d"
    return "over-365d"


def api_key_ageing_audit(db: Session, months: int = 12) -> Dict[str, Any]:
    """Build an API key age-band and busiest-organisation report.

    Only API key metadata is read. The key hash is never selected or exposed.
    """
    review_months = _normalise_months(months)
    now = datetime.now(timezone.utc)

    rows = db.execute(
        select(
            ApiKey.id,
            ApiKey.org_id,
            ApiKey.label,
            ApiKey.created_at,
            Org.name,
        ).outerjoin(Org, Org.id == ApiKey.org_id)
    ).all()

    band_counts: Dict[str, int] = {band: 0 for band in _BANDS}
    band_orgs: Dict[str, set[str]] = {band: set() for band in _BANDS}
    org_counts: Dict[str, int] = {}
    org_names: Dict[str, str] = {}

    for _key_id, org_id, _label, created_at, org_name in rows:
        org_key = str(org_id)
        band = _band_for_age(_age_days(created_at, now))
        band_counts[band] += 1
        band_orgs[band].add(org_key)
        org_counts[org_key] = org_counts.get(org_key, 0) + 1
        if org_name is not None:
            org_names[org_key] = str(org_name)

    bands: List[Dict[str, Any]] = [
        {
            "band": band,
            "key_count": band_counts[band],
            "org_count": len(band_orgs[band]),
        }
        for band in _BANDS
    ]

    top_orgs = [
        {
            "org_id": org_id,
            "org_name": org_names.get(org_id, ""),
            "key_count": key_count,
        }
        for org_id, key_count in sorted(
            org_counts.items(), key=lambda item: (-item[1], item[0])
        )[:10]
    ]

    return {
        "months": review_months,
        "bands": bands,
        "top_orgs": top_orgs,
        "total_keys": len(rows),
    }


build_api_key_ageing_report = api_key_ageing_audit
get_api_key_ageing_audit = api_key_ageing_audit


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
    Org.__table__.create(engine)
    ApiKey.__table__.create(engine)
    session_factory = sessionmaker(bind=engine)

    with session_factory() as session:
        now = datetime.now(timezone.utc)
        session.add_all(
            [
                Org(id="o1", name="Acme", created_at=now),
                Org(id="o2", name="Example", created_at=now),
                ApiKey(
                    id="k1",
                    org_id="o1",
                    label="one",
                    key_hash="self-test",
                    created_at=now.replace(day=now.day) - __import__("datetime").timedelta(days=10),
                ),
                ApiKey(
                    id="k2",
                    org_id="o1",
                    label="two",
                    key_hash="self-test",
                    created_at=now.replace(day=now.day) - __import__("datetime").timedelta(days=400),
                ),
                ApiKey(
                    id="k3",
                    org_id="o2",
                    label="three",
                    key_hash="self-test",
                    created_at=now.replace(day=now.day) - __import__("datetime").timedelta(days=10),
                ),
            ]
        )
        session.commit()

        test_app = FastAPI()

        def override_session():
            yield session

        test_app.dependency_overrides[get_session] = override_session

        @test_app.get("/api/orgs/api-key-ageing")
        def endpoint(months: int = 12, db: Session = Depends(get_session)):
            return api_key_ageing_audit(db, months)

        response = TestClient(test_app).get("/api/orgs/api-key-ageing?months=12")
        assert response.status_code == 200
        payload = response.json()
        assert payload["total_keys"] == 3
        assert sum(band["key_count"] for band in payload["bands"]) == 3
        assert payload["top_orgs"][0]["key_count"] == 2
        print("PASS")