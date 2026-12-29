from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Dict, List

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import AskCorpusDoc, McpServerRegistry

router = APIRouter(prefix="/api", tags=["ask-corpus"])


def _age_days_expression(db: Session, indexed_at_expression):
    """Return age in days using portable SQL expressions."""
    dialect = db.get_bind().dialect.name
    if dialect == "postgresql":
        return func.extract(
            "epoch",
            func.current_timestamp() - indexed_at_expression,
        ) / 86400.0
    return func.julianday(func.current_timestamp()) - func.julianday(
        indexed_at_expression
    )


def _band_for_age(age_days: float) -> str:
    if age_days <= 7:
        return "0-7d"
    if age_days <= 30:
        return "8-30d"
    if age_days <= 90:
        return "31-90d"
    return ">90d"


def compute_freshness_lag(db: Session, days: int) -> Dict[str, object]:
    """Compute per-server corpus freshness bands and registry orphans."""
    latest_indexed_at = func.max(AskCorpusDoc.indexed_at)
    age_days = _age_days_expression(db, latest_indexed_at)

    rows = db.execute(
        select(
            AskCorpusDoc.server_id,
            latest_indexed_at,
            age_days.label("age_days"),
            McpServerRegistry.server_id.label("registry_server_id"),
        )
        .select_from(AskCorpusDoc)
        .outerjoin(
            McpServerRegistry,
            McpServerRegistry.server_id == AskCorpusDoc.server_id,
        )
        .group_by(
            AskCorpusDoc.server_id,
            McpServerRegistry.server_id,
        )
    ).all()

    band_names = ["0-7d", "8-30d", "31-90d", ">90d"]
    band_counts = {band: 0 for band in band_names}
    orphan_server_count = 0
    stale_server_count = 0

    for row in rows:
        age = float(row.age_days or 0.0)
        band = _band_for_age(age)
        band_counts[band] += 1
        if age > days:
            stale_server_count += 1
        if row.registry_server_id is None:
            orphan_server_count += 1

    bands: List[Dict[str, object]] = [
        {"band": band, "server_count": band_counts[band]}
        for band in band_names
    ]
    return {
        "days": int(days),
        "bands": bands,
        "orphan_server_count": int(orphan_server_count),
        "stale_server_count": int(stale_server_count),
        "total_servers": int(len(rows)),
    }


@router.get("/ask-corpus/freshness-lag")
def ask_corpus_freshness_lag(
    days: int = Query(90, ge=0),
    db: Session = Depends(get_session),
) -> Dict[str, object]:
    return compute_freshness_lag(db, days)


if __name__ == "__main__":
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    AskCorpusDoc.__table__.create(engine)
    McpServerRegistry.__table__.create(engine)
    SessionLocal = sessionmaker(bind=engine)

    now = datetime.now(timezone.utc).replace(tzinfo=None)
    with SessionLocal() as session:
        session.add(
            McpServerRegistry(
                server_id="server-1",
                name="registered-server",
            )
        )
        session.add(
            AskCorpusDoc(
                server_id="server-1",
                snippet="fresh document",
                terms="fresh",
                content_hash="hash-1",
                indexed_at=now - timedelta(days=2),
            )
        )
        session.add(
            AskCorpusDoc(
                server_id="server-2",
                snippet="older document",
                terms="older",
                content_hash="hash-2",
                indexed_at=now - timedelta(days=60),
            )
        )
        session.add(
            AskCorpusDoc(
                server_id="server-3",
                snippet="stale document",
                terms="stale",
                content_hash="hash-3",
                indexed_at=now - timedelta(days=200),
            )
        )
        session.commit()

    test_app = FastAPI()

    def override_get_session():
        with SessionLocal() as session:
            yield session

    test_app.dependency_overrides[get_session] = override_get_session
    test_app.include_router(router)

    response = TestClient(test_app).get(
        "/api/ask-corpus/freshness-lag",
        params={"days": 90},
    )
    assert response.status_code == 200
    payload = response.json()
    assert sum(band["server_count"] for band in payload["bands"]) == 3
    assert sum(
        band["server_count"]
        for band in payload["bands"]
        if band["band"] == ">90d"
    ) == 1
    assert payload["orphan_server_count"] == 2
    print("PASS")