"""Sign-up rules: who may join an organisation and with which role.

Self-service sign-up makes a member of a new organisation. Joining an existing
organisation, or any role above member, needs an admin of that organisation.
"""
import os
import tempfile
import uuid

_TMP = os.path.join(tempfile.gettempdir(), f"zo_signup_test_{uuid.uuid4().hex}.db")
os.environ.setdefault("DATABASE_URL", f"sqlite:///{_TMP}")
os.environ.setdefault("APP_ENV", "dev")
os.environ.setdefault("APP_JWT_SECRET", "test-secret-at-least-32-bytes-long-xx")

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from app.main import app  # noqa: E402
from app import auth as auth_mod  # noqa: E402
from app.db import SessionLocal  # noqa: E402
from app.models import Org, User  # noqa: E402
from app.security import create_access_token, create_refresh_token, hash_password  # noqa: E402


@pytest.fixture(scope="module")
def client():
    with TestClient(app) as c:
        yield c


def _org() -> str:
    return f"org-{uuid.uuid4().hex[:10]}"


def _mail() -> str:
    return f"u{uuid.uuid4().hex[:10]}@x.io"


def _register(c, org, role=None, token=None, email=None):
    body = {"email": email or _mail(), "password": "pw", "org_id": org}
    if role is not None:
        body["role"] = role
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    return c.post("/auth/register", json=body, headers=headers), body["email"]


def _role_of(c, email):
    tok = c.post("/auth/login", json={"email": email, "password": "pw"}).json()["access_token"]
    return c.get("/auth/me", headers={"Authorization": f"Bearer {tok}"}).json()["role"], tok


def _seed_admin(org):
    uid = str(uuid.uuid4())
    with SessionLocal() as s:
        if s.get(Org, org) is None:
            s.add(Org(id=org, name=org))
        s.add(User(id=uid, email=_mail(), org_id=org, role="admin", password_hash=hash_password("pw")))
        s.commit()
    return uid


@pytest.mark.parametrize("asked", ["admin", "ADMIN", "owner", "", None])
def test_new_org_signup_is_member_whatever_is_asked(client, asked):
    r, email = _register(client, _org(), role=asked)
    assert r.status_code == 201
    role, tok = _role_of(client, email)
    assert role == "member"
    assert client.get("/rbac/admin/ping", headers={"Authorization": f"Bearer {tok}"}).status_code == 403


def test_viewer_may_be_asked_for(client):
    r, email = _register(client, _org(), role="viewer")
    assert r.status_code == 201 and _role_of(client, email)[0] == "viewer"


def test_existing_org_refuses_uninvited_signup(client):
    org = _org()
    assert _register(client, org)[0].status_code == 201
    r, email = _register(client, org)
    assert r.status_code == 403
    with SessionLocal() as s:
        assert s.query(User).filter(User.email == email).count() == 0
        assert s.query(User).filter(User.org_id == org).count() == 1


def test_member_token_cannot_add_people(client):
    org = _org()
    _, email = _register(client, org)
    _, mtok = _role_of(client, email)
    assert _register(client, org, token=mtok)[0].status_code == 403
    assert _register(client, org, role="admin", token=mtok)[0].status_code == 403


def test_admin_adds_to_own_org_with_any_role(client):
    org = _org()
    atok = create_access_token(_seed_admin(org), org, "admin")
    for want in ("viewer", "member", "admin"):
        r, email = _register(client, org, role=want, token=atok)
        assert r.status_code == 201 and _role_of(client, email)[0] == want


def test_admin_of_one_org_has_no_say_in_another(client):
    mine, theirs = _org(), _org()
    atok = create_access_token(_seed_admin(mine), mine, "admin")
    assert _register(client, theirs)[0].status_code == 201
    assert _register(client, theirs, token=atok)[0].status_code == 403
    # a new org made while holding another org's admin token still yields a member
    r, email = _register(client, _org(), role="admin", token=atok)
    assert r.status_code == 201 and _role_of(client, email)[0] == "member"


def test_refresh_token_or_bad_token_is_not_an_invite(client):
    org = _org()
    uid = _seed_admin(org)
    assert _register(client, org, role="admin", token=create_refresh_token(uid, org, "admin"))[0].status_code == 403
    assert _register(client, org, role="admin", token="not-a-token")[0].status_code == 403
    # a bad token does not block ordinary sign-up to a new org
    r, email = _register(client, _org(), role="admin", token="not-a-token")
    assert r.status_code == 201 and _role_of(client, email)[0] == "member"


def test_oauth_stub_never_joins_existing_org(client):
    org = _org()
    assert _register(client, org)[0].status_code == 201
    r = client.post("/auth/oauth/github/callback", json={"code": uuid.uuid4().hex, "org_id": org})
    assert r.status_code == 403
    with SessionLocal() as s:
        assert s.query(User).filter(User.org_id == org).count() == 1
    # dev: a new org still works, and a returning code logs the same user in
    code, fresh = uuid.uuid4().hex, _org()
    a = client.post("/auth/oauth/github/callback", json={"code": code, "org_id": fresh})
    b = client.post("/auth/oauth/github/callback", json={"code": code, "org_id": fresh})
    assert a.status_code == 200 and b.status_code == 200


def test_oauth_stub_is_off_in_production(client, monkeypatch):
    monkeypatch.setattr(auth_mod.settings, "ENV", "prod")
    r = client.post("/auth/oauth/github/callback", json={"code": uuid.uuid4().hex, "org_id": _org()})
    assert r.status_code == 404
