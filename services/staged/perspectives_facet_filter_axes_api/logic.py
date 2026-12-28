"""logic.py -- the service's data/computation layer (one concern, one file).

Mirrors the exemplar doctrine: import the REAL data layer (app.db/app.models),
never an inline/stub/SQLite-dict model. Pure functions over a Session so the
router stays thin and the contract can exercise this directly.
"""
from __future__ import annotations

from collections import defaultdict
from typing import Dict, Iterable, List, Mapping
from uuid import UUID, uuid4

from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import Perspective


class FacetValueCount(BaseModel):
    value: str
    perspectives: int


class FacetAxisCount(BaseModel):
    axis: str
    perspectives: int
    values: List[FacetValueCount]


class FacetFilterAxesResponse(BaseModel):
    total_perspectives: int
    axes: List[FacetAxisCount]


def _as_values(value: object) -> Iterable[str]:
    """Return the distinct string values represented by a facet value entry."""
    if isinstance(value, (list, tuple, set)):
        values = value
    else:
        values = (value,)

    seen: set[str] = set()
    for item in values:
        text = str(item)
        if text not in seen:
            seen.add(text)
            yield text


def get_facet_filter_axes(db: Session) -> FacetFilterAxesResponse:
    """Compute per-axis and per-value perspective counts from Perspective rows."""
    rows = db.execute(select(Perspective.facet_filters)).all()

    axis_counts: Dict[str, int] = defaultdict(int)
    value_counts: Dict[str, Dict[str, int]] = defaultdict(lambda: defaultdict(int))

    for (facet_filters,) in rows:
        if not isinstance(facet_filters, Mapping):
            continue

        for axis, raw_values in facet_filters.items():
            axis_name = str(axis)
            axis_counts[axis_name] += 1

            for value in _as_values(raw_values):
                value_counts[axis_name][value] += 1

    axes = [
        FacetAxisCount(
            axis=axis,
            perspectives=axis_counts[axis],
            values=[
                FacetValueCount(value=value, perspectives=count)
                for value, count in sorted(
                    value_counts[axis].items(),
                    key=lambda item: (-item[1], item[0]),
                )
            ],
        )
        for axis in sorted(axis_counts, key=lambda item: (-axis_counts[item], item))
    ]

    return FacetFilterAxesResponse(
        total_perspectives=len(rows),
        axes=axes,
    )


def facet_filter_axes(db: Session) -> FacetFilterAxesResponse:
    """Compatibility alias for callers that use the noun-first function name."""
    return get_facet_filter_axes(db)


if __name__ == "__main__":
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
    Perspective.__table__.create(engine)
    SessionLocal = sessionmaker(bind=engine)

    id_column = Perspective.__table__.c.id
    created_by_column = Perspective.__table__.c.created_by

    def _id_value(number: int) -> object:
        try:
            python_type = id_column.type.python_type
        except (AttributeError, NotImplementedError):
            python_type = str
        if python_type is int:
            return number
        if python_type is UUID:
            return uuid4()
        return f"perspective-{number}"

    def _created_by_value() -> object:
        try:
            python_type = created_by_column.type.python_type
        except (AttributeError, NotImplementedError):
            python_type = str
        if python_type is int:
            return 1
        if python_type is UUID:
            return uuid4()
        return "test-user"

    with SessionLocal() as session:
        session.add_all(
            [
                Perspective(
                    id=_id_value(1),
                    name="one",
                    description="",
                    facet_filters={
                        "risk_tier": ["HIGH_RISK_ISOLATED"],
                        "registry_source": ["npm"],
                    },
                    created_by=_created_by_value(),
                ),
                Perspective(
                    id=_id_value(2),
                    name="two",
                    description="",
                    facet_filters={
                        "risk_tier": ["HIGH_RISK_ISOLATED"],
                    },
                    created_by=_created_by_value(),
                ),
                Perspective(
                    id=_id_value(3),
                    name="three",
                    description="",
                    facet_filters={
                        "registry_source": ["npm"],
                    },
                    created_by=_created_by_value(),
                ),
            ]
        )
        session.commit()

    def override_get_session():
        with SessionLocal() as session:
            yield session

    that_app = FastAPI()
    that_app.dependency_overrides[get_session] = override_get_session

    @that_app.get(
        "/api/perspectives/facet-filter-axes",
        response_model=FacetFilterAxesResponse,
    )
    def facet_filter_axes_endpoint(db: Session = Depends(get_session)):
        return get_facet_filter_axes(db)

    response = TestClient(that_app).get("/api/perspectives/facet-filter-axes")
    assert response.status_code == 200
    payload = response.json()
    assert payload["total_perspectives"] == 3
    assert payload["axes"][0]["axis"] == "registry_source"
    assert payload["axes"][0]["perspectives"] == 2
    assert payload["axes"][0]["values"][0]["value"] == "npm"
    assert payload["axes"][0]["values"][0]["perspectives"] == 2
    print("PASS")