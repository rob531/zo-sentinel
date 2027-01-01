from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from typing import List, Optional
from datetime import datetime
import base64
import json
from app.bg_value import BackgroundValue
from app.db import get_session
from app.rating_view import pool_safe_canonical
from app.models import McpLlmAxisScore, McpServerRegistry
from app.rating_view import published_scores, shown_scores
from sqlalchemy import func, and_, or_, desc, select
from sqlalchemy.orm import Session
from serving_model_allowlist import serving_model_allowlist
import requests

router = APIRouter()

class AxisScoreRow(BaseModel):
    server_id: str
    axis_name: str
    # nullable columns in mcp_llm_axis_scores (p_critical/p_danger etc. are routinely NULL)
    label: Optional[str] = None
    label_index: Optional[int] = None
    p_top: Optional[float] = None
    p_critical: Optional[float] = None
    p_danger: Optional[float] = None
    escalated: Optional[bool] = None
    scored_at: Optional[str] = None

class AxisScoresResponse(BaseModel):
    rows: List[AxisScoreRow]
    next_cursor: Optional[str]
    total: int

class SummaryRow(BaseModel):
    axis_name: str
    label: Optional[str] = None
    label_index: Optional[int] = None
    p_top: Optional[float] = None
    p_critical: Optional[float] = None
    p_danger: Optional[float] = None
    escalated: Optional[bool] = None
    scored_at: Optional[str] = None

class SummaryResponse(BaseModel):
    rows: List[SummaryRow]
    total: int
    # The model's own overall label. axes/rows carry the published tier (rating_view.published_scores).
    model_overall_risk: Optional[str] = None
    server_id: Optional[str] = None             # the listing that answers
    requested_server_id: Optional[str] = None   # set when the requested id is an alias listing

_MAX_CURSOR_LEN = 2048


def _decode_cursor(cursor: str) -> dict:
    """Decode a ?cursor= value minted by get_axis_scores, or raise 400.

    The cursor is client-supplied. It used to be decoded inline with no guard, so any
    value that was not base64 of a JSON object with an ISO `scored_at` and a string
    `server_id` raised inside the handler: an unauthenticated `?cursor=garbage` was a
    500 on prod. A malformed cursor is a client error. Return the decoded keys with
    `scored_at` already parsed to a datetime (or None, as next_cursor mints for a
    NULL-scored_at row); anything else is a 400, matching /servers/search ?after=.
    """
    try:
        # A minted cursor is <= 252 chars for an ASCII String(128) server_id and <= 1104
        # for a worst-case non-ASCII one (json.dumps escapes to \\uXXXX). The cap stops
        # deep-nesting JSON (RecursionError) and oversized-cursor work before decoding.
        if len(cursor) > _MAX_CURSOR_LEN:
            raise ValueError('cursor too long')
        data = json.loads(base64.b64decode(cursor, validate=True).decode('utf-8'))
        if not isinstance(data, dict):
            raise ValueError('cursor is not an object')
        scored_at = data['scored_at']
        server_id = data['server_id']
        if not isinstance(server_id, str):
            raise ValueError('server_id is not a string')
        # json.loads yields lone surrogates (\ud800) and NULs (\u0000) as str; both fail
        # later at the DB bind (UnicodeEncodeError / psycopg 'cannot contain NUL'), i.e.
        # outside this guard. Reject them here.
        if '\x00' in server_id:
            raise ValueError('NUL in server_id')
        server_id.encode('utf-8')
        if scored_at is not None:
            if not isinstance(scored_at, str):
                raise ValueError('scored_at is not a string')
            scored_at = datetime.fromisoformat(scored_at)
        # `id` is the unique tiebreak (r11-143). Cursors minted before it have no `id`;
        # they keep the old two-column keyset. bool is an int subclass: reject it.
        row_id = data.get('id')
        if row_id is not None:
            if isinstance(row_id, bool) or not isinstance(row_id, int):
                raise ValueError('id is not an integer')
            if not (-(2 ** 63) <= row_id < 2 ** 63):
                raise ValueError('id out of BIGINT range')
    except (ValueError, KeyError, TypeError, UnicodeError, RecursionError):
        # binascii.Error, json.JSONDecodeError and UnicodeError are all ValueError
        # subclasses; RecursionError is a backstop under the length cap.
        raise HTTPException(status_code=400, detail='invalid ?cursor= value')
    return {'scored_at': scored_at, 'server_id': server_id, 'id': row_id}

