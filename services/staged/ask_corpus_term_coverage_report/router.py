"""ask_corpus_term_coverage_report.py -- ask-corpus term coverage report.

Pure, stdlib-only report logic over the ask-corpus index (summarize_corpus /
render_report) plus a thin read-only FastAPI route over the REAL app data layer
(app.db / app.models) -- no inline stubs, no duckdb, no network.

Route: GET /api/ask/corpus/term-coverage-report
"""
from __future__ import annotations

from collections import Counter
from datetime import datetime
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import AskCorpusDoc

router = APIRouter(prefix="/api", tags=["ask"])

TOP_TERMS_LIMIT = 50      # terms kept in the summary's term_frequency map
REPORT_TERMS_LIMIT = 20   # terms rendered in the markdown table


# ---------------------------------------------------------------- pure logic
def _flatten_terms(value: Any) -> List[str]:
    """Flatten a stored terms value (list of str, or field-scoped dict) to strings."""
    if value is None:
        return []
    if isinstance(value, bytes):
        try:
            value = value.decode("utf-8")
        except UnicodeDecodeError:
            return []
    if isinstance(value, str):
        return [value]
    if isinstance(value, dict):
        out: List[str] = []
        for item in value.values():
            out.extend(_flatten_terms(item))
        return out
    if isinstance(value, (list, tuple, set)):
        out = []
        for item in value:
            out.extend(_flatten_terms(item))
        return out
    return []


def _normalize_term(term: Any) -> str:
    """Lowercased + whitespace-trimmed term; empty terms are dropped."""
    if not isinstance(term, str):
        return ""
    return term.strip().lower()


def summarize_corpus(docs: List[dict]) -> dict:
    """Summarise an ask-corpus index. Pure: no DB, no network.

    docs: dicts with server_id (str), snippet (str), terms (list[str]),
    content_hash (str), indexed_at (ISO 8601 str or datetime).
    """
    doc_count = 0
    servers: Counter = Counter()
    term_counts: Counter = Counter()
    docs_without_terms = 0
    empty_snippet_docs = 0
    hash_counts: Counter = Counter()

    for doc in docs or []:
        if not isinstance(doc, dict):
            continue
        doc_count += 1

        server_id = doc.get("server_id")
        if server_id:
            servers[str(server_id)] += 1

        terms = [t for t in (_normalize_term(x) for x in _flatten_terms(doc.get("terms"))) if t]
        if not terms:
            docs_without_terms += 1
        term_counts.update(terms)

        snippet = doc.get("snippet")
        if not isinstance(snippet, str) or not snippet.strip():
            empty_snippet_docs += 1

        content_hash = doc.get("content_hash")
        if isinstance(content_hash, str) and content_hash.strip():
            hash_counts[content_hash.strip()] += 1

    term_frequency = {
        term: count
        for term, count in sorted(term_counts.items(), key=lambda kv: (-kv[1], kv[0]))
    }
    term_frequency = dict(list(term_frequency.items())[:TOP_TERMS_LIMIT])

    servers_with_multiple_docs = sum(1 for c in servers.values() if c > 1)
    duplicate_content_hash_docs = sum(c - 1 for c in hash_counts.values() if c > 1)

    return {
        "doc_count": doc_count,
        "server_count": len(servers),
        "term_count": len(term_counts),
        "term_frequency": term_frequency,
        "docs_without_terms": docs_without_terms,
        "empty_snippet_docs": empty_snippet_docs,
        "servers_with_multiple_docs": servers_with_multiple_docs,
        "duplicate_content_hash_docs": duplicate_content_hash_docs,
    }


def render_report(summary: dict) -> str:
    """Deterministic markdown table of the top 20 terms with counts."""
    summary = summary or {}
    freq = summary.get("term_frequency") or {}
    items = list(freq.items())[:REPORT_TERMS_LIMIT]
    lines = [
        "# Ask Corpus Term Coverage",
        "",
        f"- Docs: {summary.get('doc_count', 0)}",
        f"- Servers: {summary.get('server_count', 0)}",
        f"- Distinct terms: {summary.get('term_count', 0)}",
        f"- Docs without terms: {summary.get('docs_without_terms', 0)}",
        f"- Docs with empty snippet: {summary.get('empty_snippet_docs', 0)}",
        f"- Servers with multiple docs: {summary.get('servers_with_multiple_docs', 0)}",
        f"- Duplicate content_hash docs: {summary.get('duplicate_content_hash_docs', 0)}",
        "",
        "## Top terms",
        "",
    ]
    if not items:
        lines.append("_none_")
    else:
        lines.append("| term | count |")
        lines.append("| --- | --- |")
        for term, count in items:
            lines.append(f"| {term} | {count} |")
    return "\n".join(lines)


