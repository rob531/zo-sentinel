"""HTTP surface for the ask-corpus terms key inventory service."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import terms_key_inventory

router = APIRouter(prefix="/api/ask-corpus", tags=["ask-corpus"])


class KeyCount(BaseModel):
    key: str
    count: int


class TermsKeyInventoryResponse(BaseModel):
    total_docs: int
    empty_terms: int
    key_counts: list[KeyCount]
    value_shape_counts: dict[str, int]


@router.get(
    "/terms-key-inventory",
    response_model=TermsKeyInventoryResponse,
)
def get_terms_key_inventory(
    db: Session = Depends(get_session),
) -> TermsKeyInventoryResponse:
    return TermsKeyInventoryResponse(**terms_key_inventory(db))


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
    AskCorpusDoc.__table__.create(test_engine)
    TestSession = sessionmaker(bind=test_engine, expire_on_commit=False)

    with TestSession() as session:
        session.add_all(
            [
                AskCorpusDoc(
                    server_id="selftest-1",
                    snippet="one",
                    terms={"a": 1, "b": 2},
                    content_hash="hash-1",
                    indexed_at=datetime.now(timezone.utc),
                ),
                AskCorpusDoc(
                    server_id="selftest-2",
                    snippet="two",
                    terms={"a": 1, "b": 2},
                    content_hash="hash-2",
                    indexed_at=datetime.now(timezone.utc),
                ),
                AskCorpusDoc(
                    server_id="selftest-3",
                    snippet="three",
                    terms={"a": 3},
                    content_hash="hash-3",
                    indexed_at=datetime.now(timezone.utc),
                ),
                AskCorpusDoc(
                    server_id="selftest-4",
                    snippet="four",
                    terms=None,
                    content_hash="hash-4",
                    indexed_at=datetime.now(timezone.utc),
                ),
            ]
        )
        session.commit()

    def override_get_session():
        with TestSession() as session:
            yield session

    test_app = FastAPI()
    test_app.include_router(router)
    test_app.dependency_overrides[get_session] = override_get_session

    response = TestClient(test_app).get("/api/ask-corpus/terms-key-inventory")
    payload = response.json()
    assert response.status_code == 200
    assert payload["total_docs"] == 4
    assert payload["empty_terms"] == 1
    assert next(item["count"] for item in payload["key_counts"] if item["key"] == "a") == 3
    print("PASS")