def _mint_cursor(row) -> str:
    """The ?cursor= value that resumes after `row`."""
    # Must be JSON-serializable AND comparable to the scored_at column on decode
    # (Postgres casts the ISO string to timestamp). A raw datetime here made
    # json.dumps raise -> a 500 on EVERY default request once total rows > limit
    # (always true on prod). ISO string matches the row-output contract.
    data = {
        'scored_at': row.scored_at.isoformat() if row.scored_at else None,
        'server_id': row.server_id,
        'id': row.id,
    }
    return base64.b64encode(json.dumps(data).encode('utf-8')).decode('utf-8')


def pool_ids_from(db) -> tuple:
    """(ids of the held-back pool, the ids among them whose public page shows labels).

    The same rule as rating_view.shown_scores, for the whole registry in a few reads:
    _pool_sql narrows in SQL, served_tier.held_back confirms, and served_versions is the
    batched form of the version pick shown_scores uses."""
    from risk_tier_by_source_report_api import served_versions
    from server_registry_search_api import _pool_sql
    from served_tier import HYBRID_MODEL_VERSIONS, held_back

    held = sorted(sid for sid, name, description, url in db.query(
        McpServerRegistry.server_id, McpServerRegistry.name, McpServerRegistry.description,
        McpServerRegistry.url).filter(_pool_sql()) if held_back(name, description, url))
    hybrid = set()
    for i in range(0, len(held), 1000):
        hybrid.update(sid for (sid,) in db.query(McpLlmAxisScore.server_id).filter(
            McpLlmAxisScore.server_id.in_(held[i:i + 1000]),
            McpLlmAxisScore.model_version.in_(HYBRID_MODEL_VERSIONS)).distinct())
    served = served_versions(db, sorted(hybrid))
    return frozenset(held), frozenset(s for s in hybrid if served.get(s) in HYBRID_MODEL_VERSIONS)


def _compute_pool_ids() -> tuple:
    from sqlalchemy import text
    from app.db import SessionLocal
    with SessionLocal() as db:
        if db.bind is not None and db.bind.dialect.name == "postgresql":
            db.execute(text("SELECT set_config('statement_timeout', '60000', true)"))
        return pool_ids_from(db)


# The read scans every registry text (about 3 s on prod), so it runs off the request path.
_POOL_IDS = BackgroundValue(_compute_pool_ids, ttl=600.0, err_ttl=60.0,
                            first_wait=1.5, name="axis_scores_pool_ids")


def _shown_filters(db: Session, server_id: Optional[str]) -> list:
    """rating_view.shown_scores as SQL predicates, so a count covers only rows the route shows.

    For one server the pool test is read live. For the whole table the pool comes from
    _POOL_IDS; not known yet (cold process, failed read) -> it is read here, never skipped."""
    import rating_evidence as R
    from app.rating_view import _held_back_ids, _released_ids
    from served_tier import HYBRID_MODEL_VERSIONS

    if server_id:
        held = _held_back_ids(db, [server_id])
        released = _released_ids(db, sorted(held))
    else:
        held, released = _POOL_IDS.get() or pool_ids_from(db)
    preds = []
    if held:
        # A subquery, not a bare NOT IN list: Postgres hashes it once for the whole scan.
        outside = McpLlmAxisScore.server_id.not_in(
            select(McpServerRegistry.server_id).where(McpServerRegistry.server_id.in_(sorted(held))))
        preds.append(or_(outside, and_(McpLlmAxisScore.model_version.in_(HYBRID_MODEL_VERSIONS),
                                       McpLlmAxisScore.server_id.in_(sorted(released)))))
    if R.enabled():
        # EXISTS, not NOT IN: with many unrated servers an id set may not fit work_mem.
        unrated = select(McpServerRegistry.server_id).where(
            McpServerRegistry.server_id == McpLlmAxisScore.server_id,
            McpServerRegistry.risk_tier == R.UNRATED).exists()
        preds.append(or_(McpLlmAxisScore.axis_name != "overall_risk", ~unrated))
    return preds


