"""logic.py -- the service's data/computation layer (one concern, one file)."""
from __future__ import annotations

from datetime import datetime, timedelta
from typing import Dict, List

from fastapi import Depends, FastAPI
from sqlalchemy import case, create_engine, func, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import get_session
from app.models import VulnAdvisory


BUCKET_ORDER = ["0-7", "8-30", "31-90", "91-365", ">365", "unknown"]


def _age_days_expression(db: Session):
    """Return a database-specific expression for age in whole days."""
    dialect = db.get_bind().dialect.name

    if dialect == "sqlite":
        return func.floor(
            func.julianday(func.now()) - func.julianday(VulnAdvisory.published_at)
        )

    if dialect == "postgresql":
        return func.floor(
            func.extract(
                "epoch",
                func.now() - VulnAdvisory.published_at,
            )
            / 86400
        )

    return func.floor(
        func.extract(
            "epoch",
            func.now() - VulnAdvisory.published_at,
        )
        / 86400
    )


def _bucket_expression(db: Session):
    age_days = _age_days_expression(db)
    return case(
        (VulnAdvisory.published_at.is_(None), "unknown"),
        else_=case(
            (age_days <= 7, "0-7"),
            (age_days <= 30, "8-30"),
            (age_days <= 90, "31-90"),
            (age_days <= 365, "91-365"),
            else_=">365",
        ),
    )


def get_vuln_advisory_published_age(db: Session) -> Dict[str, object]:
    """Return published-age, severity, feed, and stale-publication statistics."""
    bucket = _bucket_expression(db)

    bucket_rows = db.execute(
        select(bucket.label("bucket"), func.count().label("count"))
        .group_by(bucket)
    ).all()
    bucket_counts = {str(row.bucket): int(row.count) for row in bucket_rows}

    severity_rows = db.execute(
        select(VulnAdvisory.severity, func.count().label("count"))
        .group_by(VulnAdvisory.severity)
        .order_by(VulnAdvisory.severity)
    ).all()
    feed_rows = db.execute(
        select(VulnAdvisory.feed, func.count().label("count"))
        .group_by(VulnAdvisory.feed)
        .order_by(VulnAdvisory.feed)
    ).all()

    total = sum(bucket_counts.values())
    stale_count = sum(
        bucket_counts.get(name, 0) for name in ("31-90", "91-365", ">365")
    )

    return {
        "total": total,
        "buckets": [
            {"bucket": name, "count": bucket_counts.get(name, 0)}
            for name in BUCKET_ORDER
        ],
        "by_severity": [
            {"severity": row.severity or "unknown", "count": int(row.count)}
            for row in severity_rows
        ],
        "by_feed": [
            {"feed": row.feed or "unknown", "count": int(row.count)}
            for row in feed_rows
        ],
        "stale_publish_ratio": (stale_count / total) if total else 0.0,
    }


def get_advisory_published_age(db: Session) -> Dict[str, object]:
    return get_vuln_advisory_published_age(db)


def get_published_age_distribution(db: Session) -> Dict[str, object]:
    return get_vuln_advisory_published_age(db)


def _self_test() -> None:
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    VulnAdvisory.__table__.create(engine)
    TestingSessionLocal = sessionmaker(
        bind=engine,
        class_=Session,
        autoflush=False,
        expire_on_commit=False,
    )

    now = datetime.utcnow()
    with TestingSessionLocal() as session:
        session.add_all(
            [
                VulnAdvisory(
                    id="vuln-age-2",
                    feed="test-feed",
                    source_url="https://example.test/2",
                    published_at=now - timedelta(days=2),
                ),
                VulnAdvisory(
                    id="vuln-age-20",
                    feed="test-feed",
                    source_url="https://example.test/20",
                    published_at=now - timedelta(days=20),
                ),
                VulnAdvisory(
                    id="vuln-age-200",
                    feed="test-feed",
                    source_url="https://example.test/200",
                    published_at=now - timedelta(days=200),
                ),
                VulnAdvisory(
                    id="vuln-age-null",
                    feed="test-feed",
                    source_url="https://example.test/null",
                    published_at=None,
                ),
            ]
        )
        session.commit()

    that_app = FastAPI()

    def override_get_session():
        with TestingSessionLocal() as session:
            yield session

    that_app.dependency_overrides[get_session] = override_get_session

    @that_app.get("/api/vuln/advisory-published-age")
    def advisory_published_age(db: Session = Depends(get_session)):
        return get_vuln_advisory_published_age(db)

    from fastapi.testclient import TestClient

    with TestClient(that_app) as client:
        response = client.get("/api/vuln/advisory-published-age")
        assert response.status_code == 200
        payload = response.json()
        assert payload["total"] == 4
        assert any(
            bucket["bucket"] == "0-7" and bucket["count"] == 1
            for bucket in payload["buckets"]
        )
        assert any(
            bucket["bucket"] == "unknown" and bucket["count"] == 1
            for bucket in payload["buckets"]
        )

    print("PASS")


if __name__ == "__main__":
    _self_test()