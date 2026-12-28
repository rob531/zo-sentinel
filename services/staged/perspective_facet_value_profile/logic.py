"""Data and computation layer for perspective facet-value profiling."""

from __future__ import annotations

import json
from typing import Any, Dict, List
from uuid import UUID

from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import Integer, JSON, Uuid, cast, func, select, true
from sqlalchemy.dialects.postgresql import JSONB, UUID as PostgreSQLUUID
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.db import get_session
from app.models import Perspective


def _canonical_value(value: Any) -> str:
    return json.dumps(
        value,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        default=str,
    )


def get_facet_value_profile(db: Session) -> Dict[str, Any]:
    """Profile facet keys, distinct values, and value frequencies."""
    if db.get_bind().dialect.name == "postgresql":
        pairs = (
            func.jsonb_each(cast(Perspective.facet_filters, JSONB))
            .table_valued("key", "value")
            .lateral()
        )
        rows = db.execute(
            select(
                pairs.c.key.label("key"),
                pairs.c.value.label("value"),
                func.count().label("count"),
            )
            .select_from(Perspective)
            .join(pairs, true())
            .group_by(pairs.c.key, pairs.c.value)
        ).all()
        total_perspectives = int(
            db.execute(select(func.count()).select_from(Perspective)).scalar_one()
        )
    else:
        rows = db.execute(select(Perspective.facet_filters)).all()
        total_perspectives = len(rows)

    grouped: Dict[str, Dict[str, Dict[str, Any]]] = {}
    if db.get_bind().dialect.name == "postgresql":
        for key, value, count in rows:
            canonical = _canonical_value(value)
            bucket = grouped.setdefault(str(key), {})
            entry = bucket.setdefault(canonical, {"value": value, "count": 0})
            entry["count"] = int(count)
    else:
        for (facet_filters,) in rows:
            if not isinstance(facet_filters, dict):
                continue
            for key, value in facet_filters.items():
                canonical = _canonical_value(value)
                bucket = grouped.setdefault(str(key), {})
                entry = bucket.setdefault(canonical, {"value": value, "count": 0})
                entry["count"] += 1

    facets: List[Dict[str, Any]] = []
    for key in sorted(grouped):
        values = sorted(
            grouped[key].values(),
            key=lambda item: (-int(item["count"]), _canonical_value(item["value"])),
        )
        facets.append(
            {
                "key": key,
                "distinct_values": len(values),
                "top_values": [
                    {"value": item["value"], "count": int(item["count"])}
                    for item in values
                ],
            }
        )

    return {"facets": facets, "total_perspectives": total_perspectives}


facet_value_profile = get_facet_value_profile


if __name__ == "__main__":
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    facet_column = Perspective.__table__.c.facet_filters
    if isinstance(facet_column.type, JSONB):
        facet_column.type = JSON()

    engine = create_engine(
        "sqlite+pysqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Perspective.__table__.create(engine)
    SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)

    def test_identifier(column: Any, ordinal: int) -> Any:
        column_type = column.type
        if isinstance(column_type, (Uuid, PostgreSQLUUID)):
            return UUID(f"00000000-0000-0000-0000-{ordinal:012d}")
        if isinstance(column_type, Integer):
            return ordinal
        return f"test-{ordinal}"

    with SessionLocal() as session:
        session.add(
            Perspective(
                id=test_identifier(Perspective.__table__.c.id, 1),
                created_by=test_identifier(Perspective.__table__.c.created_by, 11),
                name="Free perspective",
                facet_filters={"tier": "free"},
            )
        )
        session.add(
            Perspective(
                id=test_identifier(Perspective.__table__.c.id, 2),
                created_by=test_identifier(Perspective.__table__.c.created_by, 12),
                name="Pro perspective",
                facet_filters={"tier": "pro"},
            )
        )
        session.add(
            Perspective(
                id=test_identifier(Perspective.__table__.c.id, 3),
                created_by=test_identifier(Perspective.__table__.c.created_by, 13),
                name="Regional perspective",
                facet_filters={"region": "eu"},
            )
        )
        session.commit()

    def override_get_session():
        with SessionLocal() as session:
            yield session

    test_app = FastAPI()
    test_app.dependency_overrides[get_session] = override_get_session

    @test_app.get("/api/perspectives/facet-values")
    def facet_values(db: Session = Depends(get_session)):
        return get_facet_value_profile(db)

    response = TestClient(test_app).get("/api/perspectives/facet-values")
    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["total_perspectives"] == 3
    tier = next(facet for facet in payload["facets"] if facet["key"] == "tier")
    assert tier["distinct_values"] == 2
    assert sum(value["count"] for value in tier["top_values"]) == 2
    print("PASS")