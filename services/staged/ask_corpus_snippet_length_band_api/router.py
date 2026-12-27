"""HTTP surface for the ask-corpus snippet-length-band service."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import snippet_length_band

router = APIRouter(
    prefix="/api/ask-corpus",
    tags=["ask-corpus"],
)


class SnippetLengthBand(BaseModel):
    band: str
    lower: int
    upper: int | None
    count: int


class SnippetLengthBandResponse(BaseModel):
    total_docs: int
    total_bytes: int
    bands: list[SnippetLengthBand]


@router.get("/snippet-length-band", response_model=SnippetLengthBandResponse)
def get_snippet_length_band(
    db: Session = Depends(get_session),
) -> SnippetLengthBandResponse:
    result = snippet_length_band(db)
    return SnippetLengthBandResponse.model_validate(result)


def _self_test() -> None:
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.models import AskCorpusDoc

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    AskCorpusDoc.__table__.create(engine)
    session_factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    def override_get_session():
        with session_factory() as session:
            yield session

    snippets = (10, 200, 900, 9000)
    with session_factory() as session:
        session.add_all(
            AskCorpusDoc(
                server_id=f"self-test-{index}",
                snippet="x" * length,
            )
            for index, length in enumerate(snippets)
        )
        session.commit()

    test_app = FastAPI()
    test_app.include_router(router)
    test_app.dependency_overrides[get_session] = override_get_session

    with TestClient(test_app) as client:
        response = client.get("/api/ask-corpus/snippet-length-band")
        assert response.status_code == 200
        payload = response.json()
        assert payload["total_docs"] == 4
        assert next(
            band for band in payload["bands"] if band["band"] == "[500,2000)"
        )["count"] == 1

    print("PASS")


if __name__ == "__main__":
    _self_test()