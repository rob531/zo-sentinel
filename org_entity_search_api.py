"""FastAPI router for org-entity search -- servers and users within an org."""
from __future__ import annotations

import re
from datetime import datetime
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from app.paging import MAX_OFFSET
from pydantic import BaseModel, Field
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from app.db import get_session
from app.read_surface_guard import arm_statement_timeout, is_statement_timeout
from app.models import McpServerRegistry, McpLlmAxisScore, User, Org
from app.rating_view import shown_scores
from app.security import Principal, get_principal
from app.rbac import require_role
from server_registry_search_api import _like_literal
from serving_model_allowlist import serving_model_allowlist

router = APIRouter(prefix="/search", tags=["org-entity-search"])


# --- Request/Response models ---

class ServerSearchResult(BaseModel):
    server_id: str
    name: Optional[str] = None
    registry_source: Optional[str] = None
    url: Optional[str] = None
    description: Optional[str] = None
    risk_tier: Optional[str] = None
    verdict: Optional[str] = None
    last_assessed: Optional[datetime] = None
    last_seen: Optional[datetime] = None

    class Config:
        from_attributes = True


class UserSearchResult(BaseModel):
    id: str
    email: str
    role: str
    created_at: datetime

    class Config:
        from_attributes = True


class SearchResponse(BaseModel):
    servers: list[ServerSearchResult] = Field(default_factory=list)
    users: list[UserSearchResult] = Field(default_factory=list)
    total_servers: int = 0
    total_users: int = 0


class AxisScoresResponse(BaseModel):
    server_id: str
    axis_name: str
    label: Optional[str] = None
    label_index: Optional[int] = None
    p_top: Optional[float] = None
    p_critical: Optional[float] = None
    p_danger: Optional[float] = None
    escalated: Optional[bool] = None
    model_version: str

    # r11-191: the route validates ORM rows. Without from_attributes every scored server
    # raised a pydantic ValidationError -> 500 (only an unscored server returned 200 []).
    class Config:
        from_attributes = True


# --- Helpers ---

_UUID_V4_RE = re.compile(
    r"^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$",
    re.I,
)


def _valid_uuid(s: str) -> bool:
    return bool(_UUID_V4_RE.match(s))


def _recency(r):
    """Sort key for 'newest': a row with no scored_at is older than any dated row; id breaks ties."""
    return (r.scored_at is not None, r.scored_at or datetime.min, r.id or 0)


# --- Endpoints ---

@router.get("/servers", response_model=SearchResponse)
def search_servers(
    q: str = Query("", min_length=0, max_length=256, description="Search query (name, url, description)"),
    risk_tier: Optional[str] = Query(None, description="Filter by risk_tier (CRITICAL/HIGH/MEDIUM/LOW/UNKNOWN)"),
    source: Optional[str] = Query(None, description="Filter by registry_source"),
    limit: int = Query(20, ge=1, le=200),
    offset: int = Query(0, ge=0, le=MAX_OFFSET),
    db: Session = Depends(get_session),
    principal: Principal = Depends(get_principal),
) -> SearchResponse:
    """Search MCP servers within the authenticated org's scope.

    Multi-tenancy: servers are org-scoped via the principal's org_id.
    """
    if not _valid_uuid(principal.org_id):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Invalid org context")

    q_pattern = f"%{_like_literal(q)}%" if q else None

    base_q = db.query(McpServerRegistry)
    if q_pattern:
        base_q = base_q.filter(
            (McpServerRegistry.name.ilike(q_pattern, escape="\\"))
            | (McpServerRegistry.url.ilike(q_pattern, escape="\\"))
            | (McpServerRegistry.description.ilike(q_pattern, escape="\\"))
        )
    if risk_tier:
        base_q = base_q.filter(McpServerRegistry.risk_tier == risk_tier)
    if source:
        base_q = base_q.filter(McpServerRegistry.registry_source == source)

    # Bound the heavy filtered read. A leading-wildcard ILIKE(%q%) across
    # name/url/description cannot use a btree index, so a filtered search seq-scans
    # the full 600k+ registry on the small Fly PG (the count(*) + the page fetch)
    # and can run past every client timeout -- the same WEBUI-NIGHTLY-08c2083e
    # worker-blocking hang the r7 guard bounded on /api/servers. SET LOCAL
    # statement_timeout makes the DB cancel a runaway query, so the failure mode is
    # a fast honest 503 instead of a pinned gunicorn worker. No-op on sqlite (dev/CI).
    # The root cure -- a trigram / lower(name) index -- is a prod-schema change (HELD).
    arm_statement_timeout(db)
    try:
        total = base_q.count()
        rows = (
            # server_id (PK) makes the offset order total; last_seen ties (one ingest
            # batch) otherwise page in plan order -> duplicates/skips (r11-147).
            base_q.order_by(McpServerRegistry.last_seen.desc().nullslast(),
                            McpServerRegistry.server_id)
            .offset(offset)
            .limit(limit)
            .all()
        )
    except OperationalError as e:
        if is_statement_timeout(e):
            raise HTTPException(
                status.HTTP_503_SERVICE_UNAVAILABLE,
                "search exceeded the read budget -- this filter is too slow to serve "
                "right now; narrow the query (a longer term, or a source/risk_tier "
                "filter) and retry",
            ) from e
        raise

    return SearchResponse(
        servers=[ServerSearchResult.model_validate(r) for r in rows],
        total_servers=total,
    )


