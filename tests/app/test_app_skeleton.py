"""App-skeleton functional test: auth + RBAC end-to-end over a hermetic sqlite DB.
Sets DATABASE_URL to a temp sqlite file BEFORE importing the app (engine binds at
import). Proves the assembled app boots and enforces auth/roles -- the deploy gate.
"""
import os
import tempfile
import uuid

_TMP = os.path.join(tempfile.gettempdir(), f"zo_app_test_{uuid.uuid4().hex}.db")
os.environ["DATABASE_URL"] = f"sqlite:///{_TMP}"
os.environ["APP_ENV"] = "dev"
os.environ["APP_JWT_SECRET"] = "test-secret-at-least-32-bytes-long-xx"

from fastapi.testclient import TestClient  # noqa: E402
from app.main import app  # noqa: E402


def test_auth_and_rbac_end_to_end():
    with TestClient(app) as c:  # context manager fires lifespan -> init_db()
        assert c.get("/health").json()["status"] == "ok"

        # The first admin of an organisation is seeded on the server side; sign-up
        # never hands that role out by request.
        # Unique names: the engine (and so the database) is shared with other test modules.
        tag = uuid.uuid4().hex[:8]
        org, admin, member = f"org-{tag}", f"admin-{tag}@x.io", f"member-{tag}@x.io"
        from app.db import SessionLocal
        from app.models import Org, User
        from app.security import hash_password
        with SessionLocal() as s:
            s.add(Org(id=org, name=org))
            s.add(User(id=str(uuid.uuid4()), email=admin, org_id=org, role="admin",
                       password_hash=hash_password("pw")))
            s.commit()
        seeded = c.post("/auth/login", json={"email": admin, "password": "pw"}).json()["access_token"]
        assert c.post("/auth/register", json={"email": member, "password": "pw",
                      "org_id": org, "role": "member"},
                      headers={"Authorization": f"Bearer {seeded}"}).status_code == 201
        # duplicate email -> 409
        assert c.post("/auth/register", json={"email": member, "password": "pw",
                      "org_id": org}).status_code == 409

        mtok = c.post("/auth/login", json={"email": member, "password": "pw"}).json()["access_token"]
        mh = {"Authorization": f"Bearer {mtok}"}
        me = c.get("/auth/me", headers=mh)
        assert me.status_code == 200 and me.json()["role"] == "member" and me.json()["org_id"] == org

        assert c.get("/auth/me").status_code == 401                 # no token
        assert c.get("/rbac/admin/ping", headers=mh).status_code == 403   # member -> admin route

        atok = c.post("/auth/login", json={"email": admin, "password": "pw"}).json()["access_token"]
        ah = {"Authorization": f"Bearer {atok}"}
        assert c.get("/rbac/admin/ping", headers=ah).status_code == 200   # admin ok

        assert c.post("/auth/login", json={"email": member, "password": "wrong"}).status_code == 401

