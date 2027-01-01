"""Logic for advisory content-hash duplicate detection."""
from __future__ import annotations

from typing import Any, Dict, List

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import VulnAdvisory


def content_hash_duplicates(db: Session) -> Dict[str, Any]:
    """Return duplicate content-hash groups and a bounded sample."""
    group_rows = db.execute(
        select(
            VulnAdvisory.content_hash,
            func.count(func.distinct(VulnAdvisory.id)).label("advisory_count"),
        )
        .where(VulnAdvisory.content_hash.is_not(None))
        .group_by(VulnAdvisory.content_hash)
        .having(func.count(func.distinct(VulnAdvisory.id)) > 1)
        .order_by(VulnAdvisory.content_hash)
    ).all()

    duplicate_groups = len(group_rows)
    advisories_involved = sum(int(row.advisory_count) for row in group_rows)

    if not group_rows:
        return {
            "duplicate_groups": 0,
            "advisories_involved": 0,
            "sample": [],
        }

    sample_hashes = [str(row.content_hash) for row in group_rows[:20]]
    advisory_rows = db.execute(
        select(
            VulnAdvisory.content_hash,
            VulnAdvisory.id,
            VulnAdvisory.feed,
        )
        .where(VulnAdvisory.content_hash.in_(sample_hashes))
        .order_by(VulnAdvisory.content_hash, VulnAdvisory.id)
    ).all()

    grouped: Dict[str, Dict[str, List[str]]] = {
        content_hash: {"advisory_ids": [], "feeds": []}
        for content_hash in sample_hashes
    }
    for content_hash, advisory_id, feed in advisory_rows:
        key = str(content_hash)
        grouped[key]["advisory_ids"].append(str(advisory_id))
        grouped[key]["feeds"].append(str(feed) if feed is not None else "")

    sample = [
        {
            "content_hash": content_hash,
            "advisory_ids": values["advisory_ids"],
            "feeds": values["feeds"],
        }
        for content_hash, values in grouped.items()
    ]

    return {
        "duplicate_groups": duplicate_groups,
        "advisories_involved": advisories_involved,
        "sample": sample,
    }


get_content_hash_duplicates = content_hash_duplicates
content_hash_duplicate_stats = content_hash_duplicates
find_content_hash_duplicates = content_hash_duplicates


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
    VulnAdvisory.__table__.create(engine)
    TestingSession = sessionmaker(bind=engine)
    test_db = TestingSession()

    test_db.add_all(
        [
            VulnAdvisory(
                id="a1",
                feed="feed-a",
                source_url="https://example.test/a1",
                content_hash="h1",
            ),
            VulnAdvisory(
                id="a2",
                feed="feed-b",
                source_url="https://example.test/a2",
                content_hash="h1",
            ),
            VulnAdvisory(
                id="a3",
                feed="feed-a",
                source_url="https://example.test/a3",
                content_hash="h2",
            ),
            VulnAdvisory(
                id="a4",
                feed="feed-b",
                source_url="https://example.test/a4",
                content_hash="h3",
            ),
            VulnAdvisory(
                id="a5",
                feed="feed-c",
                source_url="https://example.test/a5",
                content_hash="h4",
            ),
        ]
    )
    test_db.commit()

    def override_get_session():
        yield test_db

    local_app = FastAPI()
    local_app.dependency_overrides[get_session] = override_get_session

    @local_app.get("/api/advisories/content-hash-duplicates")
    def advisory_content_hash_duplicates(db: Session = Depends(get_session)):
        return content_hash_duplicates(db)

    with TestClient(local_app) as client:
        response = client.get("/api/advisories/content-hash-duplicates")
        assert response.status_code == 200
        payload = response.json()
        assert payload["duplicate_groups"] == 1
        assert payload["advisories_involved"] == 2
        assert len(payload["sample"][0]["advisory_ids"]) == 2

    print("PASS")