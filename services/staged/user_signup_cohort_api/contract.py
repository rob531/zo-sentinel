"""contract.py -- the service's ACCEPTANCE self-test (the LIVENESS gate).

Run: python -m services.staged.user_signup_cohort_api.contract
"""
from __future__ import annotations

import sys
from datetime import datetime


def run() -> bool:
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.db import get_session
    from app.models import Base, Org, User

    from .router import router

    eng = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(eng)
    TestingSession = sessionmaker(bind=eng, autoflush=False, autocommit=False)

    now = datetime.now()
    current_month = datetime(now.year, now.month, 1)
    if now.month == 1:
        previous_month = datetime(now.year - 1, 12, 1)
    else:
        previous_month = datetime(now.year, now.month - 1, 1)

    current_key = current_month.strftime("%Y-%m")
    previous_key = previous_month.strftime("%Y-%m")
    expected = {
        current_key: {"created": 2, "local_only": 1},
        previous_key: {"created": 2, "local_only": 1},
    }

    s = TestingSession()
    s.add(Org(id="org-signup-contract", name="Signup Contract Org"))
    s.add_all(
        [
            User(
                id="signup-contract-1",
                email="signup-contract-1@example.test",
                org_id="org-signup-contract",
                password_hash="test",
                role="member",
                created_at=current_month,
                clerk_id=None,
                clerk_synced_via=None,
            ),
            User(
                id="signup-contract-2",
                email="signup-contract-2@example.test",
                org_id="org-signup-contract",
                password_hash="test",
                role="member",
                created_at=current_month,
                clerk_id="clerk-signup-contract-2",
                clerk_synced_via="test",
            ),
            User(
                id="signup-contract-3",
                email="signup-contract-3@example.test",
                org_id="org-signup-contract",
                password_hash="test",
                role="member",
                created_at=previous_month,
                clerk_id=None,
                clerk_synced_via=None,
            ),
            User(
                id="signup-contract-4",
                email="signup-contract-4@example.test",
                org_id="org-signup-contract",
                password_hash="test",
                role="member",
                created_at=previous_month,
                clerk_id="clerk-signup-contract-4",
                clerk_synced_via="test",
            ),
        ]
    )
    s.commit()
    s.close()

    def _override():
        db = TestingSession()
        try:
            yield db
        finally:
            db.close()

    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_session] = _override

    c = TestClient(app)
    r = c.get("/api/users/signup-cohort", params={"months": 2})
    assert r.status_code == 200, r.text

    body = r.json()
    assert body["months"] == 2, body
    assert body["total_created"] == 4, body
    assert body["total_local_only"] == 2, body

    series = {entry["month"]: entry for entry in body["series"]}
    for month, counts in expected.items():
        assert month in series, body
        assert series[month]["created"] == counts["created"], body
        assert series[month]["local_only"] == counts["local_only"], body

    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001 -- FAIL LOUD, never degrade
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)