"""Data and computation for the registry event observed age band API."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Dict, List, Optional

from fastapi import Depends, FastAPI
from sqlalchemy import case, distinct, func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpRegistryEvent


_BAND_ORDER = ("0-1d", "2-7d", "8-30d", "31-90d", "over-90d")
_SECONDS_PER_DAY = 24 * 60 * 60


def _age_seconds_expression(db: Session):
    """Return an age expression supported by the active SQLAlchemy dialect."""
    dialect = db.get_bind().dialect.name
    observed_at = McpRegistryEvent.observed_at

    if dialect == "sqlite":
        return (
            func.julianday(func.current_timestamp())
            - func.julianday(observed_at)
        ) * _SECONDS_PER_DAY

    return func.extract("epoch", func.now() - observed_at)


def get_observed_age_band(db: Session) -> Dict[str, object]:
    """Return registry-event counts grouped by observation age."""
    age_seconds = _age_seconds_expression(db)

    band = case(
        (age_seconds < 2 * _SECONDS_PER_DAY, "0-1d"),
        (age_seconds < 8 * _SECONDS_PER_DAY, "2-7d"),
        (age_seconds < 31 * _SECONDS_PER_DAY, "8-30d"),
        (age_seconds < 91 * _SECONDS_PER_DAY, "31-90d"),
        else_="over-90d",
    )

    rows = db.execute(
        select(band.label("band"), func.count().label("count"))
        .select_from(McpRegistryEvent)
        .group_by(band)
    ).all()
    counts = {name: 0 for name in _BAND_ORDER}
    for name, count in rows:
        counts[str(name)] = int(count)

    bands: List[Dict[str, object]] = [
        {"band": name, "count": counts[name]} for name in _BAND_ORDER
    ]

    total = int(
        db.execute(
            select(func.count()).select_from(McpRegistryEvent)
        ).scalar()
        or 0
    )
    registries = int(
        db.execute(
            select(func.count(distinct(McpRegistryEvent.registry_name)))
            .select_from(McpRegistryEvent)
        ).scalar()
        or 0
    )
    newest_observed_at: Optional[datetime] = db.execute(
        select(func.max(McpRegistryEvent.observed_at))
    ).scalar()

    return {
        "bands": bands,
        "total": total,
        "registries": registries,
        "newest_observed_at": newest_observed_at,
    }


# Kept as a small compatibility surface for routers importing the common name.
observed_age_band = get_observed_age_band


if __name__ == "__main__":
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    test_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpRegistryEvent.__table__.create(test_engine)
    TestSession = sessionmaker(bind=test_engine, expire_on_commit=False)

    def override_get_session():
        session = TestSession()
        try:
            yield session
        finally:
            session.close()

    test_app = FastAPI()
    test_app.dependency_overrides[get_session] = override_get_session

    @test_app.get("/api/registry-events/observed-age-band")
    def observed_age_band_route(db: Session = Depends(get_session)):
        return get_observed_age_band(db)

    now = datetime.utcnow()
    with TestSession() as session:
        session.add_all(
            [
                McpRegistryEvent(
                    registry_name="npm",
                    ecosystem="npm",
                    observed_at=now - timedelta(hours=2),
                ),
                McpRegistryEvent(
                    registry_name="pypi",
                    ecosystem="pypi",
                    observed_at=now - timedelta(days=3),
                ),
                McpRegistryEvent(
                    registry_name="crates.io",
                    ecosystem="crates.io",
                    observed_at=now - timedelta(days=20),
                ),
                McpRegistryEvent(
                    registry_name="rubygems",
                    ecosystem="rubygems",
                    observed_at=now - timedelta(days=300),
                ),
            ]
        )
        session.commit()

    response = TestClient(test_app).get("/api/registry-events/observed-age-band")
    assert response.status_code == 200
    payload = response.json()
    assert payload["total"] == 4
    assert next(item for item in payload["bands"] if item["band"] == "0-1d")[
        "count"
    ] == 1
    assert next(item for item in payload["bands"] if item["band"] == "over-90d")[
        "count"
    ] == 1
    print("PASS")