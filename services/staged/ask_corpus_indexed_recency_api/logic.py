from datetime import datetime, timedelta, timezone
from typing import Any

from fastapi import APIRouter, Depends, FastAPI, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import AskCorpusDoc


router = APIRouter(prefix="/api/ask-corpus", tags=["ask-corpus"])


def _as_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _is_empty_terms(value: Any) -> bool:
    return value is None or value == "" or value == [] or value == {}


@router.get("/index-recency")
def index_recency(
    days: int = Query(default=30, ge=0),
    session: Session = Depends(get_session),
) -> dict[str, Any]:
    now = datetime.now(timezone.utc)
    rows = session.execute(
        select(
            AskCorpusDoc.server_id,
            AskCorpusDoc.terms,
            AskCorpusDoc.indexed_at,
        )
    ).all()

    bucket_names = ["0-1d", "1-3d", "3-7d", "7-30d", "30d+"]
    bucket_counts = {name: 0 for name in bucket_names}
    servers: set[str] = set()
    latest_by_server: dict[str, datetime] = {}
    missing_terms = 0

    for server_id, terms, indexed_at in rows:
        servers.add(server_id)

        if _is_empty_terms(terms):
            missing_terms += 1

        if indexed_at is None:
            bucket_counts["30d+"] += 1
            continue

        indexed_at_utc = _as_utc(indexed_at)
        previous = latest_by_server.get(server_id)
        if previous is None or indexed_at_utc > previous:
            latest_by_server[server_id] = indexed_at_utc

        age = now - indexed_at_utc
        age_days = age.total_seconds() / 86400.0

        if age_days < 1:
            bucket_counts["0-1d"] += 1
        elif age_days < 3:
            bucket_counts["1-3d"] += 1
        elif age_days < 7:
            bucket_counts["3-7d"] += 1
        elif age_days < 30:
            bucket_counts["7-30d"] += 1
        else:
            bucket_counts["30d+"] += 1

    cutoff = now - timedelta(days=days)
    stale_servers = sum(1 for indexed_at in latest_by_server.values() if indexed_at < cutoff)

    recent_servers = [
        {
            "server_id": server_id,
            "indexed_at": _as_utc(indexed_at).isoformat(),
        }
        for server_id, indexed_at in sorted(
            latest_by_server.items(),
            key=lambda item: item[1],
            reverse=True,
        )[:10]
    ]

    return {
        "days": days,
        "buckets": [
            {"bucket": name, "count": bucket_counts[name]}
            for name in bucket_names
        ],
        "total_docs": len(rows),
        "distinct_servers": len(servers),
        "servers_missing_terms": missing_terms,
        "stale_servers": stale_servers,
        "recent_servers": recent_servers,
    }


if __name__ == "__main__":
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
    testing_session = sessionmaker(bind=engine)

    def override_get_session():
        db = testing_session()
        try:
            yield db
        finally:
            db.close()

    that_app = FastAPI()
    that_app.include_router(router)
    that_app.dependency_overrides[get_session] = override_get_session

    now = datetime.now(timezone.utc)
    with testing_session() as db:
        db.add_all(
            [
                AskCorpusDoc(
                    server_id="server-fresh",
                    snippet="fresh",
                    terms=["fresh"],
                    content_hash="hash-fresh",
                    indexed_at=now,
                ),
                AskCorpusDoc(
                    server_id="server-medium",
                    snippet="medium",
                    terms=["medium"],
                    content_hash="hash-medium",
                    indexed_at=now - timedelta(days=2),
                ),
                AskCorpusDoc(
                    server_id="server-stale",
                    snippet="stale",
                    terms=["stale"],
                    content_hash="hash-stale",
                    indexed_at=now - timedelta(days=40),
                ),
            ]
        )
        db.commit()

    response = TestClient(that_app).get(
        "/api/ask-corpus/index-recency",
        params={"days": 30},
    )
    payload = response.json()

    assert response.status_code == 200
    assert payload["total_docs"] == 3
    assert payload["distinct_servers"] == 3
    assert len(payload["buckets"]) == 5
    assert next(
        bucket["count"]
        for bucket in payload["buckets"]
        if bucket["bucket"] == "30d+"
    ) == 1
    print("PASS")