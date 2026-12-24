"""logic.py -- corpus term statistics over the real application data layer."""
from __future__ import annotations

import json
from collections import Counter
from typing import Any, Dict, List

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import AskCorpusDoc


BUCKETS = ("1", "2-5", "6-10", "11-25", "26+")


def _parse_terms(value: Any) -> List[str]:
    """Parse the stored JSON terms array, returning an empty list when absent."""
    if value is None:
        return []
    if isinstance(value, (list, tuple)):
        raw = list(value)
    elif isinstance(value, (str, bytes, bytearray)):
        try:
            raw = json.loads(value)
        except (TypeError, ValueError, json.JSONDecodeError):
            return []
        if not isinstance(raw, list):
            return []
    else:
        return []

    return [str(term) for term in raw if term is not None]


def _bucket_for(count: int) -> str:
    if count == 1:
        return "1"
    if count <= 5:
        return "2-5"
    if count <= 10:
        return "6-10"
    if count <= 25:
        return "11-25"
    return "26+"


def corpus_terms_per_doc_distribution(db: Session) -> Dict[str, Any]:
    """Compute term-count distribution and the most common corpus terms."""
    rows = db.execute(select(AskCorpusDoc.terms)).all()

    total_docs = len(rows)
    docs_with_terms = 0
    total_terms = 0
    max_terms_per_doc = 0
    histogram = Counter({bucket: 0 for bucket in BUCKETS})
    term_doc_counts: Counter[str] = Counter()

    for (stored_terms,) in rows:
        terms = _parse_terms(stored_terms)
        term_count = len(terms)
        total_terms += term_count
        max_terms_per_doc = max(max_terms_per_doc, term_count)

        if term_count:
            docs_with_terms += 1
            histogram[_bucket_for(term_count)] += 1
            term_doc_counts.update(set(terms))

    average_terms_per_doc = total_terms / total_docs if total_docs else 0.0
    top_terms = [
        {"term": term, "docs": int(docs)}
        for term, docs in sorted(
            term_doc_counts.items(), key=lambda item: (-item[1], item[0])
        )[:20]
    ]

    return {
        "total_docs": total_docs,
        "docs_with_terms": docs_with_terms,
        "terms_per_doc_histogram": [
            {"bucket": bucket, "count": int(histogram[bucket])}
            for bucket in BUCKETS
        ],
        "avg_terms_per_doc": float(average_terms_per_doc),
        "max_terms_per_doc": int(max_terms_per_doc),
        "top_terms": top_terms,
    }


def compute_terms_per_doc_distribution(db: Session) -> Dict[str, Any]:
    """Compatibility name for callers of the service's computation layer."""
    return corpus_terms_per_doc_distribution(db)


def get_terms_per_doc_distribution(db: Session) -> Dict[str, Any]:
    """Compatibility name for callers of the service's computation layer."""
    return corpus_terms_per_doc_distribution(db)