def _get_axis_scores(
    db: Session,
    server_id: Optional[str] = None,
    axis_name: Optional[str] = None,
    min_p_top: Optional[float] = None,
    max_p_top: Optional[float] = None,
    escalated: Optional[bool] = None,
    limit: int = 50,
    cursor: Optional[str] = None,
    extra: tuple = ()
) -> List[McpLlmAxisScore]:
    query = db.query(McpLlmAxisScore).filter(*extra)

    if server_id:
        query = query.filter(McpLlmAxisScore.server_id == server_id)
    if axis_name:
        query = query.filter(McpLlmAxisScore.axis_name == axis_name)
    if min_p_top is not None:
        query = query.filter(McpLlmAxisScore.p_top >= min_p_top)
    if max_p_top is not None:
        query = query.filter(McpLlmAxisScore.p_top <= max_p_top)
    if escalated is not None:
        query = query.filter(McpLlmAxisScore.escalated == escalated)

    if cursor:
        cursor_data = _decode_cursor(cursor)
        # Compare scored_at as a real timestamp, not as text. The cursor carries an ISO
        # string (JSON-serializable); binding a parsed datetime makes the keyset `<`
        # strict on BOTH Postgres (identical to the prior implicit string->timestamp
        # cast) and sqlite (whose DateTime text is 'YYYY-MM-DD HH:MM:SS.ffffff', so a raw
        # 'YYYY-MM-DDTHH:MM:SS' string mis-compared at the ' ' vs 'T' separator and
        # wrongly re-admitted the cursor row on the next page). scored_at is nullable; a
        # None cursor key keeps the prior direct comparison.
        cursor_scored_at = cursor_data['scored_at']
        # Keyset "after the cursor" must match the ORDER BY below:
        # desc(scored_at), server_id (ASC). So a later row has a LOWER scored_at, or the
        # SAME scored_at and a HIGHER server_id. The server_id comparison was `<`, the
        # wrong direction for an ASC tiebreak -> on a scored_at tie spanning a page
        # boundary (common on prod, where batch scoring stamps rows with the same
        # func.now()) the tied rows after the cursor were dropped and an already-seen row
        # could reappear. Use `>` to walk the tie in ascending server_id order.
        #
        # (scored_at, server_id) is NOT unique: one scoring batch stamps all of a server's
        # axes with the same scored_at, so a page that ended mid-server skipped that
        # server's remaining axes (prod, limit=3: 113 of 201 rows lost; r11-143). The
        # primary key `id` is the final tiebreak (ORDER BY below). The tie predicate is
        # "same (scored_at, server_id) and a higher id"; a cursor minted before `id` was
        # added (no 'id') keeps the old predicate, so an in-flight cursor still works.
        cursor_id = cursor_data['id']

        def _same_server_after():
            if cursor_id is None:
                return McpLlmAxisScore.server_id > cursor_data['server_id']
            return or_(
                McpLlmAxisScore.server_id > cursor_data['server_id'],
                and_(McpLlmAxisScore.server_id == cursor_data['server_id'],
                     McpLlmAxisScore.id > cursor_id),
            )

        if cursor_scored_at is None:
            # next_cursor mints scored_at=None when the page ends on a NULL-scored_at
            # row. `scored_at < None` is not SQL (SQLAlchemy raises ArgumentError -> 500),
            # so this path never worked. Under DESC NULLS FIRST the rows after a NULL
            # cursor are the remaining NULL rows (higher server_id) and then every
            # non-NULL row.
            query = query.filter(
                or_(
                    and_(
                        McpLlmAxisScore.scored_at.is_(None),
                        _same_server_after()
                    ),
                    McpLlmAxisScore.scored_at.is_not(None)
                )
            )
        else:
            # NULL rows sort first, so `NULL < x` (unknown -> excluded) is correct here.
            query = query.filter(
                or_(
                    McpLlmAxisScore.scored_at < cursor_scored_at,
                    and_(
                        McpLlmAxisScore.scored_at == cursor_scored_at,
                        _same_server_after()
                    )
                )
            )

    # NULLS FIRST is Postgres's default for DESC (so prod ordering is unchanged); stating
    # it makes sqlite agree, which the NULL-cursor keyset above relies on.
    query = query.order_by(desc(McpLlmAxisScore.scored_at).nulls_first(),
                           McpLlmAxisScore.server_id,
                           McpLlmAxisScore.id)
    # Fetch one lookahead row beyond the page so the caller can detect "has more" and
    # anchor the cursor on the last RETURNED row. Trimming to the page happens uniformly
    # on every page in get_axis_scores; the single-page sibling endpoints read the full
    # list unchanged (they pass no cursor and never trimmed here before either).
    query = query.limit(limit + 1)

    return query.all()

