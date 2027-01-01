"""Terms-size profiling for the ask corpus index."""
from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any, Dict, List, Mapping

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import AskCorpusDoc


_BUCKET_LABELS = ("0", "1-5", "6-20", "21-50", "51+")


def _term_list(value: Any) -> List[Any]:
    """Return a JSON array as a list, treating null or invalid values as empty."""
    if value is None:
        return []
    if isinstance(value, list):
        return value
    if isinstance(value, str):
        try:
            decoded = json.loads(value)
        except (TypeError, ValueError, json.JSONDecodeError):
            return []
        return decoded if isinstance(decoded, list) else []
    return []


def _row_terms(row: Mapping[str, Any]) -> List[Any]:
    value = row.get("terms") if hasattr(row, "get") else None
    return _term_list(value)


def profile_corpus(rows: list[dict]) -> dict:
    """Compute the terms-size profile for ask corpus index rows."""
    servers = len(rows)
    buckets = {label: 0 for label in _BUCKET_LABELS}
    total_terms = 0
    distinct_terms = set()
    document_counts: Dict[str, int] = {}

    for row in rows:
        terms = _row_terms(row)
        count = len(terms)
        total_terms += count

        if count == 0:
            buckets["0"] += 1
        elif count <= 5:
            buckets["1-5"] += 1
        elif count <= 20:
            buckets["6-20"] += 1
        elif count <= 50:
            buckets["21-50"] += 1
        else:
            buckets["51+"] += 1

        document_terms = set()
        for term in terms:
            if term is None:
                continue
            term_text = str(term)
            distinct_terms.add(term_text)
            document_terms.add(term_text)

        for term in document_terms:
            document_counts[term] = document_counts.get(term, 0) + 1

    top_terms = [
        {"term": term, "documents": documents}
        for term, documents in sorted(
            document_counts.items(), key=lambda item: (-item[1], item[0])
        )[:25]
    ]

    return {
        "servers": servers,
        "total_terms": total_terms,
        "distinct_terms": len(distinct_terms),
        "buckets": [
            {"bucket": label, "servers": buckets[label]}
            for label in _BUCKET_LABELS
        ],
        "top_terms": top_terms,
        "generated_at": datetime.now(timezone.utc).isoformat(),
    }


def get_corpus_profile(db: Session) -> dict:
    """Read the real ask corpus index and compute its terms-size profile."""
    rows = db.execute(
        select(AskCorpusDoc.server_id, AskCorpusDoc.terms)
    ).all()
    return profile_corpus(
        [{"server_id": server_id, "terms": terms} for server_id, terms in rows]
    )


def get_terms_size_profile(db: Session) -> dict:
    """Compatibility alias for the corpus terms-size profile."""
    return get_corpus_profile(db)


if __name__ == "__main__":
    result = profile_corpus(
        [
            {"server_id": "one", "terms": None},
            {"server_id": "two", "terms": ["a", "b", "c"]},
            {"server_id": "three", "terms": [f"term-{i}" for i in range(12)]},
        ]
    )
    assert result["servers"] == 3
    assert result["distinct_terms"] >= 1
    assert sum(bucket["servers"] for bucket in result["buckets"]) == 3
    print("PASS")