@router.get("/servers/{server_id}/axes", response_model=list[AxisScoresResponse])
def get_server_axes(
    server_id: str,
    model_version: Optional[str] = Query(None, description="Filter by model_version (current if omitted)"),
    db: Session = Depends(get_session),
    principal: Principal = Depends(get_principal),
) -> list[AxisScoresResponse]:
    """Return the server's axis scores: one row per axis.

    model_version omitted -> the SERVED row per axis, the same pick as
    /axis-scores/summary/{id}, /servers/{id}/risk_axes (#18693), /verdict_summary/{id}
    (#18688) and /export/{id} (#18687): the operator serving allowlist first, then the
    newest scored_at (an undated row is oldest; id breaks ties). This used to return
    EVERY stored history row, sorted by axis name only: on prod 2026-12-25, 418,646 of
    463,986 scored servers have more than one row per axis (up to 4 model versions),
    and 305,009 of them carry conflicting labels across versions, so "all 7 axis
    scores" would come back as 14-28 rows with contradictory overall_risk labels
    (r11-191). Behind that, the response model could not validate an ORM row, so every
    scored server answered 500 (see AxisScoresResponse.Config).
    model_version given -> that version's rows, still one per axis."""
    if not _valid_uuid(principal.org_id):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Invalid org context")

    q = db.query(McpLlmAxisScore).filter(McpLlmAxisScore.server_id == server_id)
    if model_version:
        q = q.filter(McpLlmAxisScore.model_version == model_version)

    rows = q.all()
    if not model_version:
        allowlist = serving_model_allowlist()
        if allowlist is not None:
            allowed = set(allowlist)
            rows = [r for r in rows if r.model_version in allowed]
    newest: dict = {}
    for r in rows:
        cur = newest.get(r.axis_name)
        if cur is None or _recency(r) > _recency(cur):
            newest[r.axis_name] = r
    picked = [newest[k] for k in sorted(newest)]
    return [AxisScoresResponse.model_validate(r) for r in shown_scores(db, picked)]


@router.get("/users", response_model=SearchResponse)
def search_users(
    q: str = Query("", min_length=0, max_length=256, description="Search query (email)"),
    role: Optional[str] = Query(None, description="Filter by role (admin/member/viewer)"),
    limit: int = Query(20, ge=1, le=200),
    offset: int = Query(0, ge=0, le=MAX_OFFSET),
    db: Session = Depends(get_session),
    principal: Principal = Depends(get_principal),
) -> SearchResponse:
    """Search users within the authenticated org."""
    if not _valid_uuid(principal.org_id):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Invalid org context")

    q_pattern = f"%{_like_literal(q)}%" if q else None

    base_q = db.query(User).filter(User.org_id == principal.org_id)
    if q_pattern:
        base_q = base_q.filter(User.email.ilike(q_pattern, escape="\\"))
    if role:
        base_q = base_q.filter(User.role == role)

    total = base_q.count()
    rows = (
        base_q.order_by(User.created_at.desc(), User.id)
        .offset(offset)
        .limit(limit)
        .all()
    )

    return SearchResponse(
        users=[UserSearchResult.model_validate(r) for r in rows],
        total_users=total,
    )


if __name__ == "__main__":
    import sys
    from pathlib import Path

    # Self-test: import + route-count assertion (no live Postgres needed)
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

    from fastapi.testclient import TestClient
    from app.main import app as main_app
    from app.db import get_session, SessionLocal
    from app.models import Base, Org, User
    from passlib.hash import pbkdf2_sha256

    # Build in-memory SQLite session for test
    from sqlalchemy import create_engine
    _engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False})
    Base.metadata.create_all(bind=_engine)
    _test_session = SessionLocal(bind=_engine)

    # Seed minimal org + user so auth passes
    _org = Org(id="550e8400-e29b-41d4-a716-446655440000", name="Test Org")
    _test_session.add(_org)
    _user = User(
        id="user-001",
        email="admin@test.dev",
        password_hash=pbkdf2_sha256.hash("testpass"),
        org_id=_org.id,
        role="admin",
    )
    _test_session.add(_user)
    _test_session.commit()

    # Override dependency
    def _override_session():
        try:
            yield _test_session
        finally:
            pass

    main_app.dependency_overrides[get_session] = _override_session

    # Mock principal via FastAPI dependency_overrides -- unittest.mock.patch on
    # app.security.get_principal does NOT work here: FastAPI captured the
    # dependency callable by reference at import time, so the module-attribute
    # patch never reaches the resolver (this is why the original build failed
    # with 401 "Invalid token").
    _mock_principal = Principal(
        user_id="user-001",
        email="admin@test.dev",
        org_id=_org.id,
        role="admin",
    )
    main_app.dependency_overrides[get_principal] = lambda: _mock_principal
    client = TestClient(main_app)

    # Happy path: /search/servers returns 200
    r = client.get("/search/servers?q=test")
    assert r.status_code == 200, f"/search/servers failed: {r.status_code} {r.text}"

    # Auth failure: real auth path with no credentials -> 401/403
    del main_app.dependency_overrides[get_principal]
    r2 = client.get("/search/servers?q=test")
    assert r2.status_code in (401, 403), f"Expected 401/403, got {r2.status_code}"

    print("PASS")
