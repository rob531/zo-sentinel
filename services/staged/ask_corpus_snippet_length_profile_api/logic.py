"""logic.py -- data/computation for ask_corpus_snippet_length_profile_api.

Provides a single pure function that operates over a SQLAlchemy Session.
The function aggregates information from the real ``AskCorpusDoc`` model
(the ``ask_corpus_index`` table) and returns a JSON‑serialisable profile.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from statistics import median
from typing import Dict, List

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import AskCorpusDoc


def _bucket_length(length: int) -> str:
    """Return the bucket label for a snippet length."""
    if length <= 200:
        return "0-200"
    if length <= 800:
        return "201-800"
    if length <= 2000:
        return "801-2000"
    return "2001+"


def ask_corpus_snippet_length_profile(db: Session) -> Dict:
    """
    Compute a profile of the ask‑corpus snippets.

    Returns a mapping with:
        - total: total number of indexed documents
        - length_buckets: mapping bucket → count
        - avg_terms_per_doc: average number of terms per document
        - empty_terms_docs: count of documents with an empty ``terms`` array
        - median_snippet_chars: median snippet length in characters
        - indexed_last_7d: number of documents indexed in the last 7 days
    """
    rows = db.execute(
        select(
            AskCorpusDoc.snippet,
            AskCorpusDoc.terms,
            AskCorpusDoc.indexed_at,
        )
    ).all()

    total = len(rows)
    length_buckets: Dict[str, int] = {"0-200": 0, "201-800": 0, "801-2000": 0, "2001+": 0}
    term_counts: List[int] = []
    empty_terms_docs = 0
    snippet_lengths: List[int] = []
    indexed_last_7d = 0

    cutoff = datetime.utcnow() - timedelta(days=7)

    for snippet, terms, indexed_at in rows:
        # snippet length
        snippet_len = len(snippet or "")
        bucket = _bucket_length(snippet_len)
        length_buckets[bucket] += 1
        snippet_lengths.append(snippet_len)

        # terms handling
        terms_list = terms or []
        term_len = len(terms_list)
        term_counts.append(term_len)
        if term_len == 0:
            empty_terms_docs += 1

        # recent indexing
        if indexed_at and indexed_at >= cutoff:
            indexed_last_7d += 1

    avg_terms_per_doc = (
        sum(term_counts) / total if total > 0 else 0.0
    )
    median_snippet_chars = (
        median(snippet_lengths) if snippet_lengths else 0.0
    )

    return {
        "total": total,
        "length_buckets": length_buckets,
        "avg_terms_per_doc": avg_terms_per_doc,
        "empty_terms_docs": empty_terms_docs,
        "median_snippet_chars": median_snippet_chars,
        "indexed_last_7d": indexed_last_7d,
    }


# --------------------------------------------------------------------------- #
# Self‑test (executed when running this file directly)
# --------------------------------------------------------------------------- #
if __name__ == "__main__":
    from fastapi import FastAPI, Depends
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    # ------------------------------------------------------------------- #
    # Create an in‑memory SQLite DB that mimics the real schema
    # ------------------------------------------------------------------- #
    TEST_ENGINE = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    # Create tables for the models we use
    AskCorpusDoc.__table__.metadata.create_all(TEST_ENGINE)

    TestSessionLocal = sessionmaker(bind=TEST_ENGINE, expire_on_commit=False)

    def get_test_session() -> Session:  # pragma: no cover
        with TestSessionLocal() as session:
            yield session

    # ------------------------------------------------------------------- #
    # Seed test data
    # ------------------------------------------------------------------- #
    now = datetime.utcnow()
    test_rows = [
        # server_id, snippet length, terms, indexed_at
        ("s1", "a" * 150, ["t1", "t2"], now),
        ("s2", "b" * 250, [], now - timedelta(days=2)),
        ("s3", "c" * 850, ["t1"], now - timedelta(days=10)),
        ("s4", "d" * 2500, ["t1", "t2", "t3"], now - timedelta(days=5)),
    ]

    with TestSessionLocal() as sess:
        for server_id, snippet, terms, indexed_at in test_rows:
            doc = AskCorpusDoc(
                server_id=server_id,
                snippet=snippet,
                terms=terms,
                indexed_at=indexed_at,
                content_hash=f"hash-{server_id}",
            )
            sess.add(doc)
        sess.commit()

        profile = ask_corpus_snippet_length_profile(sess)

    # ------------------------------------------------------------------- #
    # Expected values
    # ------------------------------------------------------------------- #
    expected = {
        "total": 4,
        "length_buckets": {"0-200": 1, "201-800": 1, "801-2000": 1, "2001+": 1},
        "avg_terms_per_doc": 1.5,
        "empty_terms_docs": 1,
        "median_snippet_chars": 550.0,
        "indexed_last_7d": 3,
    }

    assert profile["total"] == expected["total"]
    assert profile["length_buckets"] == expected["length_buckets"]
    assert abs(profile["avg_terms_per_doc"] - expected["avg_terms_per_doc"]) < 1e-9
    assert profile["empty_terms_docs"] == expected["empty_terms_docs"]
    assert (
        abs(profile["median_snippet_chars"] - expected["median_snippet_chars"]) < 1e-9
    )
    assert profile["indexed_last_7d"] == expected["indexed_last_7d"]

    print("PASS")