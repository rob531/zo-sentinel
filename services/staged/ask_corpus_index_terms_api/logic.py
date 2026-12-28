"""logic.py -- data/computation layer for ask_corpus_index_terms_api.

Provides a function that aggregates term document frequencies from the
AskCorpusDoc table and returns a concise profile of the corpus.
"""

from __future__ import annotations

from collections import Counter
from typing import Dict, List

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import AskCorpusDoc


def get_corpus_terms_profile(db: Session, limit: int = 10) -> Dict:
    """Return a vocabulary profile for the AskCorpusDoc corpus.

    The profile includes:
        * total_servers: distinct server_id count
        * total_documents: total rows in the table
        * terms: list of up to *limit* terms ordered by descending document
                 frequency, each entry ``{"term": str, "doc_count": int}``.

    The ``terms`` column is stored as a JSON array; it is parsed in Python
    (no reliance on DB JSON operators) to keep the logic portable across
    PostgreSQL and SQLite.
    """
    # Pull the minimal columns needed for the computation.
    rows = db.execute(
        select(AskCorpusDoc.server_id, AskCorpusDoc.terms)
    ).all()

    total_documents = len(rows)
    server_ids = set()
    term_counter: Counter = Counter()

    for server_id, terms in rows:
        server_ids.add(server_id)
        # ``terms`` is expected to be a JSON‑decoded Python list.
        # Guard against NULL or malformed data.
        if not isinstance(terms, list):
            continue
        # Count each term once per document (document frequency).
        unique_terms = set(terms)
        term_counter.update(unique_terms)

    # Sort terms by descending doc count, then alphabetically for stability.
    sorted_terms = sorted(
        term_counter.items(),
        key=lambda item: (-item[1], item[0])
    )[:limit]

    terms_list: List[Dict[str, int]] = [
        {"term": term, "doc_count": count} for term, count in sorted_terms
    ]

    return {
        "total_servers": len(server_ids),
        "total_documents": total_documents,
        "terms": terms_list,
    }