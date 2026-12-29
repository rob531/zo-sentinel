"""Acceptance self-test for the unauth-access URL agreement API."""
from __future__ import annotations

import sys


def run() -> bool:
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.db import get_session
    from app.models import Base, McpUnauthAccess

    from .router import router

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    testing_session = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    verdict_type = McpUnauthAccess.__table__.c.unauth_access.type
    try:
        boolean_verdict = verdict_type.python_type is bool
    except (AttributeError, NotImplementedError):
        boolean_verdict = False

    def verdict(value: bool) -> bool | str:
        if boolean_verdict:
            return value
        return "true" if value else "false"

    session = testing_session()
    session.add(
        McpUnauthAccess(
            server_id="srv-agree",
            url="https://agree-one.example,https://agree-two.example",
            unauth_access=verdict(True),
            source="contract",
        )
    )
    session.add(
        McpUnauthAccess(
            server_id="srv-disagree",
            url="https://disagree-one.example,https://disagree-two.example",
            unauth_access=verdict(False),
            source="contract",
        )
    )
    session.add(
        McpUnauthAccess(
            server_id="srv-mixed",
            url="https://mixed-one.example,https://mixed-two.example",
            unauth_access=(
                verdict(True)
                if boolean_verdict
                else f"{verdict(True)},{verdict(False)}"
            ),
            source="contract",
        )
    )
    session.add(
        McpUnauthAccess(
            server_id="srv-single",
            url="https://single.example",
            unauth_access=verdict(True),
            source="contract",
        )
    )
    session.commit()
    session.close()

    def override_get_session():
        db = testing_session()
        try:
            yield db
        finally:
            db.close()

    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_session] = override_get_session

    response = TestClient(app).get("/api/unauth-access/url-agreement")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["servers"] == 4, body
    assert body["agree"] + body["disagree"] + body["mixed"] == 4, body
    assert len(body["examples"]) == 4, body
    return True


if __name__ == "__main__":
    try:
        run()
    except Exception as exc:  # noqa: BLE001
        print("FAIL: %r" % (exc,))
        sys.exit(1)
    print("PASS")
    sys.exit(0)