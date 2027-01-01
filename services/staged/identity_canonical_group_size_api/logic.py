"""logic.py -- data/computation layer for identity_canonical_group_size_api.

Provides a pure function that aggregates ServerIdentity rows into canonical
groups. Mirrors the style of services/_exemplar/logic.py.
"""

from __future__ import annotations

from typing import Any, Dict, List

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import ServerIdentity


def canonical_group_size(db: Session) -> Dict[str, Any]:
    """Return aggregation of ServerIdentity rows by canonical_server_id.

    The result matches the contract model:
        {
            "canonical_count": int,
            "largest_group": int,
            "groups": [
                {
                    "canonical_server_id": str,
                    "member_count": int,
                    "member_server_ids": [str, ...],
                    "identity_classes": [str, ...],
                    "rules": [str, ...],
                },
                ...
            ],
        }

    Groups are sorted by ``member_count`` descending and limited to the top
    200 entries.
    """
    rows = db.execute(
        select(
            ServerIdentity.canonical_server_id,
            ServerIdentity.server_id,
            ServerIdentity.identity_class,
            ServerIdentity.rule,
        )
    ).all()

    # Aggregate in Python.
    groups: dict[
        str,
        dict[
            str,
            set[str],
        ],
    ] = {}
    for canon_id, server_id, identity_class, rule in rows:
        if canon_id not in groups:
            groups[canon_id] = {
                "member_server_ids": set(),
                "identity_classes": set(),
                "rules": set(),
            }
        grp = groups[canon_id]
        grp["member_server_ids"].add(server_id)
        grp["identity_classes"].add(identity_class)
        grp["rules"].add(rule)

    # Build list of group dicts.
    group_list: List[Dict[str, Any]] = []
    for canon_id, data in groups.items():
        member_ids = sorted(data["member_server_ids"])
        group_list.append(
            {
                "canonical_server_id": canon_id,
                "member_count": len(member_ids),
                "member_server_ids": member_ids,
                "identity_classes": sorted(data["identity_classes"]),
                "rules": sorted(data["rules"]),
            }
        )

    # Sort and limit.
    group_list.sort(key=lambda g: g["member_count"], reverse=True)
    top_groups = group_list[:200]

    canonical_count = len(groups)
    largest_group = top_groups[0]["member_count"] if top_groups else 0

    return {
        "canonical_count": canonical_count,
        "largest_group": largest_group,
        "groups": top_groups,
    }


if __name__ == "__main__":
    # Self‑test using an in‑memory SQLite database.
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    from app.models import Base, ServerIdentity

    engine = create_engine("sqlite:///:memory:", future=True)
    Base.metadata.create_all(engine)
    SessionLocal = sessionmaker(bind=engine, future=True)

    with SessionLocal() as session:
        # Seed three rows as described in the acceptance criteria.
        seed = [
            ServerIdentity(
                server_id="s1",
                base_key="bk1",
                identity_key="ik1",
                identity_class="classA",
                canonical_server_id="canon-1",
                rule="ruleX",
            ),
            ServerIdentity(
                server_id="s2",
                base_key="bk2",
                identity_key="ik2",
                identity_class="classB",
                canonical_server_id="canon-1",
                rule="ruleY",
            ),
            ServerIdentity(
                server_id="s3",
                base_key="bk3",
                identity_key="ik3",
                identity_class="classC",
                canonical_server_id="canon-2",
                rule="ruleZ",
            ),
        ]
        session.add_all(seed)
        session.commit()

        result = canonical_group_size(session)

        assert result["canonical_count"] == 2
        assert result["largest_group"] == 2
        canon1 = next(
            g for g in result["groups"] if g["canonical_server_id"] == "canon-1"
        )
        assert set(canon1["member_server_ids"]) == {"s1", "s2"}
        assert len(result["groups"]) <= 200

        print("PASS")