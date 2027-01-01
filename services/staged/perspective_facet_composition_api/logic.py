"""Data and computation layer for perspective facet composition."""

from __future__ import annotations

import json
from collections import defaultdict
from typing import Any

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import Perspective


router = APIRouter()


def _normalise_filters(raw: Any) -> dict[str, Any]:
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except (TypeError, ValueError):
            return {}
    return raw if isinstance(raw, dict) else {}


def _normalise_value(value: Any) -> str:
    if isinstance(value, list):
        return ",".join(sorted(str(item) for item in value))
    return str(value)


def compute_facet_composition(
    db: Session, org_id: str | None = None
) -> list[dict[str, Any]]:
    """Return facet usage and value spread for saved perspectives."""
    statement = select(Perspective.facet_filters)
    if org_id is not None:
        statement = statement.where(Perspective.org_id == org_id)

    perspectives = defaultdict(int)
    distinct_values = defaultdict(set)
    value_counts = defaultdict(lambda: defaultdict(int))
    top_values = {}

    for (raw_filters,) in db.execute(statement).all():
        filters = _normalise_filters(raw_filters)
        for facet, raw_value in filters.items():
            facet = str(facet)
            value = _normalise_value(raw_value)
            perspectives[facet] += 1
            distinct_values[facet].add(value)
            value_counts[facet][value] += 1

    rows = []
    for facet, count in perspectives.items():
        top_value, top_count = max(
            value_counts[facet].items(), key=lambda item: (item[1], item[0])
        )
        rows.append(
            {
                "facet": facet,
                "perspectives": count,
                "distinct_values": len(distinct_values[facet]),
                "top_value": top_value,
                "top_value_count": top_count,
            }
        )

    rows.sort(key=lambda row: (-row["perspectives"], row["facet"]))
    return rows[:200]


def facet_composition(
    db: Session, org_id: str | None = None
) -> list[dict[str, Any]]:
    return compute_facet_composition(db, org_id)


def get_facet_composition(
    db: Session, org_id: str | None = None
) -> list[dict[str, Any]]:
    return compute_facet_composition(db, org_id)


def build_facet_composition(
    db: Session, org_id: str | None = None
) -> list[dict[str, Any]]:
    return compute_facet_composition(db, org_id)


@router.get("/perspectives/facet-composition")
def perspective_facet_composition(
    org_id: str | None = None, db: Session = Depends(get_session)
) -> dict[str, list[dict[str, Any]]]:
    return {"facets": compute_facet_composition(db, org_id)}


if __name__ == "__main__":
    from datetime import datetime, timezone

    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    test_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Perspective.__table__.create(test_engine)
    test_session_factory = sessionmaker(bind=test_engine)

    with test_session_factory() as session:
        session.add_all(
            [
                Perspective(
                    id="perspective-1",
                    name="Isolated npm perspective",
                    org_id="org-1",
                    created_by="user-1",
                    description="Test perspective",
                    facet_filters={
                        "tier": ["HIGH_RISK_ISOLATED"],
                        "source": "npm",
                    },
                    created_at=datetime.now(timezone.utc),
                ),
                Perspective(
                    id="perspective-2",
                    name="npm perspective",
                    org_id="org-1",
                    created_by="user-1",
                    description="Test perspective",
                    facet_filters={"source": "npm"},
                    created_at=datetime.now(timezone.utc),
                ),
                Perspective(
                    id="perspective-3",
                    name="Empty perspective",
                    org_id="org-1",
                    created_by="user-1",
                    description="Test perspective",
                    facet_filters=None,
                    created_at=datetime.now(timezone.utc),
                ),
            ]
        )
        session.commit()

    def override_get_session():
        with test_session_factory() as session:
            yield session

    test_app = FastAPI()
    test_app.include_router(router, prefix="/api")
    test_app.dependency_overrides[get_session] = override_get_session

    response = TestClient(test_app).get(
        "/api/perspectives/facet-composition", params={"org_id": "org-1"}
    )
    assert response.status_code == 200
    facets = response.json()["facets"]

    source = next(row for row in facets if row["facet"] == "source")
    assert source["perspectives"] == 2
    assert source["distinct_values"] == 1

    tier = next(row for row in facets if row["facet"] == "tier")
    assert tier["perspectives"] == 1
    assert tier["distinct_values"] == 1
    assert tier["top_value"] == "HIGH_RISK_ISOLATED"
    assert tier["top_value_count"] == 1

    print("PASS")