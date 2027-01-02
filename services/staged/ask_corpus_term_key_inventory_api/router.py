from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import term_key_inventory

router = APIRouter(prefix="/api", tags=["ask_corpus"])


class TermKeyInventoryItem(BaseModel):
    key: str
    documents: int
    distinct_servers: int


class TermKeyInventoryResponse(BaseModel):
    total_documents: int
    keys: list[TermKeyInventoryItem]


@router.get("/ask/corpus/term-keys", response_model=TermKeyInventoryResponse)
def get_term_key_inventory(
    db: Session = Depends(get_session),
) -> TermKeyInventoryResponse:
    inventory = term_key_inventory(db)
    return TermKeyInventoryResponse(
        total_documents=inventory["total_documents"],
        keys=[
            TermKeyInventoryItem(
                key=item["key"],
                documents=item["documents"],
                distinct_servers=item["distinct_servers"],
            )
            for item in sorted(
                inventory["keys"],
                key=lambda item: (-item["documents"], item["key"]),
            )
        ],
    )


if __name__ == "__main__":
    from datetime import datetime, timezone

    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.models import AskCorpusDoc

    test_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    AskCorpusDoc.__table__.create(bind=test_engine)
    TestSession = sessionmaker(bind=test_engine)

    with TestSession() as test_db:
        test_db.add_all(
            [
                AskCorpusDoc(
                    server_id="server-1",
                    content_hash="hash-1",
                    indexed_at=datetime.now(timezone.utc),
                    snippet="first",
                    terms={"python": ["async"]},
                ),
                AskCorpusDoc(
                    server_id="server-2",
                    content_hash="hash-2",
                    indexed_at=datetime.now(timezone.utc),
                    snippet="second",
                    terms={"python": ["web"]},
                ),
                AskCorpusDoc(
                    server_id="server-3",
                    content_hash="hash-3",
                    indexed_at=datetime.now(timezone.utc),
                    snippet="third",
                    terms={"python": ["api"]},
                ),
            ]
        )
        test_db.commit()

        test_app = FastAPI()
        test_app.include_router(router)
        test_app.dependency_overrides[get_session] = lambda: test_db

        with TestClient(test_app) as client:
            response = client.get("/api/ask/corpus/term-keys")
            assert response.status_code == 200
            payload = response.json()
            assert payload["total_documents"] == 3
            shared_key = next(item for item in payload["keys"] if item["key"] == "python")
            assert shared_key["documents"] == 3

    print("PASS")