# ------------------------------------------------------------- data layer
def load_corpus_docs(db: Session) -> List[Dict[str, Any]]:
    """Read the ask-corpus index from the app Postgres."""
    rows = db.execute(select(AskCorpusDoc)).scalars().all()
    return [
        {
            "server_id": r.server_id,
            "snippet": r.snippet,
            "terms": r.terms,
            "content_hash": r.content_hash,
            "indexed_at": r.indexed_at,
        }
        for r in rows
    ]


class TermCoverageReport(BaseModel):
    doc_count: int
    server_count: int
    term_count: int
    term_frequency: Dict[str, int] = {}
    docs_without_terms: int
    empty_snippet_docs: int
    servers_with_multiple_docs: int
    duplicate_content_hash_docs: int
    markdown: Optional[str] = None


@router.get("/ask/corpus/term-coverage-report", response_model=TermCoverageReport)
def term_coverage_report(db: Session = Depends(get_session)) -> TermCoverageReport:
    """Retrieval-coverage summary of the ask-corpus index."""
    summary = summarize_corpus(load_corpus_docs(db))
    return TermCoverageReport(**summary, markdown=render_report(summary))


if __name__ == "__main__":
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool
    from app.models import Base

    corpus = [
        {"server_id": "srv-1", "snippet": "stripe payments api",
         "terms": ["Alpha", "beta ", " GAMMA"], "content_hash": "h1",
         "indexed_at": "2026-12-01T00:00:00+00:00"},
        {"server_id": "srv-2", "snippet": "no terms here",
         "terms": [], "content_hash": "h1", "indexed_at": "2026-12-01T00:00:00+00:00"},
        {"server_id": "srv-1", "snippet": "   ",
         "terms": ["alpha"], "content_hash": "h2", "indexed_at": "2026-12-01T00:00:00+00:00"},
        {"server_id": "srv-2", "snippet": "gamma beta docs",
         "terms": ["beta"], "content_hash": "h3", "indexed_at": "2026-12-01T00:00:00+00:00"},
    ]
    summary = summarize_corpus(corpus)
    assert summary["doc_count"] == 4, summary
    assert summary["server_count"] == 2, summary
    assert summary["term_count"] == 3, summary
    assert summary["docs_without_terms"] == 1, summary
    assert summary["empty_snippet_docs"] == 1, summary
    assert summary["duplicate_content_hash_docs"] == 1, summary
    assert summary["servers_with_multiple_docs"] == 2, summary
    assert summary["term_frequency"]["alpha"] == 2, summary
    assert summary["term_frequency"]["beta"] == 2, summary
    assert summary["term_frequency"]["gamma"] == 1, summary
    md = render_report(summary)
    assert "| alpha | 2 |" in md, md
    assert "alpha" in md, md

    empty = summarize_corpus([])
    assert empty["doc_count"] == 0 and empty["term_count"] == 0, empty
    assert "_none_" in render_report(empty), empty

    eng = create_engine("sqlite://", connect_args={"check_same_thread": False},
                        poolclass=StaticPool)
    Base.metadata.create_all(eng)
    TS = sessionmaker(bind=eng, autoflush=False, autocommit=False)
    s = TS()
    s.add(AskCorpusDoc(server_id="srv-1", snippet="alpha beta gamma",
                       terms={"name": ["alpha", "beta", "gamma"]}, content_hash="h1",
                       indexed_at=datetime(2026, 12, 1)))
    s.add(AskCorpusDoc(server_id="srv-2", snippet="", terms={"name": []},
                       content_hash="h2", indexed_at=datetime(2026, 12, 1)))
    s.commit()
    s.close()

    test_app = FastAPI()
    test_app.include_router(router)

    def _override_session():
        d = TS()
        try:
            yield d
        finally:
            d.close()

    test_app.dependency_overrides[get_session] = _override_session
    client = TestClient(test_app)
    r = client.get("/api/ask/corpus/term-coverage-report")
    assert r.status_code == 200, r.text
    j = r.json()
    assert j["doc_count"] == 2, j
    assert j["server_count"] == 2, j
    assert j["term_count"] == 3, j
    assert j["empty_snippet_docs"] == 1, j
    assert j["docs_without_terms"] == 1, j
    assert "alpha" in j["markdown"], j
    print("PASS")
