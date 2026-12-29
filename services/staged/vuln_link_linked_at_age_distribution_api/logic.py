"""logic.py -- vulnerability-link age distribution service."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import List

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import VulnLink


class AgeBucket(BaseModel):
    label: str
    lower_days: float
    upper_days: float
    count: int


class AgeDistributionResponse(BaseModel):
    total_links: int
    median_age_days: float
    oldest_link_days: float
    buckets: List[AgeBucket]
    stale_over_90d: int


router = APIRouter(prefix="/api")


def _as_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _age_days(value: datetime, now: datetime) -> float:
    return max(0.0, (now - _as_utc(value)).total_seconds() / 86400.0)


def _bucket_bounds(ages: List[float], bucket_count: int) -> List[tuple[float, float]]:
    maximum = max(ages, default=0.0)
    if bucket_count == 1:
        return [(0.0, max(1.0, maximum))]

    bounds: List[tuple[float, float]] = [(0.0, 1.0)]
    if maximum <= 1.0:
        bounds.extend((1.0, 1.0) for _ in range(bucket_count - 1))
        return bounds

    for index in range(1, bucket_count):
        upper = 1.0 + (maximum - 1.0) * index / (bucket_count - 1)
        lower = bounds[-1][1]
        bounds.append((lower, upper))
    return bounds


def age_distribution(
    db: Session,
    buckets: int = 8,
    min_confidence: float = 0.0,
) -> AgeDistributionResponse:
    """Return the age distribution of qualifying vulnerability links."""
    now = datetime.now(timezone.utc)
    rows = db.execute(
        select(VulnLink.linked_at).where(
            VulnLink.match_confidence >= min_confidence
        )
    ).all()

    ages = [_age_days(row.linked_at, now) for row in rows]
    ages.sort()
    total = len(ages)

    if total:
        middle = total // 2
        if total % 2:
            median = ages[middle]
        else:
            median = (ages[middle - 1] + ages[middle]) / 2.0
        oldest = ages[-1]
    else:
        median = 0.0
        oldest = 0.0

    bounds = _bucket_bounds(ages, buckets)
    counts = [0 for _ in bounds]
    for age in ages:
        for index, (_, upper) in enumerate(bounds):
            if age <= upper:
                counts[index] += 1
                break
        else:
            counts[-1] += 1

    response_buckets: List[AgeBucket] = []
    for index, (lower, upper) in enumerate(bounds):
        if index == 0 and upper == 1.0:
            label = "<=1d"
        else:
            label = f"{lower:g}-{upper:g}d"
        response_buckets.append(
            AgeBucket(
                label=label,
                lower_days=lower,
                upper_days=upper,
                count=counts[index],
            )
        )

    return AgeDistributionResponse(
        total_links=total,
        median_age_days=float(median),
        oldest_link_days=float(oldest),
        buckets=response_buckets,
        stale_over_90d=sum(1 for age in ages if age > 90.0),
    )


@router.get(
    "/vuln-links/age-distribution",
    response_model=AgeDistributionResponse,
)
def get_age_distribution(
    buckets: int = Query(8, ge=1, le=24),
    min_confidence: float = Query(0.0, ge=0.0, le=1.0),
    db: Session = Depends(get_session),
) -> AgeDistributionResponse:
    return age_distribution(
        db=db,
        buckets=buckets,
        min_confidence=min_confidence,
    )


if __name__ == "__main__":
    from datetime import timedelta

    from fastapi import FastAPI
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    test_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    VulnLink.__table__.create(test_engine)
    TestSession = sessionmaker(bind=test_engine)
    test_db = TestSession()

    now = datetime.now(timezone.utc)
    for offset in (0, 10, 200):
        test_db.add(
            VulnLink(
                advisory_id=offset + 1,
                server_id=offset + 1,
                match_basis="self-test",
                match_confidence=1.0,
                match_value="self-test",
                linked_at=now - timedelta(days=offset),
            )
        )
    test_db.commit()

    local_app = FastAPI()

    def override_get_session():
        yield test_db

    local_app.dependency_overrides[get_session] = override_get_session

    result = age_distribution(test_db, buckets=8, min_confidence=0.0)
    assert result.total_links == 3
    assert 10.0 <= result.median_age_days <= 11.0
    assert sum(bucket.count for bucket in result.buckets) == 3
    assert result.stale_over_90d == 1

    test_db.close()
    test_engine.dispose()
    print("PASS")