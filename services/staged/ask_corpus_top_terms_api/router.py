from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import AskCorpusDoc

from .logic import top_terms

router = APIRouter(prefix="/api", tags=["ask-corpus"])


class TermFrequencyResponse(BaseModel):
    term: str
    documents: int


class TopTermsResponse(BaseModel):
    documents: int
    distinct_terms: int
    terms: list[TermFrequencyResponse]


@router.get("/ask-corpus/top-terms", response_model=TopTermsResponse)
def get_top_terms(
    db: Session = Depends(get_session),
    limit: int = Query(default=50, ge=1, le=200),
) -> TopTermsResponse:
    result = top_terms(db, limit)
    if isinstance(result, dict):
        data = result
    elif hasattr(result, "model_dump"):
        data = result.model_dump()
    elif hasattr(result, "__dict__"):
        data = vars(result)
    else:
        data = {
            "documents": result[0],
            "distinct_terms": result[1],
            "terms": result[2],
        }
    return TopTermsResponse(**data)


def _self_test() -> None:
    import json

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
    test_session = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    with test_session() as db:
        db.add_all(
            [
                AskCorpusDoc(
                    server_id=1,
                    content_hash="hash-1",
                    snippet="one",
                    terms=json.dumps(["alpha", "shared"]),
                ),
                AskCorpusDoc(
                    server_id=2,
                    content_hash="hash-2",
                    snippet="two",
                    terms=json.dumps(["beta", "shared"]),
                ),
                AskCorpusDoc(
                    server_id=3,
                    content_hash="hash-3",
                    snippet="three",
                    terms=json.dumps(["shared", "gamma"]),
                ),
                AskCorpusDoc(
                    server_id=4,
                    content_hash="hash-4",
                    snippet="four",
                    terms=json.dumps(["delta"]),
                ),
            ]
        )
        db.commit()

    def override_get_session():
        db = test_session()
        try:
            yield db
        finally:
            db.close()

    test_app = FastAPI()
    test_app.include_router(router)
    test_app.dependency_overrides[get_session] = override_get_session

    with TestClient(test_app) as client:
        response = client.get("/api/ask-corpus/top-terms")
        assert response.status_code == 200
        payload = response.json()
        assert payload["documents"] == 4
        assert payload["distinct_terms"] == 5
        assert any(
            term["term"] == "shared" and term["documents"] == 3
            for term in payload["terms"]
        )

        limited = client.get("/api/ask-corpus/top-terms", params={"limit": 2})
        assert limited.status_code == 200
        assert len(limited.json()["terms"]) <= 2

    print("PASS")


if __name__ == "__main__":
    _self_test()