@router.get("/axis-scores", response_model=AxisScoresResponse)
def get_axis_scores(
    server_id: Optional[str] = Query(None),
    axis_name: Optional[str] = Query(None),
    # p_top is a probability. Bound it: an unbounded float let `nan` (accepted by the
    # float parser) through as `p_top >= 'NaN'`, a full-table scan plus a full count
    # (17.8s on prod) for an always-empty answer. ge AND le reject nan and +/-inf.
    min_p_top: Optional[float] = Query(None, ge=0.0, le=1.0),
    max_p_top: Optional[float] = Query(None, ge=0.0, le=1.0),
    escalated: Optional[bool] = Query(None),
    limit: int = Query(50, ge=1, le=200),
    cursor: Optional[str] = Query(None),
    db: Session = Depends(get_session)
):
    if cursor:
        _decode_cursor(cursor)  # a malformed cursor is a 400 before any read
    # A second listing of a server reads its canonical's rows, as /axis-scores/servers/{id} does.
    if server_id:
        server_id = pool_safe_canonical(db, server_id)
    shown_only = tuple(_shown_filters(db, server_id))
    # Collect limit + 1 rows the route may show. The extra one means another page exists,
    # and next_cursor anchors on the LAST RETURNED row, so `rows`, `next_cursor` and `total`
    # all describe shown rows only. shown_scores stays the final word on every row: when it
    # drops one that shown_only (a cached pool) let through, the next read fills the gap.
    # Usually one read.
    shown: list = []
    after, size = cursor, limit + 1
    while True:
        batch = _get_axis_scores(db, server_id, axis_name, min_p_top, max_p_top,
                                 escalated, size, after, shown_only)
        more = len(batch) > size
        batch = batch[:size]
        shown.extend(shown_scores(db, batch))
        if len(shown) > limit or not more:
            break
        after, size = _mint_cursor(batch[-1]), min(size * 4, 1000)
    has_more = len(shown) > limit
    page = shown[:limit]

    rows = []
    for result in page:
        row = AxisScoreRow(
            server_id=result.server_id,
            axis_name=result.axis_name,
            label=result.label,
            label_index=result.label_index,
            p_top=result.p_top,
            p_critical=result.p_critical,
            p_danger=result.p_danger,
            escalated=result.escalated,
            # scored_at is nullable (models.py: Mapped[Optional[datetime]]); in Postgres
            # ORDER BY scored_at DESC is NULLS FIRST, so a NULL-scored_at row lands at the
            # top of this default query. Guard the isoformat() like the sibling handlers
            # below (#12368-class: unguarded .isoformat() on None -> 500 on prod).
            scored_at=result.scored_at.isoformat() if result.scored_at else None
        )
        rows.append(row)

    next_cursor = _mint_cursor(page[-1]) if has_more else None

    total = db.query(func.count(McpLlmAxisScore.id)).filter(
        and_(
            server_id is None or (McpLlmAxisScore.server_id == server_id),
            axis_name is None or (McpLlmAxisScore.axis_name == axis_name),
            min_p_top is None or (McpLlmAxisScore.p_top >= min_p_top),
            max_p_top is None or (McpLlmAxisScore.p_top <= max_p_top),
            escalated is None or (McpLlmAxisScore.escalated == escalated),
            *shown_only
        )
    ).scalar()

    return AxisScoresResponse(
        rows=rows,
        next_cursor=next_cursor,
        total=total
    )

