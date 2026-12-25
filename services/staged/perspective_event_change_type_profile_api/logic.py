"""Data and computation layer for the perspective event change-type profile."""

from __future__ import annotations

from collections import Counter
from datetime import datetime, timezone
from typing import Any, Iterable, Mapping

from fastapi import Depends, FastAPI
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import PerspectiveEvent


def _value(row: Any, name: str) -> Any:
    if isinstance(row, Mapping):
        return row.get(name)
    mapping = getattr(row, "_mapping", None)
    if mapping is not None:
        return mapping.get(name)
    return getattr(row, name, None)


def compute_change_type_profile(rows: Iterable[Any]) -> dict[str, Any]:
    """Compute change-type and tier-transition counts for perspective events."""
    change_counts: Counter[str] = Counter()
    tier_counts: Counter[tuple[str, str]] = Counter()
    total_events = 0
    unseen_count = 0

    for row in rows:
        total_events += 1

        change_type = _value(row, "change_type")
        change_label = str(change_type) if change_type is not None else "unknown"
        change_counts[change_label] += 1

        old_tier = _value(row, "old_tier")
        new_tier = _value(row, "new_tier")
        old_label = str(old_tier) if old_tier is not None else "unknown"
        new_label = str(new_tier) if new_tier is not None else "unknown"
        tier_counts[(old_label, new_label)] += 1

        if not bool(_value(row, "seen")):
            unseen_count += 1

    return {
        "total_events": total_events,
        "change_types": [
            {"change_type": change_type, "count": count}
            for change_type, count in sorted(change_counts.items())
        ],
        "tier_moves": [
            {"from": old_tier, "to": new_tier, "count": count}
            for (old_tier, new_tier), count in sorted(tier_counts.items())
        ],
        "unseen_count": unseen_count,
        "generated_at": datetime.now(timezone.utc).isoformat(),
    }


def fetch_perspective_events(db: Session) -> list[PerspectiveEvent]:
    """Read perspective events through the real app SQLAlchemy session."""
    return list(db.execute(select(PerspectiveEvent)).scalars().all())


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
    PerspectiveEvent.__table__.create(bind=engine)
    testing_session = sessionmaker(bind=engine)()

    testing_session.add_all(
        [
            PerspectiveEvent(
                id=1,
                perspective_id=1,
                server_id=101,
                change_type="added",
                old_tier=None,
                new_tier="A",
                seen=True,
            ),
            PerspectiveEvent(
                id=2,
                perspective_id=1,
                server_id=102,
                change_type="added",
                old_tier=None,
                new_tier="B",
                seen=True,
            ),
            PerspectiveEvent(
                id=3,
                perspective_id=1,
                server_id=103,
                change_type="tier_up",
                old_tier="A",
                new_tier="B",
                seen=False,
            ),
            PerspectiveEvent(
                id=4,
                perspective_id=1,
                server_id=104,
                change_type="tier_up",
                old_tier="B",
                new_tier="C",
                seen=True,
            ),
        ]
    )
    testing_session.commit()

    test_app = FastAPI()

    @test_app.get("/api/perspectives/change-type-profile")
    def change_type_profile(db: Session = Depends(get_session)):
        return compute_change_type_profile(fetch_perspective_events(db))

    test_app.dependency_overrides[get_session] = lambda: testing_session

    response = TestClient(test_app).get("/api/perspectives/change-type-profile")
    assert response.status_code == 200
    payload = response.json()
    assert payload["total_events"] == 4
    assert len(payload["change_types"]) == 2
    assert payload["unseen_count"] == 1
    print("PASS")