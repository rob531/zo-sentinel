"""HTTP surface for the ask-corpus terms-count-band service."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import AskCorpusDoc

from .logic import terms_count_band

router = APIRouter(
    prefix="/api/ask-corpus/terms-count-band",
    tags=["ask-corpus"],
)


class BandCount(BaseModel):
    band: str
    label: str
    count: int


class TermsCountBandResponse(BaseModel):
    bands: list[BandCount]
    servers: int
    distinct_content_hashes: int
    duplicate_content_hashes: int


@router.get("", response_model=TermsCountBandResponse)
def get_terms_count_band(
    db: Session = Depends(get_session),
) -> TermsCountBandResponse:
    result = terms_count_band(db)
    return TermsCountBandResponse(
        bands=[BandCount(**band) for band in result["bands"]],
        servers=result["servers"],
        distinct_content_hashes=result["distinct_content_hashes"],
        duplicate_content_hashes=result["duplicate_content_hashes"],
    )


if __name__ == "__main__":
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
    AskCorpusDoc.__table__.create(bind=engine)
    session_factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    with session_factory() as session:
        session.add_all(
            [
                AskCorpusDoc(
                    server_id="server-0",
                    snippet="zero terms",
                    terms=[],
                    content_hash="hash-1",
                ),
                AskCorpusDoc(
                    server_id="server-2",
                    snippet="two terms",
                    terms=["a", "b"],
                    content_hash="hash-2",
                ),
                AskCorpusDoc(
                    server_id="server-5",
                    snippet="five terms",
                    terms=["a", "b", "c", "d", "e"],
                    content_hash="hash-3",
                ),
                AskCorpusDoc(
                    server_id="server-30",
                    snippet="thirty terms",
                    terms=[str(index) for index in range(30)],
                    content_hash="hash-2",
                ),
            ]
        )
        session.commit()

        test_app = FastAPI()
        test_app.include_router(router)
        test_app.dependency_overrides[get_session] = lambda: session

        response = TestClient(test_app).get("/api/ask-corpus/terms-count-band")
        response.raise_for_status()
        payload = response.json()

        assert len(payload["bands"]) == 5
        assert any(
            band["band"] == ">25" and band["count"] == 1
            for band in payload["bands"]
        )
        assert payload["duplicate_content_hashes"] >= 1
        assert payload["servers"] == 4

    print("PASS")