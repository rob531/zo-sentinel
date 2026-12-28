"""logic.py -- the service's data/computation layer (one concern, one file)."""
from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, List

from fastapi import Depends, FastAPI
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import get_session
from app.models import AskCorpusDoc


def duplicate_content_hashes(db: Session) -> Dict[str, Any]:
    """Return duplicate corpus hashes and their server counts."""
    total_rows = int(
        db.execute(select(func.count()).select_from(AskCorpusDoc)).scalar() or 0
    )

    grouped = (
        select(
            AskCorpusDoc.content_hash.label("content_hash"),
            func.count().label("row_count"),
        )
        .where(AskCorpusDoc.content_hash.is_not(None))
        .group_by(AskCorpusDoc.content_hash)
        .having(func.count() > 1)
        .subquery()
    )

    duplicate_groups, duplicate_rows = db.execute(
        select(
            func.count(grouped.c.content_hash),
            func.coalesce(func.sum(grouped.c.row_count), 0),
        ).select_from(grouped)
    ).one()
    duplicate_groups = int(duplicate_groups or 0)
    duplicate_rows = int(duplicate_rows or 0)

    rows = db.execute(
        select(
            AskCorpusDoc.content_hash,
            func.count().label("row_count"),
            func.count(func.distinct(AskCorpusDoc.server_id)).label("server_count"),
        )
        .where(AskCorpusDoc.content_hash.is_not(None))
        .group_by(AskCorpusDoc.content_hash)
        .having(func.count() > 1)
        .order_by(
            func.count().desc(),
            AskCorpusDoc.content_hash.asc(),
        )
        .limit(100)
    ).all()

    hashes = [str(row.content_hash) for row in rows]
    sample_server_ids: Dict[str, List[str]] = {content_hash: [] for content_hash in hashes}

    if hashes:
        sample_rows = db.execute(
            select(AskCorpusDoc.content_hash, AskCorpusDoc.server_id)
            .where(AskCorpusDoc.content_hash.in_(hashes))
            .order_by(AskCorpusDoc.content_hash.asc(), AskCorpusDoc.server_id.asc())
        ).all()
        seen = {content_hash: set() for content_hash in hashes}
        for content_hash, server_id in sample_rows:
            key = str(content_hash)
            server = str(server_id)
            if server not in seen[key]:
                seen[key].add(server)
                sample_server_ids[key].append(server)

    groups = [
        {
            "content_hash": str(row.content_hash),
            "row_count": int(row.row_count),
            "server_count": int(row.server_count),
            "sample_server_ids": sample_server_ids[str(row.content_hash)],
        }
        for row in rows
    ]

    return {
        "total_rows": total_rows,
        "duplicate_groups": duplicate_groups,
        "duplicate_rows": duplicate_rows,
        "groups": groups,
    }


if __name__ == "__main__":
    from fastapi.testclient import TestClient

    test_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    AskCorpusDoc.__table__.create(test_engine)
    TestSession = sessionmaker(bind=test_engine)

    with TestSession() as session:
        indexed_at = datetime(2025, 1, 1)
        seed = [
            ("server-a", "snippet a", "shared-hash"),
            ("server-b", "snippet b", "shared-hash"),
            ("server-c", "snippet c", "hash-c"),
            ("server-d", "snippet d", "hash-d"),
            ("server-e", "snippet e", "hash-e"),
            ("server-f", "snippet f", "hash-f"),
        ]
        for server_id, snippet, content_hash in seed:
            session.add(
                AskCorpusDoc(
                    server_id=server_id,
                    snippet=snippet,
                    terms=[],
                    content_hash=content_hash,
                    indexed_at=indexed_at,
                )
            )
        session.commit()

    test_app = FastAPI()

    @test_app.get("/api/ask-corpus/duplicate-content-hashes")
    def duplicate_content_hashes_route(db: Session = Depends(get_session)):
        return duplicate_content_hashes(db)

    def override_get_session():
        with TestSession() as session:
            yield session

    test_app.dependency_overrides[get_session] = override_get_session

    response = TestClient(test_app).get("/api/ask-corpus/duplicate-content-hashes")
    assert response.status_code == 200
    payload = response.json()
    assert payload["duplicate_groups"] == 1
    assert payload["duplicate_rows"] == 2
    assert payload["groups"][0]["row_count"] == 2
    print("PASS")