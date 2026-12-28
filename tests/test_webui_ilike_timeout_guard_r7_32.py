"""Two-pole guard test for the r7-32 follow-up to WEBUI-NIGHTLY-08c2083e.

r7-31 bounded the two read surfaces the nightly web-login probe hit directly
(verdict_breakdown_api.search_servers, perspective_query_api.query_perspective_servers).
This file closes the SAME availability class on the remaining LIVE (SPINE-mounted,
Docker-COPYd) read surfaces that run an unindexable leading-wildcard ILIKE over the
600k+ McpServerRegistry and were still UNGUARDED after that fix:

  * GET /search/servers   (org_entity_search_api.search_servers):
      leading-wildcard ILIKE(%q%) across name/url/description + count(*) over the full
      registry -- a structural twin of the r7-31 /api/servers hole.
  * GET /servers/search   (server_registry_search_api.search_servers, async):
      leading-wildcard ILIKE(%name%) + LIMIT; a rare/no-match term still seq-scans the
      whole registry before the LIMIT can short-circuit.
  * POST /api/scan        (config_scan_api.post_scan -> _resolve_registry_server):
      a candidate ILIKE prefilter AND an exact-name ILIKE(.first()) fallback PER config
      entry; an unidentifiable entry seq-scans the whole registry, looped per entry.

The root cure (a trigram / lower(name) index) is a prod-schema change (HELD). This test
covers the lane-ownable availability floor: each handler arms the existing Postgres
SET LOCAL statement_timeout guard (app/read_surface_guard.arm_statement_timeout) and
maps a statement-timeout cancellation to a fast honest 503 instead of a worker-blocking
hang.

Two-pole + anti-vanity (same discipline as test_webui_read_timeout_guard.py):
  Pole A (guarded)  : a statement_timeout cancellation (SQLSTATE 57014) -> HTTP 503,
                      and the guard is proven to have ARMED before the read.
  Pole B (baseline) : NON-vacuity -- against origin/main (no guard) the same injected
                      OperationalError propagates as a 500. Proven by running this file
                      against the pre-patch handlers (each assertion flips).
  Control-(a) degen.: a NON-timeout OperationalError is re-raised (stays a 500), never
                      masked as a 503 -- a real DB fault must not look like "too slow".
  Control-(b) anchor: the 503 keys on the DB's own cancellation signal
                      (is_statement_timeout), never on untrusted request content; and the
                      guard is a no-op on sqlite, so the happy path is unchanged.

No Postgres required: a fake session reports a postgresql dialect (so arm() issues the
SET and we can assert it fired) and raises the chosen OperationalError on the read,
whether the handler reads via the ORM Query API (.count()/.all()/.first()) or Core
db.execute().
"""
import json
import os

os.environ.setdefault("APP_JWT_SECRET", "test-secret-at-least-32-bytes-long-xx")
os.environ.setdefault("APP_ENV", "dev")
os.environ.setdefault("DATABASE_URL", "sqlite://")

from fastapi import HTTPException
from sqlalchemy.exc import OperationalError

import org_entity_search_api as oapi
import server_registry_search_api as sapi
import config_scan_api as capi
import verdict_breakdown_api as vapi  # its Principal drives charge_lookup to a no-op


# A valid UUID-v4 org id so org_entity_search_api._valid_uuid passes (the 403 guard
# runs BEFORE the read -- an invalid org would short-circuit and never reach the floor).
_VALID_ORG = "550e8400-e29b-41d4-a716-446655440000"


def _op_timeout() -> OperationalError:
    class _Orig(Exception):
        sqlstate = "57014"
    return OperationalError("stmt", {}, _Orig("canceling statement due to statement timeout"))


def _op_other() -> OperationalError:
    return OperationalError("stmt", {}, Exception("connection reset by peer"))


class _FakeQuery:
    """A query that records chained builders as no-ops and raises the session's
    chosen exception on any terminal read (count/all/first)."""

    def __init__(self, session):
        self._s = session

    def filter(self, *a, **k):
        return self

    def order_by(self, *a, **k):
        return self

    def add_columns(self, *a, **k):  # search reads extra SQL flags with each row (r11-63)
        return self

    def offset(self, *a, **k):
        return self

    def limit(self, *a, **k):
        return self

    def count(self):
        raise self._s._raise

    def all(self):
        raise self._s._raise

    def first(self):
        raise self._s._raise


class _FakeSession:
    """Postgres-dialect session that swallows the SET LOCAL arm and then raises
    `raise_exc` on the first real read -- via Core execute() OR the ORM Query API."""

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

    def query(self, *a, **k):
        return _FakeQuery(self)


_INSIDER = vapi.Principal(user_id="tester", role="insider")  # charge_lookup no-op


def _org_principal():
    from app.security import Principal
    return Principal(user_id="tester", email="t@t.dev", org_id=_VALID_ORG, role="admin")


# --------------------------- /search/servers (org_entity_search_api) ---------------------------

