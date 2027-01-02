"""Data and computation layer for corpus terms-cardinality reporting."""

from __future__ import annotations

import json
from collections import Counter
from typing import Any

from fastapi import Depends
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import AskCorpusDoc


def _decode_terms(value: Any) -> list[Any]:
    if value is None:
        return []
    if isinstance(value, str):
        try:
            decoded = json.loads(value)
        except (TypeError, ValueError):
            return []
        return decoded if isinstance(decoded, list) else []
    if isinstance(value, (list, tuple)):
        return list(value)
    return []


def compute_terms_cardinality(rows: list[dict]) -> dict:
    """Compute cardinality bands, distinct terms, and per-term document counts."""
    band_counts = {"0": 0, "1-3": 0, "4-7": 0, "8-15": 0, "16+": 0}
    term_docs: Counter[str] = Counter()
    distinct_terms: set[str] = set()

    for row in rows:
        terms = _decode_terms(row.get("terms"))
        term_count = len(terms)

        if term_count == 0:
            band_counts["0"] += 1
        elif term_count <= 3:
            band_counts["1-3"] += 1
        elif term_count <= 7:
            band_counts["4-7"] += 1
        elif term_count <= 15:
            band_counts["8-15"] += 1
        else:
            band_counts["16+"] += 1

        document_terms: set[str] = set()
        for term in terms:
            if not isinstance(term, str):
                continue
            normalized = term.strip()
            if normalized:
                document_terms.add(normalized)

        term_docs.update(document_terms)
        distinct_terms.update(document_terms)

    bands = [
        {"band": band, "count": count}
        for band, count in band_counts.items()
    ]
    bands.append(
        {
            "band": "8+",
            "count": band_counts["8-15"] + band_counts["16+"],
        }
    )

    top_terms = [
        {"term": term, "docs": count}
        for term, count in sorted(
            term_docs.items(), key=lambda item: (-item[1], item[0])
        )
    ]

    return {
        "terms_count_bands": bands,
        "total_docs": len(rows),
        "distinct_terms": len(distinct_terms),
        "top_terms": top_terms,
    }


def query_terms_cardinality(db: Session = Depends(get_session)) -> dict:
    """Read corpus terms from the real application model and compute the rollup."""
    rows = db.execute(
        select(AskCorpusDoc.server_id, AskCorpusDoc.terms)
    ).all()
    return compute_terms_cardinality(
        [{"server_id": server_id, "terms": terms} for server_id, terms in rows]
    )


if __name__ == "__main__":
    sample_rows = [
        {"terms": []},
        {"terms": ["mcp"]},
        {"terms": ["mcp", "search"]},
        {"terms": ["mcp", "search", "corpus", "index"]},
        {"terms": ["mcp", "search", "corpus", "index", "terms",
                   "cardinality", "rollup", "document", "frequency"]},
    ]
    result = compute_terms_cardinality(sample_rows)
    bands = {item["band"]: item["count"] for item in result["terms_count_bands"]}
    assert result["total_docs"] == 5
    assert bands["0"] == 1
    assert bands["8+"] == 1
    assert result["top_terms"]
    print("PASS")