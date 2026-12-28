"""Data and computation layer for the server identity class mix API."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict

from fastapi import Depends
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import ServerIdentity


def identity_class_mix(db: Session = Depends(get_session)) -> Dict[str, Any]:
    """Return the distribution of servers across identity resolution classes."""
    total = int(
        db.execute(select(func.count(ServerIdentity.server_id))).scalar_one()
    )

    class_rows = db.execute(
        select(
            ServerIdentity.identity_class,
            func.count(ServerIdentity.server_id),
            func.count(func.distinct(ServerIdentity.canonical_server_id)),
        )
        .group_by(ServerIdentity.identity_class)
        .order_by(ServerIdentity.identity_class)
    ).all()

    rule_rows = db.execute(
        select(ServerIdentity.rule, func.count(ServerIdentity.server_id))
        .group_by(ServerIdentity.rule)
        .order_by(ServerIdentity.rule)
    ).all()

    unclassified_rows = db.execute(
        select(ServerIdentity.server_id)
        .where(
            or_(
                ServerIdentity.identity_class.is_(None),
                ServerIdentity.identity_class == "",
            )
        )
        .order_by(ServerIdentity.server_id)
    ).scalars().all()

    distinct_canonical = int(
        db.execute(
            select(func.count(func.distinct(ServerIdentity.canonical_server_id)))
        ).scalar_one()
    )
    distinct_servers = int(
        db.execute(select(func.count(func.distinct(ServerIdentity.server_id)))).scalar_one()
    )

    by_class = [
        {
            "identity_class": identity_class or "unclassified",
            "count": int(count),
            "distinct_canonical": int(distinct_canonical_count),
        }
        for identity_class, count, distinct_canonical_count in class_rows
    ]
    by_rule = [
        {"rule": rule or "unknown", "count": int(count)}
        for rule, count in rule_rows
    ]

    canonicalisation_ratio = (
        distinct_canonical / distinct_servers if distinct_servers else 0.0
    )

    return {
        "total": total,
        "by_class": by_class,
        "by_rule": by_rule,
        "unclassified": {
            "server_ids": [str(server_id) for server_id in unclassified_rows],
            "count": len(unclassified_rows),
        },
        "canonicalisation_ratio": canonicalisation_ratio,
        "generated_at": datetime.now(timezone.utc).isoformat(),
    }


get_identity_class_mix = identity_class_mix
get_class_mix = identity_class_mix


if __name__ == "__main__":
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
    ServerIdentity.__table__.create(engine)
    TestingSession = sessionmaker(bind=engine)
    test_db = TestingSession()

    test_db.add_all(
        [
            ServerIdentity(
                server_id="server-1",
                base_key="registry:one",
                identity_key="registry:one",
                identity_class="exact",
                canonical_server_id="canonical-1",
                rule="exact-match",
            ),
            ServerIdentity(
                server_id="server-2",
                base_key="registry:two",
                identity_key="registry:two",
                identity_class="exact",
                canonical_server_id="canonical-1",
                rule="registry-match",
            ),
            ServerIdentity(
                server_id="server-3",
                base_key="registry:three",
                identity_key="registry:three",
                identity_class="provider",
                canonical_server_id="canonical-2",
                rule="exact-match",
            ),
        ]
    )
    test_db.commit()

    test_app = FastAPI()

    @test_app.get("/api/identity/class-mix")
    def class_mix_endpoint(db: Session = Depends(get_session)):
        return identity_class_mix(db)

    test_app.dependency_overrides[get_session] = lambda: test_db

    response = TestClient(test_app).get("/api/identity/class-mix")
    assert response.status_code == 200
    payload = response.json()
    assert payload["total"] == 3
    assert any(
        item["identity_class"] == "exact" and item["count"] == 2
        for item in payload["by_class"]
    )
    assert payload["canonicalisation_ratio"] == 2 / 3

    test_db.close()
    print("PASS")