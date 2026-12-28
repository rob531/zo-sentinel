from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Dict, List, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import VulnLink


_BANDS = (
    ("0-1d", 0.0, 1.0),
    ("1-7d", 1.0, 7.0),
    ("7-30d", 7.0, 30.0),
    ("30-90d", 30.0, 90.0),
    ("90d+", 90.0, None),
)


def _utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _band_for(age_seconds: float) -> str:
    age_days = max(0.0, age_seconds / 86400.0)
    for name, lower, upper in _BANDS:
        if age_days >= lower and (upper is None or age_days < upper):
            return name
    return "90d+"


def linked_age_distribution(
    db: Session, now: Optional[datetime] = None
) -> Dict[str, object]:
    """Return linked vulnerability age bands and per-match-basis statistics."""
    reference = _utc(now or datetime.now(timezone.utc))
    links = list(db.execute(select(VulnLink)).scalars().all())

    counts = {name: 0 for name, _, _ in _BANDS}
    breakdown: Dict[str, Dict[str, object]] = {}
    oldest: Optional[datetime] = None
    newest: Optional[datetime] = None

    for link in links:
        linked_at = _utc(link.linked_at)
        age_seconds = (reference - linked_at).total_seconds()
        counts[_band_for(age_seconds)] += 1

        if oldest is None or linked_at < oldest:
            oldest = linked_at
        if newest is None or linked_at > newest:
            newest = linked_at

        basis = str(link.match_basis)
        if basis not in breakdown:
            breakdown[basis] = {"count": 0, "oldest": None, "newest": None}
        item = breakdown[basis]
        item["count"] = int(item["count"]) + 1
        if item["oldest"] is None or linked_at < item["oldest"]:
            item["oldest"] = linked_at
        if item["newest"] is None or linked_at > item["newest"]:
            item["newest"] = linked_at

    total = len(links)
    bands: List[Dict[str, object]] = []
    for name, _, _ in _BANDS:
        count = counts[name]
        bands.append(
            {
                "band": name,
                "count": count,
                "pct": round((count / total) * 100.0, 2) if total else 0.0,
            }
        )

    return {
        "total": total,
        "bands": bands,
        "oldest_linked_at": oldest,
        "newest_linked_at": newest,
        "generated_at": reference,
        "match_basis": breakdown,
    }


# Backwards-compatible names for callers using the service naming convention.
build_linked_age_distribution = linked_age_distribution
get_linked_age_distribution = linked_age_distribution
compute_linked_age_distribution = linked_age_distribution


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
    VulnLink.__table__.create(bind=test_engine)
    test_session_factory = sessionmaker(bind=test_engine, expire_on_commit=False)
    test_db = test_session_factory()

    reference = datetime.now(timezone.utc)
    test_db.add_all(
        [
            VulnLink(
                id=1,
                advisory_id=1,
                server_id=1,
                match_basis="cve",
                match_value="CVE-TEST-0001",
                match_confidence=0.99,
                linked_at=reference,
            ),
            VulnLink(
                id=2,
                advisory_id=2,
                server_id=2,
                match_basis="package",
                match_value="test-package@1.0.0",
                match_confidence=0.90,
                linked_at=reference - timedelta(days=3),
            ),
            VulnLink(
                id=3,
                advisory_id=3,
                server_id=3,
                match_basis="cve",
                match_value="CVE-TEST-0003",
                match_confidence=0.85,
                linked_at=reference - timedelta(days=45),
            ),
        ]
    )
    test_db.commit()

    def override_get_session():
        yield test_db

    test_app = FastAPI()
    test_app.dependency_overrides[get_session] = override_get_session

    @test_app.get("/linked-age")
    def linked_age_route(db: Session = Depends(get_session)):
        return linked_age_distribution(db)

    response = TestClient(test_app).get("/linked-age")
    payload = response.json()

    assert response.status_code == 200
    assert payload["total"] == 3
    assert sum(band["count"] for band in payload["bands"]) == 3
    assert any(
        band["band"] == "30-90d" and band["count"] == 1
        for band in payload["bands"]
    )
    assert set(payload["match_basis"]) == {"cve", "package"}

    test_db.close()
    test_engine.dispose()
    print("PASS")