def test_org_entity_search_timeout_becomes_503():
    sess = _FakeSession(_op_timeout())
    try:
        oapi.search_servers(q="stripe", risk_tier="CRITICAL", source=None,
                            limit=20, offset=0, db=sess, principal=_org_principal())
        assert False, "expected HTTPException, got a normal return"
    except HTTPException as he:
        assert he.status_code == 503, he.status_code
    assert sess.armed, "org_entity search must arm the statement_timeout before the read"


def test_org_entity_search_non_timeout_is_reraised():
    sess = _FakeSession(_op_other())
    try:
        oapi.search_servers(q="stripe", risk_tier="CRITICAL", source=None,
                            limit=20, offset=0, db=sess, principal=_org_principal())
        assert False, "expected the OperationalError to propagate"
    except HTTPException as he:  # pragma: no cover - would be the bug
        assert False, f"a non-timeout DB fault must not become {he.status_code}, must stay a 500"
    except OperationalError:
        pass


# --------------------------- /servers/search (server_registry_search_api, sync) ----------------

def test_server_registry_search_timeout_becomes_503():
    sess = _FakeSession(_op_timeout())
    try:
        sapi.search_servers(name="stripe", registry_source=None,
                            risk_tier=None, limit=10, db_session=sess)
        assert False, "expected HTTPException, got a normal return"
    except HTTPException as he:
        assert he.status_code == 503, he.status_code
    assert sess.armed, "server_registry search must arm the statement_timeout before the read"


def test_server_registry_search_non_timeout_is_reraised():
    sess = _FakeSession(_op_other())
    try:
        sapi.search_servers(name="stripe", registry_source=None,
                            risk_tier=None, limit=10, db_session=sess)
        assert False, "expected the OperationalError to propagate"
    except HTTPException as he:  # pragma: no cover - would be the bug
        assert False, f"a non-timeout DB fault must not become {he.status_code}, must stay a 500"
    except OperationalError:
        pass


# --------------------------- /api/scan (config_scan_api.post_scan) -----------------------------

_SCAN_CFG = capi.ScanRequest(config=json.dumps({"mcpServers": {
    "mystery": {"command": "npx", "args": ["-y", "github.com/unknown/unresolvable-xyz"]},
}}))


def test_config_scan_timeout_becomes_503():
    sess = _FakeSession(_op_timeout())
    try:
        capi.post_scan(body=_SCAN_CFG, db=sess, principal=_INSIDER)
        assert False, "expected HTTPException, got a normal return"
    except HTTPException as he:
        assert he.status_code == 503, he.status_code
    assert sess.armed, "config scan must arm the statement_timeout before the registry resolve"


def test_config_scan_non_timeout_is_reraised():
    sess = _FakeSession(_op_other())
    try:
        capi.post_scan(body=_SCAN_CFG, db=sess, principal=_INSIDER)
        assert False, "expected the OperationalError to propagate"
    except HTTPException as he:  # pragma: no cover - would be the bug
        assert False, f"a non-timeout DB fault must not become {he.status_code}, must stay a 500"
    except OperationalError:
        pass


# ---- Control-(b): happy path over sqlite is unchanged (arm is a no-op there) ----

def test_happy_path_sqlite_unchanged():
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool
    from app.models import Base, McpServerRegistry

    eng = create_engine("sqlite://", connect_args={"check_same_thread": False},
                        poolclass=StaticPool)
    Base.metadata.create_all(eng)
    TS = sessionmaker(bind=eng, autoflush=False, autocommit=False)
    s = TS()
    s.add(McpServerRegistry(server_id="srv1", name="rando one", url="https://example.com/a",
                            registry_source="github", risk_tier="LOW"))
    s.add(McpServerRegistry(server_id="srv2", name="rando two", url="https://example.com/b",
                            registry_source="github", risk_tier="LOW"))
    s.commit(); s.close()

    # /search/servers: arm is a no-op on sqlite, the ILIKE still filters, count holds.
    sess = TS()
    try:
        out = oapi.search_servers(q="rando", risk_tier=None, source=None,
                                  limit=20, offset=0, db=sess, principal=_org_principal())
    finally:
        sess.close()
    assert out.total_servers == 2, out.total_servers
    assert len(out.servers) == 2, out.servers

    # /servers/search (sync): same no-op arm, LIMIT path returns rows.
    sess2 = TS()
    try:
        res = sapi.search_servers(name="rando", registry_source=None,
                                  risk_tier=None, limit=10, db_session=sess2)
    finally:
        sess2.close()
    assert res["count"] == 2, res
    # (config_scan_api's full sqlite happy path is covered by `python config_scan_api.py`.)


if __name__ == "__main__":
    test_org_entity_search_timeout_becomes_503()
    test_org_entity_search_non_timeout_is_reraised()
    test_server_registry_search_timeout_becomes_503()
    test_server_registry_search_non_timeout_is_reraised()
    test_config_scan_timeout_becomes_503()
    test_config_scan_non_timeout_is_reraised()
    test_happy_path_sqlite_unchanged()
    print("PASS")
