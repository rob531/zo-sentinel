"""logic.py -- annotation coverage computation over real tool-list snapshots."""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any, Dict

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpToolListSnapshot


_BANDS = ("full", "partial", "missing")


def _present(value: Any) -> bool:
    return value is not None and str(value).strip() != ""


def _band_for(annotations: Any) -> str:
    if annotations is None:
        return "missing"
    if isinstance(annotations, (dict, list, tuple, set)):
        if len(annotations) > 0:
            return "full"
        return "partial"
    if str(annotations).strip() != "":
        return "full"
    return "partial"


def compute_annotation_coverage(db: Session, days: int = 30) -> Dict[str, Any]:
    """Compute annotation bands and description coverage for recent tool hashes."""
    window_days = max(1, int(days))
    cutoff = date.today() - timedelta(days=window_days - 1)

    rows = db.execute(
        select(McpToolListSnapshot)
        .where(McpToolListSnapshot.read_date >= cutoff)
        .order_by(
            McpToolListSnapshot.read_date.desc(),
            McpToolListSnapshot.observed_at.desc(),
            McpToolListSnapshot.id.desc(),
        )
    ).scalars().all()

    latest_by_hash: Dict[Any, McpToolListSnapshot] = {}
    for row in rows:
        key = row.tool_sha256
        if key not in latest_by_hash:
            latest_by_hash[key] = row

    counts = {band: 0 for band in _BANDS}
    described_tools = 0
    for row in latest_by_hash.values():
        counts[_band_for(row.annotations)] += 1
        if _present(row.description):
            described_tools += 1

    total_tools = len(latest_by_hash)
    bands = [
        {
            "band": band,
            "tools": counts[band],
            "pct": round((counts[band] / total_tools) * 100, 2) if total_tools else 0.0,
        }
        for band in _BANDS
    ]

    return {
        "days": window_days,
        "bands": bands,
        "total_tools": total_tools,
        "described_tools": described_tools,
        "described_pct": (
            round((described_tools / total_tools) * 100, 2) if total_tools else 0.0
        ),
    }


def annotation_coverage(db: Session, days: int = 30) -> Dict[str, Any]:
    return compute_annotation_coverage(db, days)


def get_annotation_coverage(db: Session, days: int = 30) -> Dict[str, Any]:
    return compute_annotation_coverage(db, days)


def annotation_coverage_bands(db: Session, days: int = 30) -> Dict[str, Any]:
    return compute_annotation_coverage(db, days)


def annotation_coverage_band_counts(db: Session, days: int = 30) -> Dict[str, Any]:
    return compute_annotation_coverage(db, days)


def _self_test() -> None:
    from datetime import datetime, timezone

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
    McpToolListSnapshot.__table__.create(engine)
    SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)

    today = date.today()
    observed_at = datetime.now(timezone.utc)
    rows = [
        McpToolListSnapshot(
            id=1,
            server_id="server-a",
            read_date=today,
            tool_name="alpha",
            tool_sha256="sha-alpha",
            title="Alpha",
            description="Alpha description",
            annotations={"readOnlyHint": True},
            observed_at=observed_at,
        ),
        McpToolListSnapshot(
            id=2,
            server_id="server-b",
            read_date=today,
            tool_name="beta",
            tool_sha256="sha-beta",
            title="Beta",
            description="Beta description",
            annotations={"readOnlyHint": True},
            observed_at=observed_at,
        ),
        McpToolListSnapshot(
            id=3,
            server_id="server-c",
            read_date=today,
            tool_name="gamma",
            tool_sha256="sha-gamma",
            title="Gamma",
            description=None,
            annotations={},
            observed_at=observed_at,
        ),
        McpToolListSnapshot(
            id=4,
            server_id="server-d",
            read_date=today,
            tool_name="delta",
            tool_sha256="sha-delta",
            title=None,
            description=None,
            annotations=None,
            observed_at=observed_at,
        ),
        McpToolListSnapshot(
            id=5,
            server_id="server-e",
            read_date=today,
            tool_name="epsilon",
            tool_sha256="sha-epsilon",
            title="Epsilon",
            description="Epsilon description",
            annotations=None,
            observed_at=observed_at,
        ),
    ]

    with SessionLocal() as session:
        session.add_all(rows)
        session.commit()

    test_app = FastAPI()

    @test_app.get("/api/tools/annotation-coverage")
    def annotation_coverage_endpoint(
        days: int = 30,
        db: Session = Depends(get_session),
    ) -> Dict[str, Any]:
        return compute_annotation_coverage(db, days)

    def override_session():
        with SessionLocal() as session:
            yield session

    test_app.dependency_overrides[get_session] = override_session
    response = TestClient(test_app).get("/api/tools/annotation-coverage?days=30")

    assert response.status_code == 200
    payload = response.json()
    assert {item["band"] for item in payload["bands"]} == set(_BANDS)
    assert payload["total_tools"] == 5
    assert payload["described_tools"] == 3
    assert payload["described_pct"] == 60.0
    print("PASS")


if __name__ == "__main__":
    _self_test()