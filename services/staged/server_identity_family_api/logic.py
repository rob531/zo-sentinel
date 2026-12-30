"""logic.py -- the service's data/computation layer (one concern, one file).

The identity-family view is computed from the authoritative server_identity
records.  All filtering and ordering are performed in Python after one
SQLAlchemy query so the same behavior is available to the contract test.
"""
from __future__ import annotations

from typing import Dict, List, Optional

from fastapi import Depends, FastAPI, Query
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.db import get_session
from app.models import ServerIdentity


def _clamp_limit(limit: int) -> int:
    return max(1, min(500, int(limit)))


def identity_family_summary(
    db: Session,
    limit: int = 50,
    class_filter: Optional[str] = None,
) -> dict:
    """Compute canonical identity-family statistics from server_identity rows.

    The query is intentionally a single SELECT.  Grouping, distinct-class
    counting, family ordering, and member truncation are done in Python.
    """
    bounded_limit = _clamp_limit(limit)
    statement = select(
        ServerIdentity.server_id,
        ServerIdentity.canonical_server_id,
        ServerIdentity.identity_class,
        ServerIdentity.rule,
    ).order_by(ServerIdentity.server_id)

    if class_filter is not None:
        statement = statement.where(ServerIdentity.identity_class == class_filter)

    rows = db.execute(statement).all()

    families_by_canonical: Dict[str, Dict[str, object]] = {}
    class_servers: Dict[str, set[str]] = {}
    class_families: Dict[str, set[str]] = {}

    for server_id, canonical_server_id, identity_class, rule in rows:
        server_id = str(server_id)
        canonical = str(canonical_server_id)
        identity_class = str(identity_class)

        family = families_by_canonical.setdefault(
            canonical,
            {
                "members": [],
                "identity_classes": set(),
                "rule": rule,
            },
        )
        family["members"].append(server_id)  # type: ignore[union-attr]
        family["identity_classes"].add(identity_class)  # type: ignore[union-attr]
        if family["rule"] is None and rule is not None:
            family["rule"] = rule

        class_servers.setdefault(identity_class, set()).add(server_id)
        class_families.setdefault(identity_class, set()).add(canonical)

    class_counts = {
        identity_class: {
            "servers": len(class_servers[identity_class]),
            "families": len(class_families[identity_class]),
        }
        for identity_class in sorted(class_servers)
    }

    ordered_families = sorted(
        families_by_canonical.items(),
        key=lambda item: (-len(item[1]["members"]), item[0]),  # type: ignore[arg-type]
    )

    family_list: List[dict] = []
    for canonical, family in ordered_families:
        members = sorted(family["members"])  # type: ignore[arg-type]
        family_list.append(
            {
                "canonical_server_id": canonical,
                "member_count": len(members),
                "identity_classes": sorted(family["identity_classes"]),  # type: ignore[arg-type]
                "rule": family["rule"],
                "members": members[:20],
            }
        )

    return {
        "total_distinct_servers": len({str(row[0]) for row in rows}),
        "class_counts": class_counts,
        "families": family_list[:bounded_limit],
        "truncated": len(family_list) > bounded_limit,
    }


# Keep descriptive aliases available to thin routers and service contracts.
def get_identity_families(
    db: Session,
    limit: int = 50,
    class_filter: Optional[str] = None,
) -> dict:
    return identity_family_summary(db, limit=limit, class_filter=class_filter)


def compute_identity_families(
    db: Session,
    limit: int = 50,
    class_filter: Optional[str] = None,
) -> dict:
    return identity_family_summary(db, limit=limit, class_filter=class_filter)


def _self_test() -> None:
    """Exercise the computation against a local SQLite contract store."""
    from sqlalchemy import create_engine

    engine = create_engine("sqlite:///:memory:")
    ServerIdentity.__table__.create(engine)
    local_session = sessionmaker(bind=engine)

    with local_session() as db:
        db.add_all(
            [
                ServerIdentity(
                    server_id="server-a",
                    base_key="registry/a",
                    identity_key="identity/a",
                    identity_class="exact",
                    canonical_server_id="canonical-a",
                    rule="same-registration",
                ),
                ServerIdentity(
                    server_id="server-b",
                    base_key="registry/b",
                    identity_key="identity/b",
                    identity_class="exact",
                    canonical_server_id="canonical-a",
                    rule="same-registration",
                ),
                ServerIdentity(
                    server_id="server-c",
                    base_key="registry/c",
                    identity_key="identity/c",
                    identity_class="exact",
                    canonical_server_id="canonical-a",
                    rule="same-registration",
                ),
                ServerIdentity(
                    server_id="server-d",
                    base_key="registry/d",
                    identity_key="identity/d",
                    identity_class="alias",
                    canonical_server_id="canonical-b",
                    rule="alias-match",
                ),
                ServerIdentity(
                    server_id="server-e",
                    base_key="registry/e",
                    identity_key="identity/e",
                    identity_class="package",
                    canonical_server_id="canonical-c",
                    rule="package-match",
                ),
            ]
        )
        db.commit()

        test_app = FastAPI()

        def override_get_session():
            with local_session() as session:
                yield session

        test_app.dependency_overrides[get_session] = override_get_session

        @test_app.get("/api/identity/families")
        def identity_families(
            limit: int = 50,
            class_filter: Optional[str] = Query(default=None, alias="class"),
            db: Session = Depends(get_session),
        ):
            return identity_family_summary(db, limit=limit, class_filter=class_filter)

        result = identity_family_summary(db)
        assert result["total_distinct_servers"] == 5
        assert result["families"][0]["member_count"] == 3
        assert result["class_counts"]["exact"]["families"] == 1
        assert result["class_counts"]["exact"]["servers"] == 3

    print("PASS")


if __name__ == "__main__":
    _self_test()