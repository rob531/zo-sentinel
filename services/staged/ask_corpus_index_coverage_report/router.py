# deps: requests
"""ask_corpus_index_coverage_report.py -- Ask Corpus index coverage report.

Quantifies how much of the live MCP registry is answerable via Ask Corpus
retrieval: how many registry servers have an `ask_corpus_index` row, the
coverage %, a per-registry-source breakdown, how many index rows are stale
(older than 30 days) and a sample of unindexed servers.

Data layer (read-only):
  * ask_corpus_index      -> write_service POST http://127.0.0.1:8772/query
  * mcp_server_registry   -> real app Postgres via `from app.db import get_session`
                             and `from app.models import McpServerRegistry`

No writes. No DROP / DELETE / TRUNCATE. No duckdb import. No network calls
other than 127.0.0.1:8772.
"""
from __future__ import annotations

import datetime
from typing import Any, Callable, Dict, List, Optional

import requests
from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.db import SessionLocal
from app.models import McpServerRegistry

router = APIRouter(prefix="/api/ask", tags=["ask-corpus"])

WRITE_SERVICE_QUERY_URL = "http://127.0.0.1:8772/query"
STALE_AFTER_DAYS = 30
MAX_SAMPLE = 20

_INDEX_SQL = (
    "SELECT server_id, LENGTH(snippet) AS snippet_length, terms, "
    "content_hash, indexed_at FROM ask_corpus_index"
)

QueryFn = Callable[[str], List[Dict[str, Any]]]


def _query(sql: str) -> List[Dict[str, Any]]:
    """Run a SELECT through the write_service query endpoint."""
    resp = requests.post(
        WRITE_SERVICE_QUERY_URL,
        json={"sql": sql, "params": []},
        timeout=10,
    )
    resp.raise_for_status()
    payload = resp.json()
    rows = payload.get("rows") if isinstance(payload, dict) else payload
    return [dict(r) for r in (rows or [])]


def _index_rows(query_fn: QueryFn) -> List[Dict[str, Any]]:
    """Fetch ask_corpus_index rows (server_id, snippet length, terms, hash, ts)."""
    return query_fn(_INDEX_SQL)


def _registry_rows(session: Session) -> List[Dict[str, Any]]:
    """Fetch registry rows (server_id, name, registry_source, risk_tier)."""
    rows = session.execute(
        select(
            McpServerRegistry.server_id,
            McpServerRegistry.name,
            McpServerRegistry.registry_source,
            McpServerRegistry.risk_tier,
        )
    ).mappings().all()
    return [dict(r) for r in rows]


def _iso_now() -> str:
    return datetime.datetime.now(datetime.timezone.utc).replace(microsecond=0).isoformat()


def _as_datetime(value: Any) -> Optional[datetime.datetime]:
    if value is None:
        return None
    if isinstance(value, datetime.datetime):
        return value if value.tzinfo else value.replace(tzinfo=datetime.timezone.utc)
    text = str(value).strip()
    if not text:
        return None
    try:
        parsed = datetime.datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=datetime.timezone.utc)


def _compute(
    index_rows: List[Dict[str, Any]],
    registry_rows: List[Dict[str, Any]],
) -> Dict[str, Any]:
    indexed_ids = {r["server_id"] for r in index_rows if r.get("server_id")}
    registry_ids = {r["server_id"] for r in registry_rows if r.get("server_id")}
    covered = indexed_ids & registry_ids

    registry_servers = len(registry_ids)
    indexed_servers = len(covered)
    coverage_pct = round(100.0 * indexed_servers / registry_servers, 2) if registry_servers else 0.0

    by_source: Dict[str, Dict[str, int]] = {}
    for row in registry_rows:
        sid = row.get("server_id")
        if not sid:
            continue
        source = row.get("registry_source") or "unknown"
        bucket = by_source.setdefault(source, {"indexed": 0, "registry": 0})
        bucket["registry"] += 1
        if sid in covered:
            bucket["indexed"] += 1

    cutoff = datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(days=STALE_AFTER_DAYS)
    stale_over_30d = 0
    for row in index_rows:
        indexed_at = _as_datetime(row.get("indexed_at"))
        if indexed_at is not None and indexed_at < cutoff:
            stale_over_30d += 1

    sample_unindexed = sorted(registry_ids - indexed_ids)[:MAX_SAMPLE]

    return {
        "indexed_servers": indexed_servers,
        "registry_servers": registry_servers,
        "coverage_pct": coverage_pct,
        "by_source": by_source,
        "stale_over_30d": stale_over_30d,
        "sample_unindexed": sample_unindexed,
        "generated_at": _iso_now(),
    }


