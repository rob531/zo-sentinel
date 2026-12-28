# services/staged/tool_snapshot_title_length_profile_api/contract.py
"""contract.py -- the service's ACCEPTANCE self-test (the LIVENESS gate).

This is what makes a service "spineful": the promotion gate
(tools/promote_staged_to_active.py) runs THIS file in an isolated subprocess --
`python -m services.staged.tool_snapshot_title_length_profile_api.contract` --
and a zero exit is the proof that the service boots, mounts, serves 200, and
returns a schema-valid body over the REAL data layer (overridden to an
in-memory SQLite for hermeticity). A non-zero exit keeps the service in
staged/.

It must FAIL LOUD, never degrade: an import/env problem is a FAIL (exit 1),
not a silent skip.

Run:  python -m services.staged.tool_snapshot_title_length_profile_api.contract
    ->  prints PASS / FAIL, exits 0/1
"""
from __future__ import annotations

import sys

from datetime import date


def run() -> bool:
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.db import get_session
    from app.models import Base, McpToolListSnapshot

    from .router import router

    eng = create_engine("sqlite://", connect_args={"check_same_thread": False},
                        poolclass=StaticPool)
    Base.metadata.create_all(eng)
    TestingSession = sessionmaker(bind=eng, autoflush=False, autocommit=False)

    source = "seeded-source"
    titles = [
        "",                      # untitled (empty string)
        "ab",                    # band 1-10
        "abcdefghij",            # band 1-10
        "tool-with-eleven-chars",  # band 11-30
        "0123456789abcd",        # band 11-30
        "x" * 40,                # band 31-80
    ]

    s = TestingSession()
    for i, title in enumerate(titles, start=1):
        s.add(McpToolListSnapshot(
            server_id="srv1",
            tool_name="tool_%d" % i,
            title=title,
            description="seeded row %d" % i,
            source=source,
            read_date=date(2024, 1, 1),
        ))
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
    r = c.get("/api/tools/title-length-profile", params={"source": source})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["source"] == source, body
    assert body["total"] == 6, body
    assert body["untitled"] == 1, body
    buckets = {b["band"]: b["count"] for b in body["buckets"]}
    assert buckets.get("11-30") == 2, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001 -- FAIL LOUD, never degrade
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)