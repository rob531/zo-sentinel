"""Two-pole test: offset-paged routes must sort on a TOTAL order (r11-147).

LIMIT/OFFSET pages are only consistent if ORDER BY is unique. Four spine-mounted routes
ordered by non-unique columns only, and two had no ORDER BY at all:

  * public GET /servers/ranked-by-risk   (trust_score IS NULL, trust_score, risk_tier)
  * public GET /servers/{id}/scoring-timeline (scored_at; one batch stamps 7 axes alike)
  * authed GET /search/servers           (last_seen; one ingest batch shares it)
  * authed GET /search/users             (created_at)
  * authed GET /servers/verdicts         (no ORDER BY)
  * public GET /servers/{id}/disputes    (no ORDER BY)

On prod (2026-12-25) the whole top of /servers/ranked-by-risk is (0.0, CRITICAL): a
?limit=10 walk of the top 100 returned 27 duplicates and missed 74 servers, and the same
page fetched twice differed. The fix appends the primary key as the final ORDER BY key.

Pole A (this branch): every route's paged SELECT ends ORDER BY with the PK, and a small
page walk over fully tied rows returns each row exactly once, in (keys..., PK) order.
Pole B (origin/main): the PK is absent from ORDER BY and the walk comes back in plan
(insertion) order, not the PK order -> FAIL.
"""
import re
from datetime import datetime, timezone

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import get_session
from app.models import Base, McpLlmAxisScore, McpScoreDispute, McpServerRegistry, Org, User
from app.security import Principal, get_principal

import org_entity_search_api
import score_dispute_router
import scoring_timeline_api
import server_composite_risk_ranking_api
import server_verdict_router

_ORG = "3f2504e0-4f89-41d3-9a0c-0305e82c3301"  # a valid v4 UUID
_N = 9
# Inserted in DESCENDING PK order so plan/rowid order != PK order.
_SIDS = [f"srv-{i:02d}" for i in range(_N)][::-1]
_TS = datetime(2026, 12, 24, 22, 5, 37, tzinfo=timezone.utc)


def _mk():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False},
                           poolclass=StaticPool)
    Base.metadata.create_all(engine)
    statements = []

    @event.listens_for(engine, "before_cursor_execute")
    def _capture(conn, cursor, stmt, params, context, executemany):
        statements.append(stmt)

    db = sessionmaker(bind=engine)()
    db.add(Org(id=_ORG, name="o"))
    for k, sid in enumerate(_SIDS):
        # Every row ties on every non-PK sort key.
        db.add(McpServerRegistry(server_id=sid, name=f"n{sid}", url=f"https://{sid}",
                                 trust_score=0.0, risk_tier="CRITICAL", last_seen=_TS))
        db.add(User(id=f"u-{sid}", email=f"{sid}@x.test", password_hash="x",
                    org_id=_ORG, role="member", created_at=_TS.replace(tzinfo=None)))
    for i, axis in enumerate(["overall_risk", "auth_strength", "exploit_surface"]):
        db.add(McpLlmAxisScore(id=100 - i, server_id="srv-00", axis_name=axis,
                               model_version="v3", label="X", label_index=1, p_top=0.5,
                               scored_at=_TS.replace(tzinfo=None)))
    for i in range(1, 4):  # ascending ids, tied created_at
        db.add(McpScoreDispute(id=i, server_id="srv-00", submitted_by="u", proposed_overall_risk="LOW",
                               reason_category="other", explanation="e", status="pending",
                               created_at=_TS.replace(tzinfo=None)))
    db.commit()

    app = FastAPI()
    app.include_router(server_composite_risk_ranking_api.router)
    app.include_router(scoring_timeline_api.router)
    app.include_router(org_entity_search_api.router)
    app.include_router(server_verdict_router.router)
    app.include_router(score_dispute_router.router)
    app.dependency_overrides[get_session] = lambda: db
    app.dependency_overrides[get_principal] = lambda: Principal(
        user_id="u-admin", org_id=_ORG, role="admin")
    return TestClient(app), statements


@pytest.fixture
def env():
    return _mk()


def _order_by_tail(statements, table):
    """The last ORDER BY term of the most recent paged (LIMIT) SELECT on `table`."""
    for stmt in reversed(statements):
        s = " ".join(stmt.split())
        if s.upper().startswith("SELECT") and f"FROM {table}" in s and "LIMIT" in s.upper():
            m = re.search(r"ORDER BY (.*?) LIMIT", s, re.I)
            if not m:
                return "<no ORDER BY>"
            return m.group(1).split(",")[-1].strip()
    raise AssertionError(f"no paged SELECT on {table}")


@pytest.mark.parametrize("path,table,pk", [
    ("/servers/ranked-by-risk?limit=3", "mcp_server_registry", "mcp_server_registry.server_id"),
    ("/servers/srv-00/scoring-timeline?limit=2", "mcp_llm_axis_scores", "mcp_llm_axis_scores.id"),
    ("/search/servers?limit=3", "mcp_server_registry", "mcp_server_registry.server_id"),
    ("/search/users?limit=3", "users", "users.id"),
    ("/servers/verdicts?limit=3", "mcp_server_registry", "mcp_server_registry.server_id"),
    ("/servers/srv-00/disputes?limit=2", "mcp_score_disputes", "mcp_score_disputes.id"),
])
def test_paged_select_orders_by_primary_key_last(env, path, table, pk):
    client, statements = env
    r = client.get(path)
    assert r.status_code == 200, r.text
    tail = _order_by_tail(statements, table)
    assert tail.split()[0] == pk, f"{path}: ORDER BY ends with {tail!r}, not the PK {pk}"


@pytest.mark.parametrize("path,key,field", [
    ("/servers/ranked-by-risk", "servers", "server_id"),
    ("/search/servers", "servers", "server_id"),
    ("/search/users", "users", "id"),
    ("/servers/verdicts", None, "server_id"),
])
@pytest.mark.parametrize("limit", [1, 2, 4])
def test_offset_walk_visits_each_tied_row_once_in_pk_order(env, path, key, field, limit):
    client, _ = env
    seen = []
    for off in range(0, _N, limit):
        r = client.get(path, params={"limit": limit, "offset": off})
        assert r.status_code == 200, r.text
        body = r.json()
        seen += [row[field] for row in (body[key] if key else body)]
    expected = sorted(seen)
    assert len(seen) == _N and len(set(seen)) == _N
    assert seen == expected, f"{path} limit={limit}: plan order {seen}, not PK order"
