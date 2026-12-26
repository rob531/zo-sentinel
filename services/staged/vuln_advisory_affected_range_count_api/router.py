"""router.py -- the service's HTTP surface (one concern, one file).

Exposes `router` (the attribute generate_spine/include_spine mount). Thin:
injects the real Session via Depends(get_session), delegates to the logic
layer. Intra-service imports are RELATIVE (`from .logic import ...`) so the
module works identically at services.staged.<name> and services.active.<name>
-- promotion moves the directory, never rewrites an import.
"""
from __future__ import annotations

import json
from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import VulnAdvisory

try:  # pragma: no cover - the logic module ships with the service directory
    from .logic import affected_range_count_summary as _logic_summary
except Exception:  # pragma: no cover - single-file deployment fallback
    _logic_summary = None

router = APIRouter(prefix="/api", tags=["vuln-advisory"])

BUCKET_LABELS: tuple[Any, ...] = (0, 1, 2, 3, "4_plus")


class RangeCountBucket(BaseModel):
    range_count: int | str
    advisory_count: int


class AffectedRangeCountResponse(BaseModel):
    total_advisories: int
    buckets: list[RangeCountBucket]


def _range_count(value: Any) -> int:
    if value is None:
        return 0
    if isinstance(value, (list, tuple)):
        return len(value)
    if isinstance(value, (bytes, bytearray)):
        value = value.decode("utf-8", "replace")
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return 0
        try:
            parsed = json.loads(text)
        except (ValueError, TypeError):
            return 0
        if isinstance(parsed, list):
            return len(parsed)
        return 0
    return 0


def _local_summary(db: Session) -> dict[str, Any]:
    rows = db.execute(select(VulnAdvisory.affected_ranges)).scalars().all()
    counts: dict[Any, int] = {label: 0 for label in BUCKET_LABELS}
    for raw in rows:
        n = _range_count(raw)
        label = n if n <= 3 else "4_plus"
        counts[label] += 1
    return {
        "total_advisories": len(rows),
        "buckets": [
            {"range_count": label, "advisory_count": counts[label]}
            for label in BUCKET_LABELS
        ],
    }


def _normalise(raw: Any) -> tuple[int, list[dict[str, Any]]]:
    if isinstance(raw, dict):
        total = raw.get("total_advisories", raw.get("total", 0))
        buckets = raw.get("buckets", [])
    else:
        total, buckets = raw
    normalised = [
        {"range_count": b["range_count"], "advisory_count": b["advisory_count"]}
        for b in buckets
    ]
    return int(total), normalised


def affected_range_count_summary(db: Session) -> dict[str, Any]:
    raw = _logic_summary(db) if _logic_summary is not None else _local_summary(db)
    total, buckets = _normalise(raw)
    return {"total_advisories": total, "buckets": buckets}


@router.get(
    "/vuln/advisories/affected-range-count",
    response_model=AffectedRangeCountResponse,
)
def get_affected_range_count(
    db: Session = Depends(get_session),
) -> AffectedRangeCountResponse:
    summary = affected_range_count_summary(db)
    return AffectedRangeCountResponse(
        total_advisories=summary["total_advisories"],
        buckets=[RangeCountBucket(**b) for b in summary["buckets"]],
    )


def _self_test() -> None:
    import uuid
    from datetime import datetime

    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import Column, MetaData, Table, create_engine
    from sqlalchemy import types as satypes
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    def _type_for(tp: Any) -> Any:
        name = type(tp).__name__.upper()
        if "JSON" in name:
            return satypes.JSON()
        if "DATETIME" in name:
            return satypes.DateTime()
        if "INTEGER" in name:
            return satypes.Integer()
        if "BOOLEAN" in name:
            return satypes.Boolean()
        if "FLOAT" in name or "NUMERIC" in name or "DECIMAL" in name:
            return satypes.Float()
        return satypes.Text()

    metadata = MetaData()
    columns = []
    for col in VulnAdvisory.__table__.columns:
        kwargs: dict[str, Any] = {
            "nullable": bool(col.nullable),
            "primary_key": bool(col.primary_key),
        }
        if col.server_default is not None:
            kwargs["server_default"] = col.server_default
        columns.append(Column(col.name, _type_for(col.type), **kwargs))
    Table("vuln_advisories", metadata, *columns)

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    metadata.create_all(engine)
    session_factory = sessionmaker(bind=engine)

    id_col = VulnAdvisory.__table__.columns["id"]
    id_type = type(id_col.type).__name__.upper()

    def _id_value(index: int) -> Any:
        if "UUID" in id_type:
            return uuid.UUID(int=index)
        if "INTEGER" in id_type:
            return index
        return f"adv-{index}"

    now = datetime.now().replace(microsecond=0)
    seed = [
        [],
        [{"introduced": "1.0.0"}],
        [{"introduced": "1.0.0"}, {"fixed": "1.2.0"}],
        [
            {"introduced": "1.0.0"},
            {"fixed": "1.2.0"},
            {"introduced": "2.0.0"},
            {"fixed": "2.1.0"},
        ],
    ]

    session = session_factory()
    try:
        for index, ranges in enumerate(seed, start=1):
            session.add(
                VulnAdvisory(
                    id=_id_value(index),
                    feed="test-feed",
                    source_url=f"https://example.test/advisory/{index}",
                    affected_ranges=ranges,
                    aliases=None,
                    content_hash=None,
                    ecosystem="pypi",
                    fetched_at=now,
                    identities=None,
                    package=f"pkg-{index}",
                    published_at=now,
                    severity="HIGH",
                    summary=f"advisory {index}",
                )
            )
        session.commit()
    finally:
        session.close()

    app = FastAPI()
    app.include_router(router)

    def _override_get_session():
        db = session_factory()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_session] = _override_get_session

    client = TestClient(app)
    response = client.get("/api/vuln/advisories/affected-range-count")
    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["total_advisories"] == 4, payload
    buckets = {str(b["range_count"]): b["advisory_count"] for b in payload["buckets"]}
    for label in ("0", "1", "2", "4_plus"):
        assert label in buckets, buckets
    assert buckets["1"] == 1, buckets
    assert buckets["0"] == 1, buckets
    assert buckets["2"] == 1, buckets
    assert buckets["4_plus"] == 1, buckets
    print("PASS")


if __name__ == "__main__":
    _self_test()