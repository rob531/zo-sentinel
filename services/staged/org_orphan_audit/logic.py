"""logic.py -- data/computation for the org_orphan_audit service.

Provides a read‑only audit of referential integrity between Org, User and
ApiKey tables. The function returns three buckets:

* users_with_missing_org – list of dicts with ``id`` and ``email`` for users
  whose ``org_id`` does not reference an existing Org (including NULL org_id).

* api_keys_with_missing_org – list of dicts with ``id`` and ``label`` for API
  keys whose ``org_id`` does not reference an existing Org.

* orgs_with_no_members – list of dicts with ``id``, ``name`` and ``user_count``
  for organisations that have zero associated users.
"""

from __future__ import annotations

from typing import Dict, List

from sqlalchemy import exists, func, select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import ApiKey, Org, User


def orphan_audit(db: Session) -> Dict[str, List[Dict[str, object]]]:
    """Run the orphan‑audit query suite.

    The function is pure aside from the supplied ``db`` session and returns a
    mapping with the three buckets described in the module docstring.
    """
    # ------------------------------------------------------------------ #
    # Users whose org_id does not exist (or is NULL)
    # ------------------------------------------------------------------ #
    users_missing_stmt = (
        select(User.id, User.email)
        .where(~exists().where(Org.id == User.org_id))
    )
    users_missing_rows = db.execute(users_missing_stmt).all()
    users_with_missing_org = [
        {"id": uid, "email": email} for uid, email in users_missing_rows
    ]

    # ------------------------------------------------------------------ #
    # API keys whose org_id does not exist (or is NULL)
    # ------------------------------------------------------------------ #
    api_keys_missing_stmt = (
        select(ApiKey.id, ApiKey.label)
        .where(~exists().where(Org.id == ApiKey.org_id))
    )
    api_keys_missing_rows = db.execute(api_keys_missing_stmt).all()
    api_keys_with_missing_org = [
        {"id": kid, "label": label} for kid, label in api_keys_missing_rows
    ]

    # ------------------------------------------------------------------ #
    # Orgs that have no members (user count == 0)
    # ------------------------------------------------------------------ #
    orgs_no_members_stmt = (
        select(
            Org.id,
            Org.name,
            func.count(User.id).label("user_count"),
        )
        .outerjoin(User, User.org_id == Org.id)
        .group_by(Org.id, Org.name)
        .having(func.count(User.id) == 0)
    )
    orgs_no_members_rows = db.execute(orgs_no_members_stmt).all()
    orgs_with_no_members = [
        {"id": oid, "name": name, "user_count": int(cnt)}
        for oid, name, cnt in orgs_no_members_rows
    ]

    return {
        "users_with_missing_org": users_with_missing_org,
        "api_keys_with_missing_org": api_keys_with_missing_org,
        "orgs_with_no_members": orgs_with_no_members,
    }


# -------------------------------------------------------------------------- #
# Self‑test (executed when the module is run directly)
# -------------------------------------------------------------------------- #
if __name__ == "__main__":
    from fastapi import Depends, FastAPI
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    # In‑memory SQLite for the self‑test – mirrors the real models.
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    # Create tables
    from app.models import Base  # type: ignore  # noqa: E402

    Base.metadata.create_all(engine)

    SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    # Dependency override for the test FastAPI app
    def get_test_session() -> Session:
        db = SessionLocal()
        try:
            yield db
        finally:
            db.close()

    app = FastAPI()

    @app.get("/api/audit/orphan-orgs")
    def audit_endpoint(db: Session = Depends(get_test_session)):
        return orphan_audit(db)

    # Seed data according to the acceptance spec
    with SessionLocal() as db:
        # Orgs
        org1 = Org(id="org-1", name="Org One")
        org2 = Org(id="org-2", name="Org Two")
        db.add_all([org1, org2])

        # Users (one with missing org)
        user1 = User(
            id="u-1",
            email="alice@example.com",
            org_id="org-1",
            password_hash="hash",
            role="member",
        )
        user2 = User(
            id="u-2",
            email="bob@example.com",
            org_id="org-1",
            password_hash="hash",
            role="member",
        )
        user3 = User(
            id="u-3",
            email="charlie@example.com",
            org_id="missing-org",
            password_hash="hash",
            role="member",
        )
        db.add_all([user1, user2, user3])

        # API keys (one with missing org)
        key1 = ApiKey(
            id="k-1",
            org_id="org-1",
            key_hash="hash1",
            label="Key One",
        )
        key2 = ApiKey(
            id="k-2",
            org_id="missing-org",
            key_hash="hash2",
            label="Key Two",
        )
        db.add_all([key1, key2])

        db.commit()

        # Run audit
        result = orphan_audit(db)

    # Assertions per contract
    assert isinstance(result, dict)
    assert set(result.keys()) == {
        "users_with_missing_org",
        "api_keys_with_missing_org",
        "orgs_with_no_members",
    }

    assert len(result["users_with_missing_org"]) == 1
    assert result["users_with_missing_org"][0]["email"] == "charlie@example.com"

    assert len(result["api_keys_with_missing_org"]) == 1
    assert result["api_keys_with_missing_org"][0]["label"] == "Key Two"

    # Org Two has no members
    assert len(result["orgs_with_no_members"]) == 1
    assert result["orgs_with_no_members"][0]["name"] == "Org Two"

    print("PASS")