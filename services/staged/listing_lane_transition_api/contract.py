"""Acceptance self-test for the listing lane transition API."""

from __future__ import annotations

import sys
from datetime import datetime, timedelta


def run() -> bool:
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine, event
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.db import get_session
    from app.models import McpListingHistory
    from .router import router

    def _date_trunc(part: str, value: object) -> object:
        if part.lower() != "day":
            return value
        if isinstance(value, datetime):
            return value.strftime("%Y-%m-%d")
        if isinstance(value, str):
            return value[:10]
        return value

    def _register_sqlite_functions(dbapi_connection, _connection_record) -> None:
        dbapi_connection.create_function("date_trunc", 2, _date_trunc)

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    event.listen(engine, "connect", _register_sqlite_functions)
    McpListingHistory.__table__.create(engine)

    testing_session = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    now = datetime.utcnow()
    day_one = now - timedelta(days=1)
    day_two = now - timedelta(days=2)

    session = testing_session()
    session.add_all(
        [
            McpListingHistory(
                id=1,
                server_id="server-one",
                listing_sha256="sha-one",
                name="Listing One",
                registry_source="registry",
                url="https://example.test/one",
                description=None,
                changed_fields=None,
                lane="alpha",
                observed_at=day_one,
            ),
            McpListingHistory(
                id=2,
                server_id="server-two",
                listing_sha256="sha-two",
                name="Listing Two",
                registry_source="registry",
                url="https://example.test/two",
                description=None,
                changed_fields=None,
                lane="beta",
                observed_at=day_one,
            ),
            McpListingHistory(
                id=3,
                server_id="server-three",
                listing_sha256="sha-three",
                name="Listing Three",
                registry_source="registry",
                url="https://example.test/three",
                description=None,
                changed_fields=None,
                lane="alpha",
                observed_at=day_two,
            ),
            McpListingHistory(
                id=4,
                server_id="server-four",
                listing_sha256="sha-four",
                name="Listing Four",
                registry_source="registry",
                url="https://example.test/four",
                description=None,
                changed_fields=None,
                lane="beta",
                observed_at=day_two,
            ),
        ]
    )
    session.commit()
    session.close()

    def _override():
        db = testing_session()
        try:
            yield db
        finally:
            db.close()

    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_session] = _override

    client = TestClient(app)
    response = client.get("/api/registry/listing-lane-transitions?days=30")
    assert response.status_code == 200, response.text

    body = response.json()
    assert body["days"] == 30, body
    assert body["lane"] is None, body
    assert body["series"], body
    assert any(item["date"] for item in body["series"]), body
    assert sum(item["count"] for item in body["series"]) == 4, body
    assert body["top_servers"], body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001 -- fail loudly
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)