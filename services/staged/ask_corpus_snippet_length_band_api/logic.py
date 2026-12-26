"""logic.py -- the service's data/computation layer (one concern, one file)."""
from __future__ import annotations

from typing import Dict, List, Optional

from sqlalchemy import case, func, literal, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import AskCorpusDoc


_BANDS = (
    ("[0,100)", 0, 100),
    ("[100,500)", 100, 500),
    ("[500,2000)", 500, 2000),
    ("[2000,8000)", 2000, 8000),
    ("[8000,+)", 8000, None),
)


def snippet_length_band(db: Session) -> Dict[str, object]:
    """Return snippet-length counts and total snippet length for the corpus."""
    snippet_length = func.length(AskCorpusDoc.snippet)

    band_counts = [
        func.coalesce(
            func.sum(
                case(
                    (
                        (snippet_length >= lower)
                        & (
                            literal(True)
                            if upper is None
                            else (snippet_length < upper)
                        ),
                        1,
                    ),
                    else_=0,
                )
            ),
            0,
        )
        for _, lower, upper in _BANDS
    ]

    row = db.execute(
        select(
            func.count(AskCorpusDoc.server_id),
            func.coalesce(func.sum(snippet_length), 0),
            *band_counts,
        )
    ).one()

    bands: List[Dict[str, object]] = []
    for index, (band, lower, upper) in enumerate(_BANDS):
        bands.append(
            {
                "band": band,
                "lower": lower,
                "upper": upper,
                "count": int(row[index + 2]),
            }
        )

    return {
        "total_docs": int(row[0]),
        "total_bytes": int(row[1]),
        "bands": bands,
    }


def _self_test() -> None:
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
    AskCorpusDoc.__table__.create(engine)
    session_factory = sessionmaker(bind=engine)

    with session_factory() as session:
        session.add_all(
            [
                AskCorpusDoc(server_id="one", snippet="x" * 10),
                AskCorpusDoc(server_id="two", snippet="x" * 200),
                AskCorpusDoc(server_id="three", snippet="x" * 900),
                AskCorpusDoc(server_id="four", snippet="x" * 9000),
            ]
        )
        session.commit()

    def override_get_session():
        with session_factory() as session:
            yield session

    test_app = FastAPI()

    @test_app.get("/api/ask-corpus/snippet-length-band")
    def endpoint(db: Session = Depends(get_session)):
        return snippet_length_band(db)

    test_app.dependency_overrides[get_session] = override_get_session
    response = TestClient(test_app).get("/api/ask-corpus/snippet-length-band")
    assert response.status_code == 200
    payload = response.json()
    assert payload["total_docs"] == 4
    assert next(
        band for band in payload["bands"] if band["band"] == "[500,2000)"
    )["count"] == 1
    print("PASS")


if __name__ == "__main__":
    _self_test()