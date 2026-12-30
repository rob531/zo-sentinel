"""router.py -- the service's HTTP surface (one concern, one file).

Exposes `router` (the attribute generate_spine/include_spine mount). Thin:
injects the real Session via Depends(get_session), delegates to logic.py.
Intra-service imports are RELATIVE (`from .logic import ...`) so the module
works identically at services.staged.<name> and services.active.<name> --
promotion moves the directory, never rewrites an import.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import AskCorpusDoc

from .logic import hash_collision_report

router = APIRouter(prefix="/api", tags=["ask-corpus"])


class TopDuplicate(BaseModel):
    content_hash: str
    count: int
    server_ids: list[str]


class HashCollisionResponse(BaseModel):
    total_docs: int
    distinct_hashes: int
    duplicate_hash_count: int
    duplicated_server_count: int
    top_duplicates: list[TopDuplicate]


@router.get(
    "/ask-corpus/hash-collisions",
    response_model=HashCollisionResponse,
)
def get_hash_collisions(
    db: Session = Depends(get_session),
) -> HashCollisionResponse:
    report = hash_collision_report(db)
    return HashCollisionResponse(**report)


if __name__ == "__main__":
    from datetime import datetime, timezone

    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    AskCorpusDoc.__table__.create(engine)
    SessionLocal = sessionmaker(bind=engine)

    with SessionLocal() as session:
        session.add_all(
            [
                AskCorpusDoc(
                    server_id="server-a",
                    content_hash="shared-hash",
                    indexed_at=datetime.now(timezone.utc),
                ),
                AskCorpusDoc(
                    server_id="server-b",
                    content_hash="shared-hash",
                    indexed_at=datetime.now(timezone.utc),
                ),
                AskCorpusDoc(
                    server_id="server-c",
                    content_hash="unique-hash",
                    indexed_at=datetime.now(timezone.utc),
                ),
            ]
        )
        session.commit()

    test_app = FastAPI()
    test_app.include_router(router)

    def override_get_session():
        with SessionLocal() as session:
            yield session

    test_app.dependency_overrides[get_session] = override_get_session

    response = TestClient(test_app).get("/api/ask-corpus/hash-collisions")
    assert response.status_code == 200
    payload = response.json()
    assert payload["total_docs"] == 3
    assert payload["duplicate_hash_count"] == 1
    assert any(
        duplicate["content_hash"] == "shared-hash"
        for duplicate in payload["top_duplicates"]
    )

    print("PASS")