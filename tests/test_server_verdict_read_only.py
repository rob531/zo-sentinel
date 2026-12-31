"""The verdict router only reads. Rating changes go through the decided-changes path, not a route.

Also pins app.rbac.require_current_role: it decides on the user's role and organisation as stored
now, not on what an older token says.
"""
import uuid

import pytest
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import get_session
from app.models import Base, McpServerRegistry, Org, User
from app.rbac import require_current_role
from app.security import create_access_token

import server_verdict_router

BODY = {"verdict": "X", "verdict_reasoning": "x", "confidence": 0.5, "risk_tier": "LOW", "trust_score": 1.0}


@pytest.fixture
def env():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine)
    with Session() as db:
        db.add_all([Org(id="org-a", name="org-a"), Org(id="org-b", name="org-b")])
        db.add(McpServerRegistry(server_id="s1", name="s1", description="d", registry_source="x",
                                 url="https://example.com/a", risk_tier="LOW", verdict="TRUSTED_GENERAL"))
        db.commit()

    def _session():
        s = Session()
        try:
            yield s
        finally:
            s.close()

    app = FastAPI()
    app.include_router(server_verdict_router.router)

    @app.post("/admin-thing")
    def admin_thing(principal=Depends(require_current_role("admin"))):
        return {"as": principal.role, "org": principal.org_id}

    app.dependency_overrides[get_session] = _session
    return TestClient(app), Session


def _user(Session, role, org="org-a"):
    uid = str(uuid.uuid4())
    with Session() as db:
        db.add(User(id=uid, email=f"{uid}@x.io", password_hash="x", org_id=org, role=role))
        db.commit()
    return uid


def _h(uid, org="org-a", role="admin"):
    return {"Authorization": f"Bearer {create_access_token(uid, org, role)}"}


def test_router_has_no_write_route():
    methods = set()
    for r in server_verdict_router.router.routes:
        methods |= set(r.methods or ())
    assert methods <= {"GET", "HEAD"}, methods
    assert not hasattr(server_verdict_router, "update_server_verdict")


@pytest.mark.parametrize("method", ["put", "post", "patch", "delete"])
def test_writes_are_refused_even_for_a_real_admin(env, method):
    client, Session = env
    r = getattr(client, method)("/servers/s1/verdict", headers=_h(_user(Session, "admin")),
                                **({} if method == "delete" else {"json": BODY}))
    assert r.status_code == 405
    with Session() as db:
        row = db.query(McpServerRegistry).filter_by(server_id="s1").one()
        assert (row.verdict, row.risk_tier) == ("TRUSTED_GENERAL", "LOW")


def test_mounted_app_has_no_verdict_write():
    # The assembled app nests included routers, so read the paths it actually serves.
    from app.main import app
    paths = app.openapi()["paths"]
    hits = {p: sorted(v) for p, v in paths.items() if p.startswith("/servers/") and p.endswith("/verdict")}
    assert hits, "the read route should be mounted"
    for p, methods in hits.items():
        assert set(methods) <= {"get", "head"}, (p, methods)


def test_current_role_admits_a_current_admin(env):
    client, Session = env
    r = client.post("/admin-thing", headers=_h(_user(Session, "admin")))
    assert r.status_code == 200 and r.json() == {"as": "admin", "org": "org-a"}


@pytest.mark.parametrize("now", ["member", "viewer", "", "nonsense"])
def test_current_role_refuses_a_stale_admin_token(env, now):
    client, Session = env
    assert client.post("/admin-thing", headers=_h(_user(Session, now))).status_code == 403


def test_current_role_refuses_unknown_user_other_org_and_anonymous(env):
    client, Session = env
    assert client.post("/admin-thing", headers=_h(str(uuid.uuid4()))).status_code == 403
    assert client.post("/admin-thing", headers=_h(_user(Session, "admin", org="org-b"))).status_code == 403
    assert client.post("/admin-thing").status_code == 401