@router.get("/axis-scores/servers/{server_id}", response_model=AxisScoresResponse)
def get_server_axis_scores(
    server_id: str,
    db: Session = Depends(get_session)
):
    # An alias listing (server_identity: the same server listed by another directory) reads
    # its canonical's rows, as /s/{alias} (301), the badge, MCP get_assessment and (#19491)
    # /verdict_summary, /entity, scoring-consistency and risk_axes do (app/identity.py). On
    # prod 2026-12-26 this route answered all 13 sampled aliases with the alias row's own
    # (mostly empty) scores while the canonical was scored (r11-218). Fails open to the id.
    server_id = pool_safe_canonical(db, server_id)
    results = shown_scores(db, _get_axis_scores(db, server_id=server_id, limit=200))

    rows = []
    for result in results:
        row = AxisScoreRow(
            server_id=result.server_id,
            axis_name=result.axis_name,
            label=result.label,
            label_index=result.label_index,
            p_top=result.p_top,
            p_critical=result.p_critical,
            p_danger=result.p_danger,
            escalated=result.escalated,
            scored_at=result.scored_at.isoformat() if result.scored_at else None
        )
        rows.append(row)

    total = len(rows)

    return AxisScoresResponse(
        rows=rows,
        next_cursor=None,
        total=total
    )

@router.get("/axis-scores/summary/{server_id}", response_model=SummaryResponse)
def get_server_axis_summary(
    server_id: str,
    db: Session = Depends(get_session)
):
    # An alias listing (server_identity: the same server listed by another directory) reads
    # its canonical's rows, as /s/{alias} (301), the badge, MCP get_assessment and (#19491)
    # /verdict_summary, /entity, scoring-consistency and risk_axes do (app/identity.py). On
    # prod 2026-12-26 this route answered all 13 sampled aliases with the alias row's own
    # (mostly empty) scores while the canonical was scored (r11-218). Fails open to the id.
    requested_id, server_id = server_id, pool_safe_canonical(db, server_id)
    # Latest row per axis. Was `GROUP BY axis_name` while selecting non-grouped,
    # non-aggregated columns -- invalid in Postgres (500; sqlite tolerated it, which
    # is why it passed the self-test). Use a row_number() window (newest scored_at per
    # axis = rn 1); portable across Postgres AND sqlite (unlike DISTINCT ON). #12368.
    #
    # SERVING-READ HAZARD (POSTMORTEM_20261030): this "newest scored_at per axis" is a
    # LIVE serving read that honored NO allowlist -- any current-timestamp write to
    # mcp_llm_axis_scores (a partial-axis live probe, an experimental model_version, a
    # v6 rescore) silently became "latest" and hijacked the served product (it degraded
    # 1541 servers' overviews once). FIX: when the operator has armed a serving
    # allowlist, restrict to rows whose model_version is on it BEFORE picking
    # latest-per-axis, so an off-allowlist write can never be served on timestamp alone.
    # DEFAULT OFF (allowlist is None) -> the filter is NOT applied and this read is
    # byte-for-byte the prior newest-scored_at-per-axis behavior. See
    # serving_model_allowlist.py and SERVING_FULL_MODEL_ALLOWLIST.
    allowlist = serving_model_allowlist()
    base = db.query(McpLlmAxisScore).filter(McpLlmAxisScore.server_id == server_id)
    if allowlist is not None:
        base = base.filter(McpLlmAxisScore.model_version.in_(allowlist))
    base_sq = base.subquery()
    rn = func.row_number().over(
        partition_by=base_sq.c.axis_name,
        order_by=desc(base_sq.c.scored_at),
    ).label("rn")
    sub = (
        db.query(
            base_sq.c.server_id, base_sq.c.axis_name, base_sq.c.label, base_sq.c.label_index,
            base_sq.c.p_top, base_sq.c.p_critical, base_sq.c.p_danger,
            base_sq.c.escalated, base_sq.c.scored_at,
            base_sq.c.model_version,  # read by shown_scores (held-back pool), not returned
            rn,
        )
        .subquery()
    )
    results, model_overall = published_scores(db, server_id, db.query(sub).filter(sub.c.rn == 1).all())

    rows = []
    for result in results:
        row = SummaryRow(
            axis_name=result.axis_name,
            label=result.label,
            label_index=result.label_index,
            p_top=result.p_top,
            p_critical=result.p_critical,
            p_danger=result.p_danger,
            escalated=result.escalated,
            scored_at=result.scored_at.isoformat() if result.scored_at else None
        )
        rows.append(row)

    total = len(rows)

    return SummaryResponse(
        rows=rows,
        total=total,
        model_overall_risk=model_overall,
        server_id=server_id,
        requested_server_id=requested_id if requested_id != server_id else None
    )

