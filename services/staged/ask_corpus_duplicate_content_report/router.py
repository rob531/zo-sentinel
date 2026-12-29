# deps: fastapi, sqlalchemy
"""ask_corpus_duplicate_content_report.py -- duplicate-content report over the ask corpus.

The ask corpus index (ask_corpus_index) stores one snippet + term index per scored
server. Servers whose documentation is byte-identical produce the same content_hash,
which crowds retrieval results. This module groups the index by content_hash and
reports how much of the corpus is duplicated.

Pure analysis lives in `analyze_duplicates(rows)` / `duplicate_groups(rows)`; the
router reads the real table (app.db / app.models) and feeds those rows to it.
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import AskCorpusDoc

router = APIRouter(prefix="/api/ask-corpus", tags=["ask-corpus"])

MAX_SCAN_ROWS = 5000


def _hash_of(row: Any) -> str:
    """Normalised content_hash of one row ("" when the row carries no usable hash)."""
    if not isinstance(row, dict):
        return ""
    value = row.get("content_hash")
    if value is None:
        return ""
    if not isinstance(value, str):
        value = str(value)
    return value.strip()


def _server_of(row: Any) -> str:
    if not isinstance(row, dict):
        return ""
    value = row.get("server_id")
    if value is None:
        return ""
    if not isinstance(value, str):
        value = str(value)
    return value.strip()


def duplicate_groups(rows: list[dict]) -> list[dict]:
    """Group rows by content_hash and return only the groups holding MORE THAN ONE doc.

    Each group: content_hash, doc_count, server_count, server_ids (sorted),
    sample_snippet. Ordered by doc_count desc, then content_hash asc.
    Rows without a usable content_hash are skipped.
    """
    buckets: Dict[str, Dict[str, Any]] = {}
    for row in rows or []:
        content_hash = _hash_of(row)
        if not content_hash:
            continue
        bucket = buckets.get(content_hash)
        if bucket is None:
            bucket = {"content_hash": content_hash, "doc_count": 0,
                      "server_ids": set(), "sample_snippet": ""}
            buckets[content_hash] = bucket
        bucket["doc_count"] += 1
        server_id = _server_of(row)
        if server_id:
            bucket["server_ids"].add(server_id)
        if not bucket["sample_snippet"] and isinstance(row, dict):
            snippet = row.get("snippet")
            if snippet is not None and str(snippet).strip():
                bucket["sample_snippet"] = str(snippet)

    groups = []
    for bucket in buckets.values():
        if bucket["doc_count"] <= 1:
            continue
        server_ids = sorted(bucket["server_ids"])
        groups.append({
            "content_hash": bucket["content_hash"],
            "doc_count": bucket["doc_count"],
            "server_count": len(server_ids),
            "server_ids": server_ids,
            "sample_snippet": bucket["sample_snippet"],
        })
    groups.sort(key=lambda g: (-g["doc_count"], g["content_hash"]))
    return groups


def analyze_duplicates(rows: list[dict]) -> dict:
    """Duplicate-content summary for the ask corpus index.

    total_docs counts the docs that carry a usable content_hash (rows with an
    empty/NULL hash are skipped and reported as unhashable_docs).
    duplicate_share = duplicate_docs / total_docs, rounded to 4dp (0.0 when
    total_docs == 0).
    """
    rows = list(rows or [])
    unhashable = sum(1 for row in rows if not _hash_of(row))
    total_docs = len(rows) - unhashable
    groups = duplicate_groups(rows)
    duplicate_docs = sum(g["doc_count"] for g in groups)
    duplicate_share = round(duplicate_docs / total_docs, 4) if total_docs else 0.0
    return {
        "total_docs": total_docs,
        "duplicate_groups": len(groups),
        "duplicate_docs": duplicate_docs,
        "duplicate_share": duplicate_share,
        "unhashable_docs": unhashable,
        "groups": groups,
    }


class DuplicateGroup(BaseModel):
    content_hash: str
    doc_count: int
    server_count: int
    server_ids: List[str] = Field(default_factory=list)
    sample_snippet: str = ""


class DuplicateContentReport(BaseModel):
    total_docs: int
    duplicate_groups: int
    duplicate_docs: int
    duplicate_share: float
    unhashable_docs: int
    groups: List[DuplicateGroup] = Field(default_factory=list)


def load_corpus_rows(db: Session, limit: int = MAX_SCAN_ROWS) -> List[Dict[str, Any]]:
    """Read the ask corpus index rows the analysis consumes."""
    limit = max(1, min(int(limit), MAX_SCAN_ROWS))
    stmt = (
        select(
            AskCorpusDoc.server_id,
            AskCorpusDoc.snippet,
            AskCorpusDoc.terms,
            AskCorpusDoc.content_hash,
            AskCorpusDoc.indexed_at,
        )
        .order_by(AskCorpusDoc.server_id)
        .limit(limit)
    )
    out: List[Dict[str, Any]] = []
    for server_id, snippet, terms, content_hash, indexed_at in db.execute(stmt).all():
        out.append({
            "server_id": server_id,
            "snippet": snippet,
            "terms": terms,
            "content_hash": content_hash,
            "indexed_at": indexed_at.isoformat() if indexed_at else None,
        })
    return out


@router.get("/duplicate-content-report", response_model=DuplicateContentReport,
            name="ask_corpus_duplicate_content_report")
def duplicate_content_report(limit: int = MAX_SCAN_ROWS,
                              db: Session = Depends(get_session)) -> DuplicateContentReport:
    """Duplicate-content report for the ask corpus index."""
    return DuplicateContentReport(**analyze_duplicates(load_corpus_rows(db, limit)))


if __name__ == "__main__":  # CI-safe self-test: real imports, SQLite via dependency override
    from datetime import datetime
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool
    from app.models import Base

    # --- pure-function contract over the three fixtures -------------------
    fixture_rows = [
        {"server_id": "srv-b", "content_hash": "hash-dup", "snippet": "shared doc",
         "terms": ["a"], "indexed_at": "2025-01-01T00:00:00Z"},
        {"server_id": "srv-a", "content_hash": "hash-dup", "snippet": "shared doc",
         "terms": ["a"], "indexed_at": "2025-01-01T00:00:00Z"},
        {"server_id": "srv-c", "content_hash": "hash-unique", "snippet": "own doc",
         "terms": ["b"], "indexed_at": "2025-01-02T00:00:00Z"},
        {"server_id": "srv-d", "content_hash": "", "snippet": "no hash",
         "terms": ["c"], "indexed_at": "2025-01-03T00:00:00Z"},
    ]
    report = analyze_duplicates(fixture_rows)
    assert report["total_docs"] == 3, report
    assert report["duplicate_groups"] == 1, report
    assert report["duplicate_docs"] == 2, report
    assert report["unhashable_docs"] == 1, report
    assert report["duplicate_share"] == 0.6667, report
    assert report["groups"][0]["content_hash"] == "hash-dup", report
    assert report["groups"][0]["doc_count"] == 2, report
    assert report["groups"][0]["server_count"] == 2, report
    assert report["groups"][0]["server_ids"] == ["srv-a", "srv-b"], report
    assert report["groups"][0]["sample_snippet"] == "shared doc", report
    assert analyze_duplicates([])["duplicate_share"] == 0.0
    assert analyze_duplicates([])["total_docs"] == 0

    # --- real data layer: ask_corpus_index rows through the router -------
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False},
                        poolclass=StaticPool)
    Base.metadata.create_all(eng)
    TS = sessionmaker(bind=eng, autoflush=False, autocommit=False)
    s = TS()
    s.add(AskCorpusDoc(server_id="srv1", snippet="doc one", terms=["a"],
                       content_hash="h1", indexed_at=datetime(2025, 1, 1)))
    s.add(AskCorpusDoc(server_id="srv2", snippet="doc two", terms=["b"],
                       content_hash="h1", indexed_at=datetime(2025, 1, 2)))
    s.add(AskCorpusDoc(server_id="srv3", snippet="doc three", terms=["c"],
                       content_hash="h2", indexed_at=datetime(2025, 1, 3)))
    s.add(AskCorpusDoc(server_id="srv4", snippet="doc four", terms=["d"],
                       content_hash=None, indexed_at=datetime(2025, 1, 4)))
    s.commit(); s.close()

    app = FastAPI()
    app.include_router(router)

    def _override_session():
        d = TS()
        try:
            yield d
        finally:
            d.close()

    app.dependency_overrides[get_session] = _override_session
    client = TestClient(app)
    r = client.get("/api/ask-corpus/duplicate-content-report")
    assert r.status_code == 200, r.text
    j = r.json()
    assert j["total_docs"] == 3, j
    assert j["duplicate_groups"] == 1, j
    assert j["duplicate_docs"] == 2, j
    assert j["unhashable_docs"] == 1, j
    assert j["duplicate_share"] == 0.6667, j
    assert j["groups"][0]["server_ids"] == ["srv1", "srv2"], j
    print("PASS")
