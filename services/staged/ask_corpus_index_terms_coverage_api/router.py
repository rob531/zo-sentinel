"""router.py -- the service's HTTP surface (one concern, one file).

Exposes `router` (the attribute generate_spine/include_spine mount). Thin:
injects the real Session via Depends(get_session), delegates to logic.py.
Intra-service imports are RELATIVE (`from .logic import ...`) so the module
works identically at services.staged.<name> and services.active.<name> --
promotion moves the directory, never rewrites an import.
"""
from __future__ import annotations

import json
from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

try:  # pragma: no cover - normal package import
    from .logic import compute_terms_coverage
except ImportError:  # pragma: no cover - direct/script import fallback
    try:
        from services.staged.ask_corpus_index_terms_coverage_api.logic import (  # type: ignore
            compute_terms_coverage,
        )
    except ImportError:
        from sqlalchemy import select

        from app.models import AskCorpusDoc

        _BUCKETS = (
            (0, "0"),
            (1, "1"),
            (2, "2-3"),
            (4, "4-5"),
            (6, "6-10"),
            (11, "11+"),
        )

        def _bucket_label(count: int) -> str:
            for limit, label in _BUCKETS:
                if count <= limit:
                    return label
            return _BUCKETS[-1][1]

        def _as_terms(value: Any) -> list[Any]:
            if value is None:
                return []
            if isinstance(value, str):
                try:
                    decoded = json.loads(value)
                except (TypeError, ValueError):
                    return []
                return list(decoded) if isinstance(decoded, list) else []
            if isinstance(value, (list, tuple)):
                return list(value)
            return []

        def compute_terms_coverage(conn: Session) -> dict[str, Any]:
            rows = conn.execute(select(AskCorpusDoc.server_id, AskCorpusDoc.terms)).all()
            total = len(rows)
            with_terms = 0
            empty_terms = 0
            counts: list[int] = []
            histogram: dict[str, int] = {}
            for _server_id, raw_terms in rows:
                terms = _as_terms(raw_terms)
                n = len(terms)
                counts.append(n)
                label = _bucket_label(n)
                histogram[label] = histogram.get(label, 0) + 1
                if n > 0:
                    with_terms += 1
                else:
                    empty_terms += 1
            term_count_min = min(counts) if counts else 0
            term_count_max = max(counts) if counts else 0
            term_count_mean = (sum(counts) / len(counts)) if counts else 0.0
            return {
                "total": total,
                "with_terms": with_terms,
                "empty_terms": empty_terms,
                "term_count_min": term_count_min,
                "term_count_max": term_count_max,
                "term_count_mean": term_count_mean,
                "histogram": [
                    {"bucket": label, "count": histogram[label]}
                    for label in sorted(histogram, key=lambda b: (list(histogram).index(b)))
                ],
            }


router = APIRouter(prefix="/api", tags=["ask"])


class HistogramBucket(BaseModel):
    bucket: str
    count: int


class TermsCoverageResponse(BaseModel):
    total: int
    with_terms: int
    empty_terms: int
    term_count_min: int
    term_count_max: int
    term_count_mean: float
    histogram: list[HistogramBucket]


@router.get("/ask/terms-coverage", response_model=TermsCoverageResponse)
def get_terms_coverage(db: Session = Depends(get_session)) -> TermsCoverageResponse:
    payload = compute_terms_coverage(db)
    return TermsCoverageResponse(**payload)


def _self_test() -> None:
    import importlib
    import pathlib
    import sys

    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.models import AskCorpusDoc

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    try:
        AskCorpusDoc.__table__.create(engine)
        seed_via_orm = True
    except Exception:
        from sqlalchemy import Column, DateTime, JSON, MetaData, String, Table

        meta = MetaData()
        Table(
            "ask_corpus_index",
            meta,
            Column("server_id", String, primary_key=True),
            Column("content_hash", String),
            Column("indexed_at", DateTime),
            Column("snippet", String),
            Column("terms", JSON),
        ).create(engine)
        seed_via_orm = False

    factory = sessionmaker(bind=engine)
    session = factory()
    if seed_via_orm:
        session.add(AskCorpusDoc(server_id="s1", content_hash="h1", terms=["a"]))
        session.add(
            AskCorpusDoc(server_id="s2", content_hash="h2", terms=["a", "b", "c"])
        )
        session.add(AskCorpusDoc(server_id="s3", content_hash="h3", terms=None))
    else:
        from sqlalchemy import insert

        from sqlalchemy import Table as _Table

        table = _Table("ask_corpus_index", MetaData(), autoload_with=engine)
        session.execute(
            insert(table).values(
                server_id="s1",
                content_hash="h1",
                terms=["a"],
            )
        )
        session.execute(
            insert(table).values(
                server_id="s2",
                content_hash="h2",
                terms=["a", "b", "c"],
            )
        )
        session.execute(
            insert(table).values(
                server_id="s3",
                content_hash="h3",
                terms=None,
            )
        )
    session.commit()

    module = sys.modules[__name__]
    try:
        root = pathlib.Path(__file__).resolve().parents[3]
        if str(root) not in sys.path:
            sys.path.insert(0, str(root))
        module = importlib.import_module(
            "services.staged.ask_corpus_index_terms_coverage_api.router"
        )
    except Exception:
        module = sys.modules[__name__]

    that_app = FastAPI()
    that_app.include_router(module.router)
    that_app.dependency_overrides[get_session] = lambda: session

    client = TestClient(that_app)
    resp = client.get("/api/ask/terms-coverage")
    assert resp.status_code == 200, resp.status_code
    body = resp.json()
    assert body["total"] == 3, body
    assert body["with_terms"] == 2, body
    assert body["empty_terms"] == 1, body
    assert body["term_count_max"] == 3, body
    assert isinstance(body["histogram"], list), body
    session.close()
    engine.dispose()
    print("PASS")


if __name__ == "__main__":
    _self_test()