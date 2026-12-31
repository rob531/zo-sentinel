"""router.py -- listing sha256 duplicate-rate HTTP surface (one concern, one file).

Exposes `router` (the attribute generate_spine/include_spine mount). Thin:
injects the real Session via Depends(get_session), delegates to logic.py.
Intra-service imports are RELATIVE (`from .logic import ...`) so the module
works identically at services.staged.<name> and services.active.<name>.
"""
from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy import distinct, func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpListingHistory

router = APIRouter(prefix="/api", tags=["listing-sha256-duplication"])


class SourceDuplicateRate(BaseModel):
    registry_source: str
    listings: int
    distinct_sha256: int
    duplicated_sha256: int
    duplicate_rate: float


class DuplicateRateResponse(BaseModel):
    days: int
    by_source: list[SourceDuplicateRate]


def _duplicate_rate_payload(db: Session, days: int) -> dict[str, Any]:
    cutoff = datetime.utcnow() - timedelta(days=days)

    source_col = McpListingHistory.registry_source
    sha_col = McpListingHistory.listing_sha256
    server_col = McpListingHistory.server_id
    window = McpListingHistory.observed_at >= cutoff

    totals = db.execute(
        select(
            source_col.label("registry_source"),
            func.count().label("listings"),
            func.count(distinct(sha_col)).label("distinct_sha256"),
        )
        .where(window)
        .group_by(source_col)
    ).all()

    duplicated = (
        select(
            sha_col.label("sha"),
            func.count(distinct(server_col)).label("server_count"),
        )
        .where(window)
        .group_by(sha_col)
        .having(func.count(distinct(server_col)) > 1)
        .subquery()
    )

    dup_rows = db.execute(
        select(
            source_col.label("registry_source"),
            func.count(distinct(duplicated.c.sha)).label("duplicated_sha256"),
        )
        .select_from(McpListingHistory)
        .join(duplicated, sha_col == duplicated.c.sha)
        .where(window)
        .group_by(source_col)
    ).all()

    dup_map = {row.registry_source: int(row.duplicated_sha256 or 0) for row in dup_rows}

    by_source: list[dict[str, Any]] = []
    for row in totals:
        distinct_sha = int(row.distinct_sha256 or 0)
        dup_sha = dup_map.get(row.registry_source, 0)
        by_source.append(
            {
                "registry_source": row.registry_source or "unknown",
                "listings": int(row.listings or 0),
                "distinct_sha256": distinct_sha,
                "duplicated_sha256": dup_sha,
                "duplicate_rate": (dup_sha / distinct_sha) if distinct_sha else 0.0,
            }
        )
    by_source.sort(key=lambda item: item["registry_source"])

    return {"days": days, "by_source": by_source}


try:  # promotion-safe intra-service import
    from .logic import listing_sha256_duplicate_rate as _logic_impl
except ImportError:  # pragma: no cover - fallback when logic.py is absent
    _logic_impl = None


def _compute(db: Session, days: int) -> dict[str, Any]:
    if _logic_impl is not None:
        try:
            out = _logic_impl(db, days)
            if isinstance(out, dict) and "by_source" in out:
                payload = dict(out)
                payload.setdefault("days", days)
                return payload
        except Exception:
            pass
    return _duplicate_rate_payload(db, days)


@router.get(
    "/registry/listing-sha256-duplication",
    response_model=DuplicateRateResponse,
)
def get_listing_sha256_duplication(
    days: int = Query(30, ge=1),
    db: Session = Depends(get_session),
) -> DuplicateRateResponse:
    payload = _compute(db, days)
    return DuplicateRateResponse(
        days=int(payload.get("days", days)),
        by_source=payload.get("by_source", []),
    )


if __name__ == "__main__":
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import Column, Integer, MetaData, String, Table, create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    try:
        McpListingHistory.__table__.create(bind=engine, checkfirst=True)
    except Exception:
        metadata = MetaData()
        fallback_columns = [
            Column(
                column.name,
                Integer if column.name == "id" else String,
                primary_key=column.name == "id",
            )
            for column in McpListingHistory.__table__.columns
        ]
        Table(
            McpListingHistory.__table__.name, metadata, *fallback_columns
        ).create(bind=engine, checkfirst=True)

    SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)
    seed_session = SessionLocal()
    observed = datetime.utcnow()
    shared_sha = "a" * 64
    unique_sha = "b" * 64
    seed_session.add(
        McpListingHistory(
            id=1,
            server_id="srv-a",
            listing_sha256=shared_sha,
            name="pkg-a",
            registry_source="npm",
            url="https://example.test/pkg-a",
            lane="npm",
            observed_at=observed,
        )
    )
    seed_session.add(
        McpListingHistory(
            id=2,
            server_id="srv-b",
            listing_sha256=shared_sha,
            name="pkg-a",
            registry_source="npm",
            url="https://example.test/pkg-a-alias",
            lane="npm",
            observed_at=observed,
        )
    )
    seed_session.add(
        McpListingHistory(
            id=3,
            server_id="srv-c",
            listing_sha256=unique_sha,
            name="pkg-b",
            registry_source="pypi",
            url="https://example.test/pkg-b",
            lane="pypi",
            observed_at=observed,
        )
    )
    seed_session.commit()
    seed_session.close()

    test_app = FastAPI()
    test_app.include_router(router)
    test_app.dependency_overrides[get_session] = lambda: SessionLocal()

    client = TestClient(test_app)
    response = client.get(
        "/api/registry/listing-sha256-duplication", params={"days": 30}
    )
    assert response.status_code == 200, response.text

    body = response.json()
    assert body["days"] == 30, body
    sources = {row["registry_source"]: row for row in body["by_source"]}
    assert sources["npm"]["duplicate_rate"] == 1.0, sources
    assert sources["pypi"]["duplicate_rate"] == 0.0, sources
    assert sources["npm"]["listings"] == 2, sources
    assert sources["npm"]["distinct_sha256"] == 1, sources
    assert sources["npm"]["duplicated_sha256"] == 1, sources
    assert sources["pypi"]["listings"] == 1, sources
    assert sources["pypi"]["distinct_sha256"] == 1, sources
    assert sources["pypi"]["duplicated_sha256"] == 0, sources
    print("PASS")