from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Dict, Iterable, List, Optional, Tuple

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import AskCorpusDoc


router = APIRouter()


class IndexedAgeBucket(BaseModel):
    bucket: str
    count: int
    distinct_servers: int


class IndexedAgeBucketsResponse(BaseModel):
    buckets: List[IndexedAgeBucket]
    total_rows: int
    distinct_servers: int
    stale_servers: int


DEFAULT_BOUNDARIES: Tuple[int, int, int, int] = (1, 7, 30, 90)
BUCKET_NAMES: Tuple[str, ...] = ("0-1d", "1-7d", "7-30d", "30-90d", "90d+")


def _as_utc_naive(value: object) -> datetime:
    if isinstance(value, datetime):
        result = value
    elif isinstance(value, str):
        result = datetime.fromisoformat(value.replace(" ", "T"))
    else:
        raise TypeError(f"Unsupported timestamp value: {value!r}")

    if result.tzinfo is not None:
        result = result.astimezone(timezone.utc).replace(tzinfo=None)
    return result


def _bucket_index(age_days: float, boundaries: Tuple[int, int, int, int]) -> int:
    first, second, third, fourth = boundaries
    if age_days < first:
        return 0
    if age_days < second:
        return 1
    if age_days < third:
        return 2
    if age_days < fourth:
        return 3
    return 4


def compute_indexed_age_buckets(
    db: Session,
    boundaries: Tuple[int, int, int, int] = DEFAULT_BOUNDARIES,
) -> Dict[str, object]:
    reference_value = db.execute(select(func.current_timestamp())).scalar_one()
    reference = _as_utc_naive(reference_value)

    rows = db.execute(
        select(AskCorpusDoc.server_id, AskCorpusDoc.indexed_at)
    ).all()

    bucket_counts = [0] * len(BUCKET_NAMES)
    bucket_servers: List[set[str]] = [set() for _ in BUCKET_NAMES]
    server_newest: Dict[str, datetime] = {}
    distinct_servers: set[str] = set()

    for server_id, indexed_at in rows:
        if server_id is not None:
            server_key = str(server_id)
            distinct_servers.add(server_key)
        else:
            server_key = ""

        if indexed_at is None:
            bucket_index = len(BUCKET_NAMES) - 1
        else:
            indexed = _as_utc_naive(indexed_at)
            age_days = max(0.0, (reference - indexed).total_seconds() / 86400.0)
            bucket_index = _bucket_index(age_days, boundaries)

            if server_key:
                previous = server_newest.get(server_key)
                if previous is None or indexed > previous:
                    server_newest[server_key] = indexed

        bucket_counts[bucket_index] += 1
        if server_key:
            bucket_servers[bucket_index].add(server_key)

    stale_cutoff = timedelta(days=boundaries[2])
    stale_servers = sum(
        1
        for newest in server_newest.values()
        if reference - newest > stale_cutoff
    )

    return {
        "buckets": [
            {
                "bucket": name,
                "count": int(bucket_counts[index]),
                "distinct_servers": int(len(bucket_servers[index])),
            }
            for index, name in enumerate(BUCKET_NAMES)
        ],
        "total_rows": int(len(rows)),
        "distinct_servers": int(len(distinct_servers)),
        "stale_servers": int(stale_servers),
    }


@router.get(
    "/api/ask-corpus/indexed-age-buckets",
    response_model=IndexedAgeBucketsResponse,
)
def indexed_age_buckets(
    db: Session = Depends(get_session),
) -> Dict[str, object]:
    return compute_indexed_age_buckets(db)


if __name__ == "__main__":
    from fastapi import FastAPI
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
    TestSession = sessionmaker(bind=test_engine, expire_on_commit=False)

    test_db = TestSession()
    base_time = datetime.utcnow()
    offsets = (0, 3, 10, 45, 120)
    for index, offset in enumerate(offsets):
        test_db.add(
            AskCorpusDoc(
                server_id=f"server-{index}",
                snippet=f"snippet-{index}",
                terms=f"term-{index}",
                content_hash=f"hash-{index}",
                indexed_at=base_time - timedelta(days=offset),
            )
        )
    test_db.commit()

    def override_get_session():
        yield test_db

    test_app = FastAPI()
    test_app.include_router(router)
    test_app.dependency_overrides[get_session] = override_get_session

    response = TestClient(test_app).get("/api/ask-corpus/indexed-age-buckets")
    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["buckets"][0]["count"] == 1, payload
    assert payload["total_rows"] == 5, payload
    assert payload["stale_servers"] >= 1, payload
    print("PASS")