"""logic.py -- content-hash collision reporting over the real corpus index."""

from __future__ import annotations

from typing import Any, Dict

from sqlalchemy import distinct, func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import AskCorpusDoc


def get_collision_report(db: Session) -> Dict[str, Any]:
    """Return content hashes shared by more than one server."""
    total_rows = int(
        db.execute(select(func.count()).select_from(AskCorpusDoc)).scalar_one()
    )

    collision_rows = db.execute(
        select(
            AskCorpusDoc.content_hash,
            func.count(distinct(AskCorpusDoc.server_id)).label("server_count"),
        )
        .where(AskCorpusDoc.content_hash.is_not(None))
        .group_by(AskCorpusDoc.content_hash)
        .having(func.count(distinct(AskCorpusDoc.server_id)) > 1)
        .order_by(
            func.count(distinct(AskCorpusDoc.server_id)).desc(),
            AskCorpusDoc.content_hash.asc(),
        )
    ).all()

    collision_hashes = [row[0] for row in collision_rows]
    member_rows = []
    if collision_hashes:
        member_rows = db.execute(
            select(AskCorpusDoc.content_hash, AskCorpusDoc.server_id).where(
                AskCorpusDoc.content_hash.in_(collision_hashes)
            )
        ).all()

    members: Dict[str, set[str]] = {}
    for content_hash, server_id in member_rows:
        members.setdefault(content_hash, set()).add(str(server_id))

    groups = []
    for content_hash, server_count in collision_rows[:50]:
        server_ids = sorted(members.get(content_hash, set()))
        groups.append(
            {
                "content_hash": content_hash,
                "server_ids": server_ids,
                "server_count": len(server_ids) or int(server_count),
            }
        )

    affected_server_count = len(
        {
            server_id
            for content_hash, server_id in member_rows
            if content_hash in collision_hashes
        }
    )

    return {
        "total_rows": total_rows,
        "collision_hash_count": len(collision_rows),
        "affected_server_count": affected_server_count,
        "groups": groups,
    }


def get_content_hash_collisions(db: Session) -> Dict[str, Any]:
    return get_collision_report(db)


def content_hash_collision_report(db: Session) -> Dict[str, Any]:
    return get_collision_report(db)


if __name__ == "__main__":
    from datetime import datetime, timezone

    from fastapi import Depends, FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    AskCorpusDoc.metadata.create_all(engine)
    SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    def override_get_session():
        with SessionLocal() as session:
            yield session

    that_app = FastAPI()
    that_app.dependency_overrides[get_session] = override_get_session

    @that_app.get("/api/ask-corpus/content-hash-collisions")
    def collisions(session: Session = Depends(get_session)):
        return get_collision_report(session)

    with SessionLocal() as session:
        session.add_all(
            [
                AskCorpusDoc(
                    server_id="server-a",
                    content_hash="shared-hash",
                    terms=[],
                    indexed_at=datetime.now(timezone.utc),
                ),
                AskCorpusDoc(
                    server_id="server-b",
                    content_hash="shared-hash",
                    terms=[],
                    indexed_at=datetime.now(timezone.utc),
                ),
                AskCorpusDoc(
                    server_id="server-c",
                    content_hash="unique-hash",
                    terms=[],
                    indexed_at=datetime.now(timezone.utc),
                ),
            ]
        )
        session.commit()

    response = TestClient(that_app).get(
        "/api/ask-corpus/content-hash-collisions"
    )
    payload = response.json()
    assert response.status_code == 200
    assert payload["collision_hash_count"] == 1
    assert payload["affected_server_count"] == 2
    print("PASS")