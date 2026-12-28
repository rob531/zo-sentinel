"""logic.py -- data/computation for ask_corpus_duplicate_snippet_report service.

Provides a pure function that operates on a SQLAlchemy Session and returns a
dictionary matching the service contract. Mirrors the exemplar pattern:
import the real data layer (app.db / app.models) and avoid any stub models.
"""

from __future__ import annotations

from datetime import datetime
from typing import Dict, List

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import AskCorpusDoc


def duplicate_snippet_report(db: Session) -> Dict:
    """Return statistics about duplicated content_hash values in AskCorpusDoc.

    The result shape matches the API contract:
        {
            "distinct_hashes": int,
            "duplicated_hashes": int,
            "duplicate_row_share": float,
            "top_duplicates": [
                {
                    "content_hash": str,
                    "server_ids": [str, ...],
                    "count": int,
                },
                ...
            ],
        }
    """
    # total number of rows
    total_rows = db.execute(select(func.count()).select_from(AskCorpusDoc)).scalar_one()

    # counts per content_hash
    hash_counts = db.execute(
        select(AskCorpusDoc.content_hash, func.count().label("cnt"))
        .group_by(AskCorpusDoc.content_hash)
    ).all()

    distinct_hashes = len(hash_counts)

    duplicated = [(h, c) for h, c in hash_counts if c > 1]
    duplicated_hashes = len(duplicated)
    duplicated_rows = sum(c for _, c in duplicated)

    duplicate_row_share = duplicated_rows / total_rows if total_rows else 0.0

    # top 20 duplicated hashes by count (descending)
    top_sorted = sorted(duplicated, key=lambda x: x[1], reverse=True)[:20]
    top_hashes = [h for h, _ in top_sorted]

    # map each top hash to its server_ids
    server_rows = db.execute(
        select(AskCorpusDoc.content_hash, AskCorpusDoc.server_id).where(
            AskCorpusDoc.content_hash.in_(top_hashes)
        )
    ).all()
    hash_to_servers: Dict[str, List[str]] = {h: [] for h in top_hashes}
    for h, sid in server_rows:
        hash_to_servers[h].append(sid)

    top_duplicates = [
        {"content_hash": h, "server_ids": hash_to_servers[h], "count": cnt}
        for h, cnt in top_sorted
    ]

    return {
        "distinct_hashes": distinct_hashes,
        "duplicated_hashes": duplicated_hashes,
        "duplicate_row_share": duplicate_row_share,
        "top_duplicates": top_duplicates,
    }


# --------------------------------------------------------------------------- #
# Self‑test --------------------------------------------------------------- #
# --------------------------------------------------------------------------- #
if __name__ == "__main__":
    from fastapi import FastAPI, Depends
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    # Build an in‑memory SQLite DB that mirrors the real models
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    # Import the declarative base used by the real models
    from app.db import Base  # type: ignore

    Base.metadata.create_all(engine)

    TestSessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    def get_test_session() -> Session:  # pragma: no cover
        db = TestSessionLocal()
        try:
            yield db
        finally:
            db.close()

    # Seed the DB with four rows, one duplicated content_hash across two servers
    with TestSessionLocal() as db:
        rows = [
            AskCorpusDoc(
                server_id="srv-1",
                snippet="snippet A",
                terms={},
                content_hash="hash-dup",
                indexed_at=datetime.utcnow(),
            ),
            AskCorpusDoc(
                server_id="srv-2",
                snippet="snippet B",
                terms={},
                content_hash="hash-dup",
                indexed_at=datetime.utcnow(),
            ),
            AskCorpusDoc(
                server_id="srv-3",
                snippet="snippet C",
                terms={},
                content_hash="hash-unique-1",
                indexed_at=datetime.utcnow(),
            ),
            AskCorpusDoc(
                server_id="srv-4",
                snippet="snippet D",
                terms={},
                content_hash="hash-unique-2",
                indexed_at=datetime.utcnow(),
            ),
        ]
        db.add_all(rows)
        db.commit()

        result = duplicate_snippet_report(db)

    assert result["duplicated_hashes"] == 1, "expected exactly one duplicated hash"
    top_hashes = {item["content_hash"] for item in result["top_duplicates"]}
    assert "hash-dup" in top_hashes, "known duplicated hash missing from top list"
    dup_entry = next(item for item in result["top_duplicates"] if item["content_hash"] == "hash-dup")
    assert set(dup_entry["server_ids"]) == {"srv-1", "srv-2"}, "server_id list mismatch"

    print("PASS")