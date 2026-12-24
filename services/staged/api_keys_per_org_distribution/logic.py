"""Data and computation layer for the API key inventory service."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any, Dict, List

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import ApiKey, Org


def _iso8601(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    return str(value)


def api_keys_per_org_distribution(db: Session) -> Dict[str, Any]:
    """Return API key inventory grouped by organisation, including orphans."""
    total_keys = int(db.execute(select(func.count()).select_from(ApiKey)).scalar_one())

    matched_rows = db.execute(
        select(
            ApiKey.org_id,
            Org.name,
            func.count(ApiKey.id),
            func.min(ApiKey.created_at),
            func.max(ApiKey.created_at),
        )
        .join(Org, Org.id == ApiKey.org_id)
        .group_by(ApiKey.org_id, Org.name)
        .order_by(ApiKey.org_id)
    ).all()

    per_org: List[Dict[str, Any]] = [
        {
            "org_id": str(org_id),
            "name": name,
            "key_count": int(key_count),
            "oldest": _iso8601(oldest),
            "newest": _iso8601(newest),
        }
        for org_id, name, key_count, oldest, newest in matched_rows
    ]

    orphan_rows = db.execute(
        select(ApiKey.org_id, func.count(ApiKey.id))
        .where(~ApiKey.org_id.in_(select(Org.id)))
        .group_by(ApiKey.org_id)
        .order_by(ApiKey.org_id)
    ).all()

    orphans = [
        {"org_id": str(org_id), "key_count": int(key_count)}
        for org_id, key_count in orphan_rows
    ]

    label_rows = db.execute(
        select(ApiKey.label, func.count(ApiKey.id))
        .group_by(ApiKey.label)
        .order_by(func.count(ApiKey.id).desc(), ApiKey.label.asc())
    ).all()

    labels_top = [
        {"label": str(label), "count": int(count)} for label, count in label_rows
    ]

    return {
        "total_keys": total_keys,
        "org_count": len(per_org),
        "per_org": per_org,
        "orphans": orphans,
        "labels_top": labels_top,
    }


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
    SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    with SessionLocal() as session:
        session.add_all(
            [
                Org(id="org-a", name="Organisation A"),
                Org(id="org-b", name="Organisation B"),
            ]
        )
        session.add_all(
            [
                ApiKey(
                    id="key-1",
                    org_id="org-a",
                    key_hash="hash-1",
                    label="production",
                ),
                ApiKey(
                    id="key-2",
                    org_id="org-a",
                    key_hash="hash-2",
                    label="production",
                ),
                ApiKey(
                    id="key-3",
                    org_id="org-b",
                    key_hash="hash-3",
                    label="development",
                ),
                ApiKey(
                    id="key-4",
                    org_id="org-missing",
                    key_hash="hash-4",
                    label="development",
                ),
            ]
        )
        session.commit()

    def override_get_session():
        with SessionLocal() as session:
            yield session

    self_test_app = FastAPI()
    self_test_app.dependency_overrides[get_session] = override_get_session

    @self_test_app.get("/api/api-keys/per-org")
    def per_org_endpoint(db: Session = Depends(get_session)):
        return api_keys_per_org_distribution(db)

    response = TestClient(self_test_app).get("/api/api-keys/per-org")
    assert response.status_code == 200
    payload = response.json()
    assert payload["total_keys"] == 4
    assert len(payload["per_org"]) == 2
    assert any(item["org_id"] == "org-missing" for item in payload["orphans"])
    print("PASS")