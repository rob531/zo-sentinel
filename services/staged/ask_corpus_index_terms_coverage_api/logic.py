"""Terms coverage computation for the Ask corpus index."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any, Dict, List

from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import get_session
from app.models import AskCorpusDoc


def _term_count(value: Any) -> int:
    """Return the number of entries in a JSON-array terms value."""
    if value is None:
        return 0

    if isinstance(value, str):
        try:
            value = json.loads(value)
        except (TypeError, ValueError):
            return 0

    if isinstance(value, (list, tuple)):
        return len(value)

    return 0


def compute_terms_coverage(conn: Session) -> Dict[str, Any]:
    """Summarise terms-array population in the Ask corpus index."""
    rows = conn.execute(select(AskCorpusDoc.terms)).all()
    counts = [_term_count(row[0]) for row in rows]
    total = len(counts)
    with_terms = sum(1 for count in counts if count > 0)

    if total:
        term_count_min = min(counts)
        term_count_max = max(counts)
        term_count_mean = float(sum(counts)) / total
    else:
        term_count_min = 0
        term_count_max = 0
        term_count_mean = 0.0

    histogram_counts = {
        "0": 0,
        "1-2": 0,
        "3-5": 0,
        "6-10": 0,
        "11+": 0,
    }
    for count in counts:
        if count == 0:
            bucket = "0"
        elif count <= 2:
            bucket = "1-2"
        elif count <= 5:
            bucket = "3-5"
        elif count <= 10:
            bucket = "6-10"
        else:
            bucket = "11+"
        histogram_counts[bucket] += 1

    histogram: List[Dict[str, Any]] = [
        {"bucket": bucket, "count": count}
        for bucket, count in histogram_counts.items()
    ]

    return {
        "total": total,
        "with_terms": with_terms,
        "empty_terms": total - with_terms,
        "term_count_min": term_count_min,
        "term_count_max": term_count_max,
        "term_count_mean": term_count_mean,
        "histogram": histogram,
    }


def _self_test() -> None:
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    AskCorpusDoc.__table__.create(engine)
    session_factory = sessionmaker(bind=engine)

    with session_factory() as session:
        session.add_all(
            [
                AskCorpusDoc(
                    server_id="self-test-1",
                    content_hash="self-test-hash-1",
                    snippet="a",
                    terms=["a"],
                    indexed_at=datetime.now(timezone.utc),
                ),
                AskCorpusDoc(
                    server_id="self-test-2",
                    content_hash="self-test-hash-2",
                    snippet="abc",
                    terms=["a", "b", "c"],
                    indexed_at=datetime.now(timezone.utc),
                ),
                AskCorpusDoc(
                    server_id="self-test-3",
                    content_hash="self-test-hash-3",
                    snippet="empty",
                    terms=None,
                    indexed_at=datetime.now(timezone.utc),
                ),
            ]
        )
        session.commit()

    test_app = FastAPI()

    @test_app.get("/api/ask/terms-coverage")
    def terms_coverage(conn: Session = Depends(get_session)):
        return compute_terms_coverage(conn)

    def override_get_session():
        with session_factory() as session:
            yield session

    test_app.dependency_overrides[get_session] = override_get_session

    with TestClient(test_app) as client:
        response = client.get("/api/ask/terms-coverage")
        assert response.status_code == 200
        payload = response.json()
        assert payload["total"] == 3
        assert payload["with_terms"] == 2
        assert payload["empty_terms"] == 1
        assert payload["term_count_max"] == 3

    engine.dispose()
    print("PASS")


if __name__ == "__main__":
    _self_test()