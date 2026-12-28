from __future__ import annotations

import sys


def run() -> bool:
    from datetime import date, datetime, timedelta
    from urllib.parse import quote

    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.db import get_session
    from app.models import Base, McpServerRegistry

    from .router import router

    eng = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(eng)
    TestingSession = sessionmaker(bind=eng, autoflush=False, autocommit=False)

    source = "contract-source"
    today = date.today()
    day_one = today - timedelta(days=1)
    day_two = today - timedelta(days=2)

    seed_rows = [
        ("contract-1", "A", "HIGH_RISK_ISOLATED", day_one),
        ("contract-2", "B", "HIGH_RISK_ISOLATED", day_one),
        ("contract-3", "C", "TRUSTED_GENERAL", day_one),
        ("contract-4", "D", "TRUSTED_RESEARCH", day_two),
    ]

    s = TestingSession()
    s.add_all(
        McpServerRegistry(
            server_id=server_id,
            name=name,
            risk_tier=risk_tier,
            registry_source=source,
            last_seen=datetime.combine(seen_date, datetime.min.time()),
        )
        for server_id, name, risk_tier, seen_date in seed_rows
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

    expected = {
        (seen_date.isoformat(), risk_tier): 2
        if risk_tier == "HIGH_RISK_ISOLATED"
        else 1
        for _, _, risk_tier, seen_date in seed_rows
    }

    with TestClient(app) as client:
        response = client.get(
            "/api/risk/tier-trend",
            params={"days": 30, "source": source},
        )
        assert response.status_code == 200, response.text
        body = response.json()

    assert body["days"] == 30, body
    assert len(body["series"]) == len(expected), body
    actual = {
        (item["date"], item["tier"]): item["count"]
        for item in body["series"]
    }
    assert actual == expected, body
    assert body["totals"]["HIGH_RISK_ISOLATED"] == 2, body
    assert sum(body["totals"].values()) == 4, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001 -- FAIL LOUD, never degrade
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)