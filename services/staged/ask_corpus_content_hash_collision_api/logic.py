"""logic.py -- the service's data/computation layer (one concern, one file)."""
from __future__ import annotations

from typing import Dict, List

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import AskCorpusDoc


def get_hash_collision_report(db: Session) -> Dict[str, object]:
    """Compute content-hash duplication statistics for the Ask corpus."""
    total_docs = int(
        db.execute(select(func.count()).select_from(AskCorpusDoc)).scalar_one()
    )

    grouped = db.execute(
        select(
            AskCorpusDoc.content_hash,
            func.count().label("row_count"),
        )
        .where(AskCorpusDoc.content_hash.is_not(None))
        .group_by(AskCorpusDoc.content_hash)
    ).all()

    distinct_hashes = len(grouped)
    duplicate_groups = [
        (content_hash, int(row_count))
        for content_hash, row_count in grouped
        if int(row_count) > 1
    ]

    duplicate_hash_count = len(duplicate_groups)
    duplicated_server_count = sum(row_count for _, row_count in duplicate_groups)

    duplicate_hashes = [content_hash for content_hash, _ in duplicate_groups]
    server_ids_by_hash: Dict[str, List[str]] = {}
    if duplicate_hashes:
        detail_rows = db.execute(
            select(AskCorpusDoc.content_hash, AskCorpusDoc.server_id)
            .where(AskCorpusDoc.content_hash.in_(duplicate_hashes))
            .order_by(AskCorpusDoc.content_hash, AskCorpusDoc.server_id)
        ).all()
        for content_hash, server_id in detail_rows:
            server_ids_by_hash.setdefault(str(content_hash), []).append(str(server_id))

    top_duplicates = [
        {
            "content_hash": str(content_hash),
            "count": row_count,
            "server_ids": server_ids_by_hash.get(str(content_hash), []),
        }
        for content_hash, row_count in sorted(
            duplicate_groups,
            key=lambda item: (-item[1], str(item[0])),
        )[:20]
    ]

    return {
        "total_docs": total_docs,
        "distinct_hashes": distinct_hashes,
        "duplicate_hash_count": duplicate_hash_count,
        "duplicated_server_count": duplicated_server_count,
        "top_duplicates": top_duplicates,
    }


hash_collision_report = get_hash_collision_report
compute_hash_collision_report = get_hash_collision_report


if __name__ == "__main__":
    from fastapi import Depends, FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    test_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    AskCorpusDoc.__table__.create(test_engine)
    TestSession = sessionmaker(bind=test_engine)

    def override_get_session():
        with TestSession() as session:
            yield session

    that_app = FastAPI()
    that_app.dependency_overrides[get_session] = override_get_session

    @that_app.get("/api/ask-corpus/hash-collisions")
    def hash_collisions(session: Session = Depends(get_session)):
        return get_hash_collision_report(session)

    with TestSession() as session:
        session.add_all(
            [
                AskCorpusDoc(server_id="server-a", content_hash="shared-hash"),
                AskCorpusDoc(server_id="server-b", content_hash="shared-hash"),
                AskCorpusDoc(server_id="server-c", content_hash="unique-hash"),
            ]
        )
        session.commit()

    response = TestClient(that_app).get("/api/ask-corpus/hash-collisions")
    assert response.status_code == 200
    payload = response.json()
    assert payload["total_docs"] == 3
    assert payload["distinct_hashes"] == 2
    assert payload["duplicate_hash_count"] == 1
    assert payload["duplicated_server_count"] == 2
    assert payload["top_duplicates"][0]["content_hash"] == "shared-hash"
    print("PASS")