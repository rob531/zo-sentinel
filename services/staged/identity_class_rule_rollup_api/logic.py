"""Data and computation layer for the server-identity class/rule rollup."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, List, Optional

from fastapi import Depends, FastAPI
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import ServerIdentity


def _isoformat(value: Any) -> Optional[str]:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.isoformat()
    return str(value)


def identity_class_rule_rollup(
    db: Session, identity_class: Optional[str] = None
) -> Dict[str, Any]:
    """Build a class/rule rollup from the real server_identity table."""
    filters = []
    if identity_class is not None:
        filters.append(ServerIdentity.identity_class == identity_class)

    total_servers = int(
        db.execute(
            select(func.count(ServerIdentity.server_id)).where(*filters)
        ).scalar_one()
    )
    total_classes = int(
        db.execute(
            select(func.count(func.distinct(ServerIdentity.identity_class))).where(
                *filters
            )
        ).scalar_one()
    )

    group_rows = db.execute(
        select(
            ServerIdentity.identity_class,
            ServerIdentity.rule,
            func.count(ServerIdentity.server_id),
            func.count(func.distinct(ServerIdentity.server_id)),
            func.count(func.distinct(ServerIdentity.canonical_server_id)),
            func.max(ServerIdentity.updated_at),
        )
        .where(*filters)
        .group_by(ServerIdentity.identity_class, ServerIdentity.rule)
    ).all()

    classes: List[Dict[str, Any]] = []
    for group_class, rule, row_count, distinct_servers, distinct_canonical, newest in group_rows:
        classes.append(
            {
                "identity_class": str(group_class),
                "rule": rule,
                "row_count": int(row_count),
                "distinct_servers": int(distinct_servers),
                "distinct_canonical": int(distinct_canonical),
                "share": (int(row_count) / total_servers) if total_servers else 0.0,
                "newest_updated_at": _isoformat(newest),
            }
        )
    classes.sort(
        key=lambda item: (
            item["identity_class"],
            item["rule"] is None,
            item["rule"] or "",
        )
    )

    class_rows = db.execute(
        select(
            ServerIdentity.identity_class,
            func.count(func.distinct(ServerIdentity.server_id)),
            func.count(func.distinct(ServerIdentity.canonical_server_id)),
        )
        .where(*filters)
        .group_by(ServerIdentity.identity_class)
    ).all()

    class_totals: List[Dict[str, Any]] = [
        {
            "identity_class": str(group_class),
            "distinct_canonical": int(distinct_canonical),
            "distinct_servers": int(distinct_servers),
        }
        for group_class, distinct_servers, distinct_canonical in class_rows
    ]
    class_totals.sort(key=lambda item: item["identity_class"])

    return {
        "total_servers": total_servers,
        "total_classes": total_classes,
        "classes": classes,
        "class_totals": class_totals,
    }


class_rollup = identity_class_rule_rollup
get_class_rollup = identity_class_rule_rollup
identity_class_rollup = identity_class_rule_rollup


if __name__ == "__main__":
    from datetime import timezone

    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    test_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    ServerIdentity.__table__.create(test_engine)
    TestSession = sessionmaker(bind=test_engine, expire_on_commit=False)

    with TestSession() as db:
        db.add_all(
            [
                ServerIdentity(
                    server_id="server-1",
                    base_key="base-a",
                    identity_key="identity-a-1",
                    identity_class="alpha",
                    canonical_server_id="canonical-1",
                    rule="rule-a",
                    set_at=datetime(2025, 1, 1, tzinfo=timezone.utc),
                    updated_at=datetime(2025, 1, 1, tzinfo=timezone.utc),
                ),
                ServerIdentity(
                    server_id="server-2",
                    base_key="base-a",
                    identity_key="identity-a-2",
                    identity_class="alpha",
                    canonical_server_id="canonical-1",
                    rule="rule-a",
                    set_at=datetime(2025, 1, 2, tzinfo=timezone.utc),
                    updated_at=datetime(2025, 1, 2, tzinfo=timezone.utc),
                ),
                ServerIdentity(
                    server_id="server-3",
                    base_key="base-a",
                    identity_key="identity-a-3",
                    identity_class="alpha",
                    canonical_server_id="canonical-2",
                    rule="rule-a",
                    set_at=datetime(2025, 1, 3, tzinfo=timezone.utc),
                    updated_at=datetime(2025, 1, 3, tzinfo=timezone.utc),
                ),
                ServerIdentity(
                    server_id="server-4",
                    base_key="base-b",
                    identity_key="identity-b-1",
                    identity_class="beta",
                    canonical_server_id="canonical-3",
                    rule="rule-b",
                    set_at=datetime(2025, 1, 4, tzinfo=timezone.utc),
                    updated_at=datetime(2025, 1, 4, tzinfo=timezone.utc),
                ),
                ServerIdentity(
                    server_id="server-5",
                    base_key="base-b",
                    identity_key="identity-b-2",
                    identity_class="beta",
                    canonical_server_id="canonical-4",
                    rule="rule-b",
                    set_at=datetime(2025, 1, 5, tzinfo=timezone.utc),
                    updated_at=datetime(2025, 1, 5, tzinfo=timezone.utc),
                ),
            ]
        )
        db.commit()

    def override_get_session():
        with TestSession() as db:
            yield db

    that_app = FastAPI()

    @that_app.get("/api/identity/class-rollup")
    def read_class_rollup(
        identity_class: Optional[str] = None,
        db: Session = Depends(get_session),
    ):
        return identity_class_rule_rollup(db, identity_class)

    that_app.dependency_overrides[get_session] = override_get_session

    with TestClient(that_app) as client:
        response = client.get("/api/identity/class-rollup")
        assert response.status_code == 200
        payload = response.json()
        assert payload["total_servers"] == 5
        assert payload["total_classes"] == 2

        alpha_rule_a = next(
            item
            for item in payload["classes"]
            if item["identity_class"] == "alpha" and item["rule"] == "rule-a"
        )
        assert alpha_rule_a["row_count"] == 3
        assert alpha_rule_a["distinct_canonical"] == 2

        class_names = {item["identity_class"] for item in payload["class_totals"]}
        assert class_names == {"alpha", "beta"}

        filtered = client.get(
            "/api/identity/class-rollup", params={"identity_class": "beta"}
        )
        assert filtered.status_code == 200
        filtered_payload = filtered.json()
        assert filtered_payload["total_servers"] == 2
        assert filtered_payload["total_classes"] == 1
        assert filtered_payload["class_totals"][0]["identity_class"] == "beta"

    print("PASS")