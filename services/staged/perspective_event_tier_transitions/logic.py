"""Data and computation layer for perspective event tier transitions."""
from __future__ import annotations

from typing import Dict

from fastapi import Depends, FastAPI
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import PerspectiveEvent


def get_tier_transitions(db: Session) -> Dict[str, object]:
    """Return tier movements, change-type counts, and event totals."""
    transition_rows = db.execute(
        select(
            func.coalesce(PerspectiveEvent.old_tier, "NONE").label("from_tier"),
            func.coalesce(PerspectiveEvent.new_tier, "NONE").label("to_tier"),
            func.count(PerspectiveEvent.id).label("count"),
        )
        .group_by(
            func.coalesce(PerspectiveEvent.old_tier, "NONE"),
            func.coalesce(PerspectiveEvent.new_tier, "NONE"),
        )
        .order_by(
            func.coalesce(PerspectiveEvent.old_tier, "NONE"),
            func.coalesce(PerspectiveEvent.new_tier, "NONE"),
        )
    ).all()

    change_type_rows = db.execute(
        select(
            PerspectiveEvent.change_type,
            func.count(PerspectiveEvent.id).label("count"),
        )
        .group_by(PerspectiveEvent.change_type)
        .order_by(PerspectiveEvent.change_type)
    ).all()

    totals_row = db.execute(
        select(
            func.count(PerspectiveEvent.id),
            func.count(func.distinct(PerspectiveEvent.perspective_id)),
            func.count(func.distinct(PerspectiveEvent.server_id)),
        )
    ).one()

    unseen = db.execute(
        select(func.count(PerspectiveEvent.id)).where(
            PerspectiveEvent.seen.is_(False)
        )
    ).scalar_one()

    return {
        "transitions": [
            {
                "from_tier": from_tier,
                "to_tier": to_tier,
                "count": int(count),
            }
            for from_tier, to_tier, count in transition_rows
        ],
        "change_types": [
            {"change_type": change_type, "count": int(count)}
            for change_type, count in change_type_rows
        ],
        "totals": {
            "events": int(totals_row[0]),
            "perspectives": int(totals_row[1]),
            "servers": int(totals_row[2]),
            "unseen": int(unseen),
        },
    }


def _self_test() -> None:
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    PerspectiveEvent.__table__.create(engine)
    session_factory = sessionmaker(bind=engine, expire_on_commit=False)

    with session_factory() as db:
        db.add_all(
            [
                PerspectiveEvent(
                    perspective_id=101,
                    server_id=201,
                    change_type="first_seen",
                    old_tier=None,
                    new_tier="TIER1",
                    seen=True,
                ),
                PerspectiveEvent(
                    perspective_id=101,
                    server_id=201,
                    change_type="tier_changed",
                    old_tier="TIER1",
                    new_tier="TIER2",
                    seen=True,
                ),
                PerspectiveEvent(
                    perspective_id=102,
                    server_id=202,
                    change_type="tier_changed",
                    old_tier="TIER2",
                    new_tier="TIER2",
                    seen=True,
                ),
                PerspectiveEvent(
                    perspective_id=102,
                    server_id=202,
                    change_type="tier_changed",
                    old_tier="TIER3",
                    new_tier="TIER4",
                    seen=False,
                ),
            ]
        )
        db.commit()

        def override_get_session():
            yield db

        that_app = FastAPI()

        @that_app.get("/api/perspective-events/tier-transitions")
        def tier_transitions_route(db: Session = Depends(get_session)):
            return get_tier_transitions(db)

        that_app.dependency_overrides[get_session] = override_get_session
        response = TestClient(that_app).get(
            "/api/perspective-events/tier-transitions"
        )

        assert response.status_code == 200
        payload = response.json()
        assert payload["totals"]["events"] == 4
        assert payload["totals"]["perspectives"] == 2
        assert payload["totals"]["servers"] == 2
        assert payload["totals"]["unseen"] == 1
        assert any(
            transition["from_tier"] == "NONE"
            for transition in payload["transitions"]
        )

    engine.dispose()
    print("PASS")


if __name__ == "__main__":
    _self_test()