"""logic.py -- data/computation for ask_corpus_duplicate_content_ratio service.

Provides a pure function that operates on a SQLAlchemy Session. The FastAPI
router can depend on ``get_session`` and call this function, keeping the
router thin and testable.
"""
from __future__ import annotations

from typing import Dict, List

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import AskCorpusDoc


def duplicate_content_ratio(db: Session) -> Dict[str, object]:
    """Compute duplicate‑content statistics for the ``ask_corpus_index`` table.

    Returns a mapping with:
        - total_rows: total number of rows in the table
        - duplicate_groups: number of distinct ``content_hash`` values that appear
          on more than one row
        - duplicate_rows: total rows that belong to any duplicate group
        - duplicate_servers: distinct ``server_id`` values inside duplicate groups
        - duplicate_ratio: ``duplicate_rows / total_rows`` (0.0 when ``total_rows`` is 0)
        - top_hashes: list (max 10) of the largest duplicate groups ordered by
          row count descending then ``content_hash`` ascending. Each entry is a
          dict with keys ``content_hash``, ``rows`` and ``servers``.
    """
    # total rows
    total_rows = db.scalar(select(func.count()).select_from(AskCorpusDoc)) or 0

    # groups with more than one row
    group_stmt = (
        select(
            AskCorpusDoc.content_hash,
            func.count().label("rows"),
            func.count(func.distinct(AskCorpusDoc.server_id)).label("servers"),
        )
        .group_by(AskCorpusDoc.content_hash)
        .having(func.count() > 1)
        .order_by(func.count().desc(), AskCorpusDoc.content_hash.asc())
    )
    group_rows = db.execute(group_stmt).all()

    duplicate_groups = len(group_rows)
    duplicate_rows = sum(r[1] for r in group_rows)

    # distinct servers across all duplicate groups
    duplicate_servers = 0
    if duplicate_groups:
        duplicate_hashes = [r[0] for r in group_rows]
        dup_srv_stmt = select(
            func.count(func.distinct(AskCorpusDoc.server_id))
        ).where(AskCorpusDoc.content_hash.in_(duplicate_hashes))
        duplicate_servers = db.scalar(dup_srv_stmt) or 0

    duplicate_ratio = (
        duplicate_rows / total_rows if total_rows else 0.0
    )

    top_hashes: List[Dict[str, object]] = [
        {"content_hash": r[0], "rows": r[1], "servers": r[2]}
        for r in group_rows[:10]
    ]

    return {
        "total_rows": total_rows,
        "duplicate_groups": duplicate_groups,
        "duplicate_rows": duplicate_rows,
        "duplicate_servers": duplicate_servers,
        "duplicate_ratio": duplicate_ratio,
        "top_hashes": top_hashes,
    }


# --------------------------------------------------------------------------- #
# Self‑test --------------------------------------------------------------- #
# --------------------------------------------------------------------------- #
if __name__ == "__main__":
    from datetime import datetime

    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    from app.db import Base

    # In‑memory SQLite for the self‑test
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    SessionLocal = sessionmaker(bind=engine)
    db = SessionLocal()

    # Seed five rows: one hash appears twice, another appears three times
    seed = [
        AskCorpusDoc(
            server_id="s1",
            snippet="snippet 1",
            terms="term1",
            content_hash="hash_dup2",
            indexed_at=datetime.utcnow(),
        ),
        AskCorpusDoc(
            server_id="s2",
            snippet="snippet 2",
            terms="term2",
            content_hash="hash_dup2",
            indexed_at=datetime.utcnow(),
        ),
        AskCorpusDoc(
            server_id="s3",
            snippet="snippet 3",
            terms="term3",
            content_hash="hash_dup3",
            indexed_at=datetime.utcnow(),
        ),
        AskCorpusDoc(
            server_id="s4",
            snippet="snippet 4",
            terms="term4",
            content_hash="hash_dup3",
            indexed_at=datetime.utcnow(),
        ),
        AskCorpusDoc(
            server_id="s5",
            snippet="snippet 5",
            terms="term5",
            content_hash="hash_dup3",
            indexed_at=datetime.utcnow(),
        ),
    ]
    db.add_all(seed)
    db.commit()

    result = duplicate_content_ratio(db)

    assert result["total_rows"] == 5
    assert result["duplicate_groups"] == 2
    assert result["duplicate_rows"] == 5
    assert 0.0 <= result["duplicate_ratio"] <= 1.0
    assert result["top_hashes"][0]["rows"] == 3
    print("PASS")