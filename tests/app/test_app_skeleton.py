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

        # Users are seeded on the server side and tokens minted directly: the app has
        # no password sign-in route (sign-in is Clerk). Unique names: the engine (and
        # so the database) is shared with other test modules.
        tag = uuid.uuid4().hex[:8]
        org = f"org-{tag}"
        from app.db import SessionLocal
        from app.models import Org, User
        from app.security import create_access_token, create_refresh_token
        ids = {"admin": str(uuid.uuid4()), "member": str(uuid.uuid4())}
        with SessionLocal() as s:
            s.add(Org(id=org, name=org))
            for role, uid in ids.items():
                s.add(User(id=uid, email=f"{role}-{tag}@x.io", org_id=org, role=role, password_hash="!none"))
            s.commit()

        mh = {"Authorization": f"Bearer {create_access_token(ids['member'], org, 'member')}"}
        me = c.get("/auth/me", headers=mh)
        assert me.status_code == 200 and me.json()["role"] == "member" and me.json()["org_id"] == org

        assert c.get("/auth/me").status_code == 401                 # no token
        refresh = create_refresh_token(ids["member"], org, "member")
        assert c.get("/auth/me", headers={"Authorization": f"Bearer {refresh}"}).status_code == 401
        assert c.get("/rbac/admin/ping", headers=mh).status_code == 403   # member -> admin route

        ah = {"Authorization": f"Bearer {create_access_token(ids['admin'], org, 'admin')}"}
        assert c.get("/rbac/admin/ping", headers=ah).status_code == 200   # admin ok
