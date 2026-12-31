"""The password register / login / refresh routes and the OAuth callback stub are retired.

Sign-in is Clerk. These pin that the retired routes stay unmounted on the assembled app, that
posting to them creates nothing, and that what should remain (the Clerk webhook, /auth/me,
token checks) is still there.
"""
import os
import tempfile
import uuid

_TMP = os.path.join(tempfile.gettempdir(), f"zo_legacy_auth_test_{uuid.uuid4().hex}.db")
os.environ.setdefault("DATABASE_URL", f"sqlite:///{_TMP}")
os.environ.setdefault("APP_ENV", "dev")
os.environ.setdefault("APP_JWT_SECRET", "test-secret-at-least-32-bytes-long-xx")

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from app.main import app  # noqa: E402
from app import auth as auth_mod  # noqa: E402
from app.db import SessionLocal  # noqa: E402
from app.models import Org, User  # noqa: E402

RETIRED = ("/auth/register", "/auth/login", "/auth/refresh", "/auth/oauth/github/callback")


@pytest.fixture(scope="module")
def client():
    with TestClient(app) as c:
        yield c


def _auth_routes(routes):
    return sorted((r.path, tuple(sorted(r.methods or ()))) for r in routes
                  if getattr(r, "path", "").startswith("/auth"))


def test_auth_router_holds_only_me():
    assert _auth_routes(auth_mod.router.routes) == [("/auth/me", ("GET",))]


def test_assembled_app_mounts_no_other_auth_route():
    # The assembled app nests included routers, so read the paths it actually serves.
    paths = app.openapi()["paths"]
    auth = {p: sorted(v) for p, v in paths.items() if p.startswith("/auth")}
    assert auth == {"/auth/me": ["get"]}
    assert not any("/oauth/" in p for p in paths if not p.startswith("/docs"))


@pytest.mark.parametrize("path", RETIRED)
@pytest.mark.parametrize("env", ["dev", "prod"])
def test_retired_routes_answer_not_found_and_create_nothing(client, monkeypatch, path, env):
    from app.settings import settings
    monkeypatch.setattr(settings, "ENV", env)
    email, org = f"u{uuid.uuid4().hex[:10]}@x.io", f"org-{uuid.uuid4().hex[:10]}"
    body = {"email": email, "password": "pw", "org_id": org, "role": "admin",
            "refresh_token": "x", "code": email.split("@")[0]}
    r = client.post(path, json=body)
    assert r.status_code in (404, 405), (path, r.status_code)
    with SessionLocal() as s:
        assert s.get(Org, org) is None
        assert s.query(User).filter(User.org_id == org).count() == 0
        assert s.query(User).filter(User.email.like(f"{body['code']}%")).count() == 0


@pytest.mark.parametrize("method", ["get", "put", "patch", "delete"])
@pytest.mark.parametrize("path", RETIRED)
def test_retired_routes_have_no_other_method(client, method, path):
    assert getattr(client, method)(path).status_code in (404, 405)


def test_module_no_longer_offers_the_handlers():
    for name in ("register", "login", "refresh", "oauth_callback"):
        assert not hasattr(auth_mod, name), name


def test_what_stays_is_still_there(client):
    assert client.get("/auth/me").status_code == 401
    # The Clerk webhook is mounted: unsigned it answers 4xx/503, never 404.
    assert client.post("/webhooks/clerk", content=b"{}").status_code not in (404, 405)
    assert client.get("/health").status_code == 200
