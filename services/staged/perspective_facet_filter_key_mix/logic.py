from __future__ import annotations

import json
from collections import Counter
from typing import Any, Dict, Iterator, List, Mapping, Optional

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import Perspective


class FacetKeyCount(BaseModel):
    key: str
    perspective_count: int


class FacetKeyMixResponse(BaseModel):
    total_perspectives: int
    keys: List[FacetKeyCount]
    distinct_key_count: int


def _loaded_filters(value: Any) -> Mapping[str, Any]:
    if isinstance(value, Mapping):
        return value
    if isinstance(value, str):
        decoded = json.loads(value)
        if isinstance(decoded, Mapping):
            return decoded
    return {}


def get_facet_key_mix(db: Session) -> Dict[str, Any]:
    """Count perspectives using each distinct facet-filter key."""
    filters = db.execute(select(Perspective.facet_filters)).scalars().all()

    key_counts: Counter[str] = Counter()
    for value in filters:
        key_counts.update(_loaded_filters(value).keys())

    keys = [
        {"key": key, "perspective_count": count}
        for key, count in sorted(key_counts.items())
    ]
    return {
        "total_perspectives": len(filters),
        "keys": keys,
        "distinct_key_count": len(keys),
    }


facet_key_mix = get_facet_key_mix


router = APIRouter()


@router.get(
    "/perspectives/facet-key-mix",
    response_model=FacetKeyMixResponse,
)
def perspective_facet_key_mix(db: Session = Depends(get_session)) -> Dict[str, Any]:
    return get_facet_key_mix(db)


if __name__ == "__main__":
    import uuid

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
    SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)
    Perspective.__table__.create(engine)

    with SessionLocal() as session:
        session.add_all(
            [
                Perspective(
                    id=str(uuid.uuid4()),
                    name="Risk and source filters",
                    description="Perspective with two facet filters.",
                    facet_filters={"risk_tier": ["high"], "source": ["scanner"]},
                    created_by=str(uuid.uuid4()),
                ),
                Perspective(
                    id=str(uuid.uuid4()),
                    name="Risk filters",
                    description="Perspective with one facet filter.",
                    facet_filters={"risk_tier": ["critical"]},
                    created_by=str(uuid.uuid4()),
                ),
                Perspective(
                    id=str(uuid.uuid4()),
                    name="Source filters",
                    description="Perspective with one facet filter.",
                    facet_filters={"source": ["api"]},
                    created_by=str(uuid.uuid4()),
                ),
            ]
        )
        session.commit()

    def override_get_session() -> Iterator[Session]:
        with SessionLocal() as session:
            yield session

    that_app = FastAPI()
    that_app.dependency_overrides[get_session] = override_get_session
    that_app.include_router(router, prefix="/api")

    response = TestClient(that_app).get("/api/perspectives/facet-key-mix")
    assert response.status_code == 200
    payload = response.json()
    assert payload["distinct_key_count"] == 2
    assert next(
        item for item in payload["keys"] if item["key"] == "risk_tier"
    )["perspective_count"] == 2
    print("PASS")