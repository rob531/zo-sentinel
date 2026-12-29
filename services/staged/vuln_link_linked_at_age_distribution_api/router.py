from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime, timedelta, timezone
from inspect import Parameter, signature
from typing import Any

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import VulnLink

try:
    from .logic import vuln_link_age_distribution as _age_distribution
except ImportError:
    try:
        from .logic import age_distribution as _age_distribution
    except ImportError:
        from .logic import get_age_distribution as _age_distribution

router = APIRouter(prefix="/api", tags=["vuln-links"])


class AgeBucket(BaseModel):
    label: str
    lower_days: float
    upper_days: float
    count: int


class AgeDistributionResponse(BaseModel):
    total_links: int
    median_age_days: float
    oldest_link_days: float
    buckets: list[AgeBucket]
    stale_over_90d: int


def _run_distribution(
    db: Session, bucket_count: int, min_confidence: float
) -> Any:
    parameters = signature(_age_distribution).parameters
    kwargs: dict[str, Any] = {}

    for name, parameter in parameters.items():
        if parameter.kind in (Parameter.VAR_POSITIONAL, Parameter.VAR_KEYWORD):
            continue
        if name in {"buckets", "bucket_count", "num_buckets"}:
            kwargs[name] = bucket_count
        elif name in {"min_confidence", "confidence"}:
            kwargs[name] = min_confidence

    return _age_distribution(db, **kwargs)


def _normalize_distribution(result: Any) -> AgeDistributionResponse:
    if hasattr(result, "model_dump"):
        result = result.model_dump()
    elif hasattr(result, "__dict__") and not isinstance(result, Mapping):
        result = vars(result)

    if isinstance(result, Mapping):
        total = result.get("total_links", result.get("total", 0))
        median = result.get("median_age_days", result.get("median", 0.0))
        oldest = result.get("oldest_link_days", result.get("oldest", 0.0))
        raw_buckets = result.get("buckets", [])
        stale = result.get("stale_over_90d", result.get("stale", 0))
    elif isinstance(result, (tuple, list)) and len(result) == 5:
        total, median, oldest, raw_buckets, stale = result
    else:
        raise TypeError("age-distribution logic returned an unsupported result")

    buckets: list[AgeBucket] = []
    for bucket in raw_buckets:
        if hasattr(bucket, "model_dump"):
            bucket = bucket.model_dump()
        elif hasattr(bucket, "__dict__") and not isinstance(bucket, Mapping):
            bucket = vars(bucket)
        buckets.append(AgeBucket.model_validate(bucket))

    return AgeDistributionResponse(
        total_links=int(total),
        median_age_days=float(median),
        oldest_link_days=float(oldest),
        buckets=buckets,
        stale_over_90d=int(stale),
    )


@router.get(
    "/vuln-links/age-distribution", response_model=AgeDistributionResponse
)
def get_age_distribution(
    buckets: int = Query(8, ge=1, le=24),
    min_confidence: float = Query(0.0, ge=0.0, le=1.0),
    db: Session = Depends(get_session),
) -> AgeDistributionResponse:
    result = _run_distribution(db, buckets, min_confidence)
    return _normalize_distribution(result)


if __name__ == "__main__":
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    engine = create_engine(
        "sqlite+pysqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    VulnLink.__table__.create(engine)
    testing_session = sessionmaker(bind=engine, expire_on_commit=False)

    now = datetime.now(timezone.utc)
    with testing_session() as db:
        for row_id, age_days in ((1, 0), (2, 10), (3, 200)):
            db.add(
                VulnLink(
                    id=row_id,
                    advisory_id=1,
                    server_id=row_id,
                    match_basis="advisory",
                    match_confidence=0.9,
                    match_value=f"test-{row_id}",
                    linked_at=now - timedelta(days=age_days),
                )
            )
        db.commit()

    test_app = FastAPI()
    test_app.include_router(router)
    test_app.dependency_overrides[get_session] = lambda: testing_session()

    with TestClient(test_app) as client:
        response = client.get(
            "/api/vuln-links/age-distribution",
            params={"buckets": 8, "min_confidence": 0.0},
        )
        assert response.status_code == 200
        payload = response.json()
        assert payload["total_links"] == 3
        assert 10 <= payload["median_age_days"] <= 11
        assert sum(bucket["count"] for bucket in payload["buckets"]) == 3

    print("PASS")