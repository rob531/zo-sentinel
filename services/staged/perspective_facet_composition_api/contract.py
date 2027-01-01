"""contract.py -- the service's ACCEPTANCE self‑test.

Runs the service in an isolated subprocess with an in‑memory SQLite DB,
seeds test data, mounts the router, and validates the HTTP response.
"""

from __future__ import annotations

import sys
from typing import Any

def run() -> bool:
    """Execute the self‑test.

    Returns:
        True if all assertions pass.
    """
    # FastAPI & testing utilities
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    # SQLAlchemy in‑memory engine
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    # Real application data layer
    from app.db import get_session
    from app.models import Base, Perspective

    # Router under test
    from .router import router

    # ------------------------------------------------------------------
    # Build an in‑memory SQLite DB that mimics the real schema
    # ------------------------------------------------------------------
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    TestingSession = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    # ------------------------------------------------------------------
    # Seed the DB with deterministic test rows
    # ------------------------------------------------------------------
    sess = TestingSession()
    sess.add(
        Perspective(
            id="p1",
            name="Perspective 1",
            org_id="org1",
            facet_filters={"tier": ["HIGH_RISK_ISOLATED"], "source": "npm"},
            created_by="u1",
            description="d1",
        )
    )
    sess.add(
        Perspective(
            id="p2",
            name="Perspective 2",
            org_id="org1",
            facet_filters={"source": "npm"},
            created_by="u2",
            description="d2",
        )
    )
    sess.add(
        Perspective(
            id="p3",
            name="Perspective 3",
            org_id="org1",
            facet_filters=None,
            created_by="u3",
            description="d3",
        )
    )
    sess.commit()
    sess.close()

    # ------------------------------------------------------------------
    # Dependency override to inject the testing session
    # ------------------------------------------------------------------
    def _override():
        db = TestingSession()
        try:
            yield db
        finally:
            db.close()

    # ------------------------------------------------------------------
    # Assemble FastAPI app with the router
    # ------------------------------------------------------------------
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_session] = _override

    # ------------------------------------------------------------------
    # Execute the request and validate the contract
    # ------------------------------------------------------------------
    client = TestClient(app)
    response = client.get("/api/perspectives/facet-composition")
    assert response.status_code == 200, f"status {response.status_code}: {response.text}"
    body: dict[str, Any] = response.json()
    facets = body.get("facets", [])
    assert isinstance(facets, list), f"facets not a list: {facets!r}"

    # Helper to locate a facet entry
    def find_facet(key: str) -> dict[str, Any] | None:
        for f in facets:
            if f.get("facet") == key:
                return f
        return None

    # Validate "source" facet
    src = find_facet("source")
    assert src is not None, "facet 'source' missing"
    assert src.get("perspectives") == 2, f"source perspectives {src.get('perspectives')}"
    assert src.get("distinct_values") == 1, f"source distinct_values {src.get('distinct_values')}"
    assert src.get("top_value") == "npm", f"source top_value {src.get('top_value')}"
    assert src.get("top_value_count") == 2, f"source top_value_count {src.get('top_value_count')}"

    # Validate "tier" facet
    tier = find_facet("tier")
    assert tier is not None, "facet 'tier' missing"
    assert tier.get("perspectives") == 1, f"tier perspectives {tier.get('perspectives')}"
    # distinct values for tier should be 1 (the list ["HIGH_RISK_ISOLATED"] collapsed)
    assert tier.get("distinct_values") == 1, f"tier distinct_values {tier.get('distinct_values')}"
    assert tier.get("top_value") == "HIGH_RISK_ISOLATED", f"tier top_value {tier.get('top_value')}"
    assert tier.get("top_value_count") == 1, f"tier top_value_count {tier.get('top_value_count')}"

    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print(f"FAIL: {exc!r}")
        sys.exit(1)
    print("PASS")
    sys.exit(0)