def main(
    query_fn: Optional[QueryFn] = None,
    session: Optional[Session] = None,
) -> Dict[str, Any]:
    """Compute the corpus coverage report.

    `query_fn` is the write_service query seam (injectable for tests).
    `session` is the app DB session; when omitted one is opened from app.db.
    On any failure returns {'error': str} instead of raising.
    """
    query_fn = query_fn or _query
    own_session = session is None
    try:
        db = session if session is not None else SessionLocal()
        try:
            index_rows = _index_rows(query_fn)
            registry_rows = _registry_rows(db)
        finally:
            if own_session:
                db.close()
        return _compute(index_rows, registry_rows)
    except Exception as exc:  # noqa: BLE001 -- report failures, never raise
        return {"error": str(exc)}


def report() -> Dict[str, Any]:
    """Direct-import entrypoint: coverage report using the real data layer."""
    return main()


@router.get("/corpus/coverage-report")
def get_corpus_coverage_report(
    session: Session = Depends(get_session),
) -> Dict[str, Any]:
    """HTTP surface over the same report computation."""
    return main(session=session)


def _run_self_test() -> None:
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.models import Base

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    db = TestingSession()
    db.add(McpServerRegistry(server_id="srv1", name="Server One", registry_source="github"))
    db.add(McpServerRegistry(server_id="srv2", name="Server Two", registry_source="github"))
    db.add(McpServerRegistry(server_id="srv3", name="Server Three", registry_source="internal"))
    db.add(McpServerRegistry(server_id="srv4", name="Server Four", registry_source="internal"))
    db.add(McpServerRegistry(server_id="srv5", name="Server Five", registry_source="external"))
    db.commit()
    db.close()

    now = datetime.datetime.now(datetime.timezone.utc)
    old = now - datetime.timedelta(days=40)

    def _fake_query(sql: str) -> List[Dict[str, Any]]:
        return [
            {"server_id": "srv1", "snippet_length": 120, "terms": "one",
             "content_hash": "h1", "indexed_at": now.isoformat()},
            {"server_id": "srv2", "snippet_length": 90, "terms": "two",
             "content_hash": "h2", "indexed_at": old.isoformat()},
            {"server_id": "srv3", "snippet_length": 64, "terms": "three",
             "content_hash": "h3", "indexed_at": now.isoformat()},
        ]

    db = TestingSession()
    try:
        result = main(query_fn=_fake_query, session=db)
    finally:
        db.close()

    assert result["indexed_servers"] == 3, result
    assert result["registry_servers"] == 5, result
    assert result["coverage_pct"] == 60.0, result
    assert len(result["sample_unindexed"]) == 2, result
    assert result["stale_over_30d"] == 1, result
    assert result["by_source"]["github"] == {"indexed": 2, "registry": 2}, result
    assert result["by_source"]["internal"] == {"indexed": 1, "registry": 2}, result
    assert result["by_source"]["external"] == {"indexed": 0, "registry": 1}, result
    assert result["generated_at"], result

    app = FastAPI()
    app.include_router(router)

    def _override():
        d = TestingSession()
        try:
            yield d
        finally:
            d.close()

    app.dependency_overrides[get_session] = _override
    import sys

    self_mod = sys.modules[__name__]
    original_query = self_mod._query
    self_mod._query = _fake_query
    try:
        client = TestClient(app)
        resp = client.get("/api/ask/corpus/coverage-report")
        assert resp.status_code == 200, resp.text
        body = resp.json()
        print("BODY", body)
        assert body["indexed_servers"] == 3, body
        assert body["registry_servers"] == 5, body
        assert body["coverage_pct"] == 60.0, body
    finally:
        self_mod._query = original_query

    def _boom(sql: str) -> List[Dict[str, Any]]:
        raise RuntimeError("write_service unavailable")

    db = TestingSession()
    try:
        failed = main(query_fn=_boom, session=db)
    finally:
        db.close()
    assert "error" in failed, failed


if __name__ == "__main__":
    try:
        _run_self_test()
    except Exception as exc:  # noqa: BLE001 -- FAIL LOUD
        print(f"FAIL: {exc!r}")
        raise SystemExit(1)
    print("PASS")
