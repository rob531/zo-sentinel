"""Two-pole guard test for the WEBUI-NIGHTLY-08c2083e 15s-timeout fix.

The nightly web-login check found two prod read surfaces hanging for 15s (the
client abort) on heavy filtered queries, while the gunicorn worker stayed pinned
up to the 120s worker timeout -- a 2-worker-pool availability hole:

  * GET /api/servers?q=stripe&risk=CRITICAL   (verdict_breakdown_api.search_servers)
  * GET /api/perspectives/{id}/servers        (perspective_query_api.query_perspective_servers)

The root cure (a trigram / lower(name) index for the leading-wildcard ILIKE) is a
prod-schema change (HELD). This test covers the lane-ownable availability floor:
both handlers arm the existing Postgres SET LOCAL statement_timeout guard
(app/read_surface_guard.arm_statement_timeout) and map a statement-timeout
cancellation to a fast honest 503 instead of an unbounded worker-blocking hang.

Two-pole + anti-vanity:
  Pole A (guarded)   : a statement_timeout cancellation (SQLSTATE 57014) -> HTTP 503.
  Pole B (baseline)  : NON-vacuity -- against origin/main (no guard) the same injected
                       OperationalError propagates as a 500, not a 503. Proven out of
                       band by running this file against the pre-patch handlers.
  Control-(a) degen. : a NON-timeout OperationalError is re-raised (stays a 500), never
                       masked as a 503 -- a real DB fault must not look like "too slow".
  Control-(b) anchor : the 503 decision keys on the DB's own cancellation signal
                       (is_statement_timeout), never on untrusted request content; and
                       the guard is a no-op on sqlite so the happy path is unchanged.

No Postgres required: a fake session reports a postgresql dialect (so arm() issues the
SET and we can assert it fired) and raises the chosen OperationalError on the read.
"""
import os

os.environ.setdefault("APP_JWT_SECRET", "test-secret-at-least-32-bytes-long-xx")
os.environ.setdefault("APP_ENV", "dev")
os.environ.setdefault("DATABASE_URL", "sqlite://")

from fastapi import HTTPException
from sqlalchemy.exc import OperationalError

import verdict_breakdown_api as vapi
import perspective_query_api as papi


def _op_timeout() -> OperationalError:
    class _Orig(Exception):
        sqlstate = "57014"
    return OperationalError("stmt", {}, _Orig("canceling statement due to statement timeout"))


def _op_other() -> OperationalError:
    return OperationalError("stmt", {}, Exception("connection reset by peer"))


class _FakeSession:
    """Postgres-dialect session that swallows the SET LOCAL arm and then raises
    `raise_exc` on the first real statement -- i.e. the heavy read is cancelled."""

    def __init__(self, raise_exc):
        self._raise = raise_exc
        self.armed = False

    def get_bind(self):
        class _Dialect:
            name = "postgresql"

        class _Bind:
            dialect = _Dialect()

        return _Bind()

    def execute(self, clause, *a, **k):
        sql = str(clause).strip().upper()
        if sql.startswith("SET LOCAL STATEMENT_TIMEOUT"):
            self.armed = True
            return None
        raise self._raise


_INSIDER = vapi.Principal(user_id="tester", role="insider")  # charge_lookup no-op, reveal=True


# ----------------------------- search_servers (/api/servers) -----------------------------

def test_search_servers_timeout_becomes_503():
    sess = _FakeSession(_op_timeout())
    try:
        vapi.search_servers(q="stripe", risk="CRITICAL", source="",
                            limit=30, offset=0, db=sess, principal=_INSIDER)
        assert False, "expected HTTPException, got a normal return"
    except HTTPException as he:
        assert he.status_code == 503, he.status_code
    assert sess.armed, "search_servers must arm the statement_timeout before the read"


def test_search_servers_non_timeout_is_reraised():
    sess = _FakeSession(_op_other())
    try:
        vapi.search_servers(q="stripe", risk="CRITICAL", source="",
                            limit=30, offset=0, db=sess, principal=_INSIDER)
        assert False, "expected the OperationalError to propagate"
    except HTTPException as he:  # pragma: no cover - would be the bug
        assert False, f"a non-timeout DB fault must not become {he.status_code}, must stay a 500"
    except OperationalError:
        pass  # correct: a real DB fault propagates as a 500


# ------------------- query_perspective_servers (/api/perspectives/*/servers) -------------------

def test_perspective_servers_timeout_becomes_503():
    sess = _FakeSession(_op_timeout())
    try:
        papi.query_perspective_servers(sess, {}, page=1, page_size=25)
        assert False, "expected HTTPException, got a normal return"
    except HTTPException as he:
        assert he.status_code == 503, he.status_code
    assert sess.armed, "query_perspective_servers must arm the statement_timeout before the read"


def test_perspective_servers_non_timeout_is_reraised():
    sess = _FakeSession(_op_other())
    try:
        papi.query_perspective_servers(sess, {}, page=1, page_size=25)
        assert False, "expected the OperationalError to propagate"
    except HTTPException as he:  # pragma: no cover - would be the bug
        assert False, f"a non-timeout DB fault must not become {he.status_code}, must stay a 500"
    except OperationalError:
        pass


# ---- Control-(b): happy path over sqlite is unchanged (guard is a no-op there) ----

def test_happy_path_sqlite_unchanged():
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool
    from app.db import get_session
    from app.models import Base, McpServerRegistry

    eng = create_engine("sqlite://", connect_args={"check_same_thread": False},
                        poolclass=StaticPool)
    Base.metadata.create_all(eng)
    TS = sessionmaker(bind=eng, autoflush=False, autocommit=False)
    s = TS()
    s.add(McpServerRegistry(server_id="srv1", name="rando one", url="https://example.com/a"))
    s.add(McpServerRegistry(server_id="srv2", name="rando two", url="https://example.com/b"))
    s.commit(); s.close()

    # Call the plain function directly with an insider principal (arm is a no-op on sqlite).
    sess = TS()
    try:
        out = vapi.search_servers(q="rando", risk="", source="",
                                  limit=30, offset=0, db=sess, principal=_INSIDER)
    finally:
        sess.close()
    assert out["reveal"] is True
    assert len(out["servers"]) == 2, out

    sess2 = TS()
    try:
        servers, total, facets = papi.query_perspective_servers(sess2, {}, page=1, page_size=25)
    finally:
        sess2.close()
    assert total == 2, total
    assert len(servers) == 2, servers


if __name__ == "__main__":
    test_search_servers_timeout_becomes_503()
    test_search_servers_non_timeout_is_reraised()
    test_perspective_servers_timeout_becomes_503()
    test_perspective_servers_non_timeout_is_reraised()
    test_happy_path_sqlite_unchanged()
    print("PASS")