if __name__ == '__main__':
    from fastapi.testclient import TestClient
    from app.db import Base
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    test_data = [
        McpLlmAxisScore(
            server_id="server1",
            axis_name="overall_risk",
            label="High",
            label_index=3,
            p_top=0.9,
            p_critical=0.8,
            p_danger=0.7,
            escalated=True,
            scored_at=datetime.now()
        ),
        McpLlmAxisScore(
            server_id="server1",
            axis_name="auth_strength",
            label="Medium",
            label_index=2,
            p_top=0.6,
            p_critical=0.5,
            p_danger=0.4,
            escalated=False,
            scored_at=datetime.now()
        ),
        McpLlmAxisScore(
            server_id="server2",
            axis_name="overall_risk",
            label="Low",
            label_index=1,
            p_top=0.3,
            p_critical=0.2,
            p_danger=0.1,
            escalated=False,
            scored_at=datetime.now()
        ),
    ]

    engine = create_engine('sqlite:///:memory:')
    Base.metadata.create_all(engine)
    SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

    def override_get_session():
        session = SessionLocal()
        try:
            for data in test_data:
                session.add(data)
            session.commit()
            yield session
        finally:
            session.close()

    from app import app
    app.dependency_overrides[get_session] = override_get_session

    client = TestClient(app)

    # Test 1: GET /axis-scores returns rows and next_cursor
    response = client.get("/axis-scores")
    assert response.status_code == 200
    assert len(response.json()["rows"]) > 0
    assert "next_cursor" in response.json()

    # Test 2: GET /axis-scores/servers/{server_id} returns all 7 axes
    response = client.get("/axis-scores/servers/server1")
    assert response.status_code == 200
    assert len(response.json()["rows"]) == 2

    # Test 3: GET /axis-scores/summary/{server_id} returns 7 rows, one per axis
    response = client.get("/axis-scores/summary/server1")
    assert response.status_code == 200
    assert len(response.json()["rows"]) == 2

    # Test 4: Filter by axis_name returns only matching rows
    response = client.get("/axis-scores?axis_name=overall_risk")
    assert response.status_code == 200
    assert len(response.json()["rows"]) == 2

    # Test 5: Limit param caps row count
    response = client.get("/axis-scores?limit=1")
    assert response.status_code == 200
    assert len(response.json()["rows"]) == 1

    # Serving-allowlist two-pole (OFF=newest-scored_at as today; ON=off-allowlist newer
    # partial row is IGNORED, armed full model served): see
    # test_serving_allowlist_two_pole.py -- a hermetic, DB-direct test that does not need
    # the full-app client above, so it runs in environments where this __main__ block's
    # `from app import app` wiring cannot build the schema.

    print("PASS")