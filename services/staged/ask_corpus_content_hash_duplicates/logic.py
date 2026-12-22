"""logic.py -- the service's data/computation layer for duplicate corpus hashes."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Dict, List, Set

from fastapi import Depends, FastAPI
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.db import get_session
from app.models import AskCorpusDoc


def duplicate_hash_report(db: Session) -> Dict[str, object]:
    """Return duplicate content hashes and their server coverage."""
    grouped = db.execute(
        select(
            AskCorpusDoc.content_hash,
            func.count().label("occurrence_count"),
            func.count(func.distinct(AskCorpusDoc.server_id)).label(
                "distinct_servers"
            ),
        )
        .where(AskCorpusDoc.content_hash.is_not(None))
        .group_by(AskCorpusDoc.content_hash)
        .having(func.count() > 1)
        .order_by(AskCorpusDoc.content_hash)
    ).all()

    duplicate_hashes = [row.content_hash for row in grouped]
    servers_by_hash: Dict[str, Set[str]] = {
        content_hash: set() for content_hash in duplicate_hashes
    }

    if duplicate_hashes:
        server_rows = db.execute(
            select(AskCorpusDoc.content_hash, AskCorpusDoc.server_id).where(
                AskCorpusDoc.content_hash.in_(duplicate_hashes)
            )
        ).all()
        for content_hash, server_id in server_rows:
            if content_hash is not None and server_id is not None:
                servers_by_hash[content_hash].add(str(server_id))

    groups: List[Dict[str, object]] = []
    for row in grouped:
        content_hash = row.content_hash
        server_ids = sorted(servers_by_hash[content_hash], key=str)
        groups.append(
            {
                "content_hash": content_hash,
                "count": int(row.occurrence_count),
                "server_ids": server_ids,
                "distinct_servers": len(server_ids),
            }
        )

    return {
        "duplicate_groups": len(groups),
        "duplicated_rows": sum(int(group["count"]) for group in groups),
        "groups": groups,
    }


def compute_duplicate_hashes(db: Session) -> Dict[str, object]:
    """Compatibility name for callers of the duplicate-hash computation."""
    return duplicate_hash_report(db)


def find_duplicate_hashes(db: Session) -> Dict[str, object]:
    """Compatibility name for callers of the duplicate-hash computation."""
    return duplicate_hash_report(db)


if __name__ == "__main__":
    from fastapi.testclient import TestClient

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    AskCorpusDoc.__table__.create(engine)
    from sqlalchemy.orm import sessionmaker

    SessionLocal = sessionmaker(bind=engine)
    indexed_at = datetime.now(timezone.utc)

    with SessionLocal() as db:
        db.add_all(
            [
                AskCorpusDoc(
                    server_id="server-1",
                    snippet="one",
                    terms="alpha",
                    content_hash="hash-a",
                    indexed_at=indexed_at,
                ),
                AskCorpusDoc(
                    server_id="server-2",
                    snippet="two",
                    terms="beta",
                    content_hash="hash-a",
                    indexed_at=indexed_at,
                ),
                AskCorpusDoc(
                    server_id="server-3",
                    snippet="three",
                    terms="gamma",
                    content_hash="hash-a",
                    indexed_at=indexed_at,
                ),
                AskCorpusDoc(
                    server_id="server-4",
                    snippet="four",
                    terms="delta",
                    content_hash="hash-b",
                    indexed_at=indexed_at,
                ),
                AskCorpusDoc(
                    server_id="server-5",
                    snippet="five",
                    terms="epsilon",
                    content_hash="hash-b",
                    indexed_at=indexed_at,
                ),
                AskCorpusDoc(
                    server_id="server-6",
                    snippet="six",
                    terms="zeta",
                    content_hash="hash-c",
                    indexed_at=indexed_at,
                ),
            ]
        )
        db.commit()

    test_app = FastAPI()

    @test_app.get("/api/ask/corpus/duplicate-hashes")
    def duplicate_hashes(
        db: Session = Depends(get_session),
    ) -> Dict[str, object]:
        return duplicate_hash_report(db)

    def override_session():
        with SessionLocal() as db:
            yield db

    test_app.dependency_overrides[get_session] = override_session
    with TestClient(test_app) as client:
        response = client.get("/api/ask/corpus/duplicate-hashes")
        assert response.status_code == 200
        payload = response.json()
        assert payload["duplicate_groups"] == 2
        assert payload["duplicated_rows"] == 5
        hash_a = next(
            group for group in payload["groups"] if group["content_hash"] == "hash-a"
        )
        assert hash_a["count"] == 3

    print("PASS")