from __future__ import annotations

from typing import Any, Dict

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import AskCorpusDoc


def terms_key_inventory(db: Session) -> Dict[str, Any]:
    """Inventory JSON keys and value shapes in the ask corpus terms column."""
    terms_values = db.execute(select(AskCorpusDoc.terms)).scalars().all()

    key_counts: Dict[str, int] = {}
    total_docs = 0
    empty_terms = 0
    list_values = 0
    scalar_values = 0

    for terms in terms_values:
        total_docs += 1

        if terms is None:
            empty_terms += 1
            scalar_values += 1
            continue

        if isinstance(terms, dict):
            if not terms:
                empty_terms += 1
            for key in terms:
                key_counts[key] = key_counts.get(key, 0) + 1
        elif isinstance(terms, list):
            list_values += 1
        else:
            scalar_values += 1

    return {
        "total_docs": total_docs,
        "empty_terms": empty_terms,
        "key_counts": [
            {"key": key, "count": key_counts[key]}
            for key in sorted(key_counts)
        ],
        "value_shape_counts": {
            "list": list_values,
            "scalar": scalar_values,
        },
    }


compute_terms_key_inventory = terms_key_inventory
get_terms_key_inventory = terms_key_inventory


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

    with TestSession() as db:
        db.add_all(
            [
                AskCorpusDoc(server_id="one", terms={"a": 1, "b": 2}),
                AskCorpusDoc(server_id="two", terms={"a": 1, "b": 2}),
                AskCorpusDoc(server_id="three", terms={"a": 3}),
                AskCorpusDoc(server_id="four", terms=None),
            ]
        )
        db.commit()

    test_app = FastAPI()

    def override_session():
        with TestSession() as db:
            yield db

    test_app.dependency_overrides[get_session] = override_session

    @test_app.get("/api/ask-corpus/terms-key-inventory")
    def read_terms_key_inventory(db: Session = Depends(get_session)):
        return terms_key_inventory(db)

    response = TestClient(test_app).get("/api/ask-corpus/terms-key-inventory")
    payload = response.json()
    assert response.status_code == 200
    assert payload["total_docs"] == 4
    assert payload["empty_terms"] == 1
    assert next(item["count"] for item in payload["key_counts"] if item["key"] == "a") == 3
    print("PASS")