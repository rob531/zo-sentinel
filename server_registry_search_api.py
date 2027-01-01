import base64
import hashlib
import json

from cryptography.fernet import Fernet, InvalidToken
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from typing import List, Optional
from datetime import datetime
from sqlalchemy import and_, false, func, or_, true
from sqlalchemy.exc import OperationalError
from app.db import get_session
from app.settings import settings
from app.identity import canonical_map
from app.read_surface_guard import arm_statement_timeout, is_statement_timeout
from app.models import McpLlmAxisScore, McpServerRegistry
from app.rating_view import record_gates, stored_unrated
from rating_evidence import UNRATED
from served_tier import TIERS, UNASSESSED, held_back, is_hidden, published_tier
from verdict_breakdown_api import _latest_model_version

router = APIRouter()

MAX_LIMIT = 100
# Reads one tier-filtered page may take while held-back rows are dropped (r11-45).
_MAX_READ_ROUNDS = 4
_MAX_CURSOR_LEN = 512
_READ_BUDGET_DETAIL = ("search exceeded the read budget -- this name filter is too "
                       "slow to serve right now; narrow it and retry")


def _like_literal(s: str) -> str:
    """Escape LIKE metacharacters so ``s`` matches only itself (escape char ``\\``)."""
    return s.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _canonical_tier(value: Optional[str]) -> Optional[str]:
    """Spell a ?risk_tier= value the way the registry stores it and the response shows it.

    The filter is an exact match against the stored column, and the response prints
    tiers as "HIGH" and "unassessed". On prod (2026-12-22) ?risk_tier=high, Critical
    or " HIGH" returned 200 with 0 results while HIGH returned 100 (r11-41): a
    lowercase lookup looked like "no risky servers". Only the published spellings are
    rewritten; any other value still matches the stored text as typed."""
    if value is None:
        return None
    folded = value.strip()
    if folded.upper() in TIERS:
        return folded.upper()
    if folded.upper() == UNRATED:
        return UNRATED
    if folded.lower() == UNASSESSED:
        return UNASSESSED
    return value


def _folded_text(value) -> Optional[str]:
    """A typed ?q= / ?name= with its surrounding whitespace removed; None if blank.

    The name filter is a substring match, so padding is part of the needle: on prod
    (2026-12-23) q=slack returned 100 rows, "slack " 77 and " slack" 9 -- a pasted
    name with a trailing space silently lost most of its matches (r11-56). No stored
    name is padded (0 of 665k), so trimming the needle loses no match. Interior
    spaces are kept ("real estate" still means that phrase)."""
    if not isinstance(value, str):
        return None
    return value.strip() or None


def _canonical_source(value) -> Optional[str]:
    """Spell a ?registry_source= value the way the registry stores it.

    The filter is an exact match, and every stored source is lowercase and unpadded
    (prod census 2026-12-23: 12 sources, 0 non-canonical rows of 665k). On prod
    registry_source=github returned rows while "GitHub" and " github" returned 200
    with 0 results (r11-56), the same silent-empty class as ?risk_tier= (r11-41).
    Folding the typed value keeps plain SQL equality; blank means no filter."""
    if not isinstance(value, str):
        return None
    return value.strip().lower() or None


class ServerSearchResult(BaseModel):
    # Mirrors McpServerRegistry: every column but the key is nullable, and
    # last_assessed is a datetime. Declaring them str made the response fail
    # validation (HTTP 500) as soon as one assessed or part-filled row matched.
    server_id: str
    name: Optional[str] = None
    registry_source: Optional[str] = None
    url: Optional[str] = None
    description: Optional[str] = None
    risk_tier: Optional[str] = None
    last_assessed: Optional[datetime] = None

class ServerSearchResponse(BaseModel):
    results: List[ServerSearchResult]
    count: int
    # Pass back as ?after= for the next page; None when no further row matches.
    next_cursor: Optional[str] = None


def _cursor_fernet() -> Fernet:
    # Domain-separated key derived from the app secret already in use: no new credential.
    raw = hashlib.sha256(b"servers-search-cursor:v1:" + settings.JWT_SECRET.encode()).digest()
    return Fernet(base64.urlsafe_b64encode(raw))


def _seal_cursor(bucket: str, server_id: str) -> str:
    """A resume point in the order (assessed, server_id), sealed (encrypted + MAC).

    The resume point can be a row the page did not show (a held-back row dropped by
    ?risk_tier=), and its bucket says whether the stored tier is assessed. Sealed, the
    client can neither read that nor forge a cursor to probe an id (Argon r11-45)."""
    return _cursor_fernet().encrypt(json.dumps([bucket, server_id]).encode()).decode()


def _parse_cursor(after: Optional[str]):
    """?after= -> (bucket, server_id), or None for the first page.

    Before r11-45 there was no way past page one: page= and offset= were ignored
    and count was the page length (prod 2026-12-22, q=slack page=2 returned page 1).
    A malformed or tampered cursor is a 400, never a silent restart from page one."""
    if after is None or after == "":
        return None
    bad = HTTPException(status_code=400, detail="invalid ?after= cursor")
    if len(after) > _MAX_CURSOR_LEN:
        raise bad
    try:
        bucket, key = json.loads(_cursor_fernet().decrypt(after.encode()))
    except (InvalidToken, ValueError, TypeError) as e:
        raise bad from e
    if bucket not in ("a", "u") or not isinstance(key, str) or not key:
        raise bad
    return bucket, key

# Every alternative of served_tier.HELD_BACK_RE contains one of these ASCII needles
# (payments? / commerce / x402 / ap2 / ucp), and none contains s, k or i, the letters
# Python's re.I folds to non-ASCII; so any text held_back() matches, this matches too.
_POOL_NEEDLES = ("payment", "commerce", "x402", "ap2", "ucp")


def _pool_sql():
    """SQL superset of served_tier.held_back over the same text (name, description, url
    joined by single spaces), so a pattern that spans two fields is still caught."""
    text = (func.coalesce(McpServerRegistry.name, "") + " "
            + func.coalesce(McpServerRegistry.description, "") + " "
            + func.coalesce(McpServerRegistry.url, ""))
    return or_(*(text.ilike(f"%{n}%") for n in _POOL_NEEDLES))


def _shown_tiers(db_session, servers) -> dict:
    """server_id -> the tier its public page shows.

    One server can be listed in several directories. Every listing's page shows the
    canonical listing's assessment, so its tier (and whether it is hidden) is read from
    the canonical row, not from the listing that matched the search."""
    canon = canonical_map(db_session, [s.server_id for s in servers])
    rows = {s.server_id: s for s in servers}
    missing = set(canon.values()) - set(rows)
    if missing:
        rows.update((s.server_id, s) for s in db_session.query(McpServerRegistry)
                    .filter(McpServerRegistry.server_id.in_(missing)))
    subject = {s.server_id: rows.get(canon.get(s.server_id), s) for s in servers}
    pool = _payments_pool_tiers(db_session, {s.server_id: s for s in subject.values()}.values())
    return {sid: pool.get(s.server_id, s.risk_tier) for sid, s in subject.items()}


def _payments_pool_tiers(db_session, servers) -> dict:
    """server_id -> publishable tier (or None) for the agent-payments servers in `servers`.

    Same rule as the public page (app/public_pages.load_public_view): the served
    model_version, which honours the serving allowlist, decides whether the server is
    released, and a released server shows the tier published from that version. The
    registry's risk_tier is not used: it is left untouched while a server is hidden,
    so it can still hold the over-rated label."""
    pool = {s.server_id: s for s in servers if held_back(s.name, s.description, s.url)}
    tiers = dict.fromkeys(pool)
    # A public report, version floor or decided rating is not a hidden label: its tier shows.
    tiers.update((sid, g["published_overall_risk"]) for sid, g in record_gates(db_session, pool).items())
    served = {}
    for sid, s in pool.items():
        mv = _latest_model_version(db_session, sid)
        if tiers[sid] is None and not is_hidden(s.name, s.description, s.url, mv):
            served[sid] = mv
    if served:
        labels = {sid: {} for sid in served}
        for row in db_session.query(
                McpLlmAxisScore.server_id, McpLlmAxisScore.model_version,
                McpLlmAxisScore.axis_name, McpLlmAxisScore.label,
        ).filter(McpLlmAxisScore.server_id.in_(served),
                 McpLlmAxisScore.model_version.in_(set(served.values()))):
            if row.label and served[row.server_id] == row.model_version:
                labels[row.server_id][row.axis_name] = row.label
        for sid, found in labels.items():
            if tiers[sid]:
                continue
            tiers[sid] = (UNRATED if stored_unrated(pool[sid]) else
                          published_tier(pool[sid].url, pool[sid].name, found,
                                         source=pool[sid].registry_source))
    return tiers


@router.get("/servers/search", response_model=ServerSearchResponse)
def search_servers(
    name: Optional[str] = Query(None),
    registry_source: Optional[str] = Query(None),
    risk_tier: Optional[str] = Query(None),
    limit: int = Query(10),
    db_session=Depends(get_session),
    q: Optional[str] = Query(None, description="Alias for name"),
    after: Optional[str] = Query(None, description="next_cursor from the previous page"),
):
    # Direct (non-HTTP) callers that omit q get the Query default object, not None.
    name = _folded_text(name) or _folded_text(q)
    registry_source = _canonical_source(registry_source)
    cursor = _parse_cursor(after if isinstance(after, str) else None)
    limit = max(1, min(limit, MAX_LIMIT))
    risk_tier = _canonical_tier(risk_tier if isinstance(risk_tier, str) else None)

    query = db_session.query(McpServerRegistry)

    if name:
        # Match the text the caller typed, literally: % and _ are LIKE wildcards and
        # \ is the escape character, so unescaped, q=_ matched every name and q=50%
        # matched any name containing "50" (r11-28).
        query = query.filter(
            McpServerRegistry.name.ilike(f"%{_like_literal(name)}%", escape="\\"))

    if registry_source:
        query = query.filter(McpServerRegistry.registry_source == registry_source)

    if risk_tier:
        query = query.filter(McpServerRegistry.risk_tier == risk_tier)

    # Bound the filtered read. A leading-wildcard ILIKE(%name%) cannot use a btree
    # index, so a rare/no-match term seq-scans the full 600k+ registry before the
    # LIMIT can short-circuit it -- the WEBUI-NIGHTLY-08c2083e worker-blocking class.
    # SET LOCAL statement_timeout -> the DB cancels a runaway query (fast honest 503,
    # no worker pin); no-op on sqlite (dev/CI). Root cure (trigram index) is HELD.
    arm_statement_timeout(db_session)
    try:
        # A total order before the LIMIT: without one Postgres returns whichever
        # matching rows its scan reaches first, so the same search gave a different
        # shortlist each time (r11-31: postgres shared 1/10 then 0/10 across 3 calls).
        # server_id is the primary key, so the order is total and index-backed.
        #
        # Assessed rows first (r11-35): ordered by key alone, a risk lookup's first
        # page mixed in rows with no verdict while hundreds existed (prod 2026-12-22:
        # q=slack 5/10 unassessed with 725/1107 assessed). Two PK-ordered reads, not
        # a CASE sort key: a computed key forces a full sort of every match (prod
        # EXPLAIN 0.2ms -> 477ms bare, 732ms q=mcp), while each read below walks the
        # index and stops at its LIMIT. The pair is the total order
        # (assessed, server_id); the second read fills only what the first left.
        # "Assessed" is the allowlist the served tier uses, so a blank, padded or
        # sentinel tier ("pending", " unassessed ") never ranks as a verdict.
        # With ?risk_tier= every matched row stores exactly that value, so its bucket is
        # known here and goes to SQL as a constant the planner folds. Without it,
        # risk_tier=unassessed made the first read walk all 665k keys to return 0 rows
        # (prod EXPLAIN 1.7s vs 0.3ms).
        fixed = None if not risk_tier else risk_tier.strip().upper() in TIERS
        assessed = (func.upper(func.trim(McpServerRegistry.risk_tier)).in_(TIERS)
                    if fixed is None else (true() if fixed else false()))
        unassessed = (or_(McpServerRegistry.risk_tier.is_(None), ~assessed)
                      if fixed is None else (false() if fixed else true()))
        # Held-back rows are ranked by the tier they SHOW, not the one stored (r11-63).
        # A held-back agent-payments server keeps its stored (over-rated) tier while its
        # page shows none, so ranked by the stored tier it sat among the verdicts, ahead
        # of every unassessed row: its place on the page said "this hidden server has a
        # stored verdict". Without ?risk_tier=, a row the pool pattern can match and that
        # shows no verdict is placed in the unassessed read instead; the pool flag comes
        # back with each row (computed in SQL) so the two reads partition the rows exactly (no row is lost or
        # shown twice). With ?risk_tier= a hidden row never matches, so nothing moves.
        # Residuals (documented, not fixed here): a listing whose own text does not match
        # the pool but whose canonical row is hidden still ranks by its own stored tier
        # (the canonical lookup is not on this path); and a pool row still stored
        # "unassessed" whose released score shows a verdict sits in the unassessed read
        # (an un-synced cache, no hidden tier involved).
        move = fixed is None
        pool = (_pool_sql() if move else false()).label("pool")
        stored_a = (assessed if move else false()).label("stored_a")
        tail_scope = or_(unassessed, _pool_sql()) if move else unassessed
        #
        # Paging (r11-45): ?after= resumes strictly after the cursor row in that same
        # order, and each read takes one row more than the page so the page knows
        # whether another exists. Both reads stay PK range scans that stop at LIMIT.
        want = limit + 1
        # A tier-filtered page reads at least a full page per round, so a caller's
        # small limit cannot shrink the budget of dropped rows it reads past.
        first_batch = max(want, MAX_LIMIT + 1) if risk_tier else want
        sid = McpServerRegistry.server_id

        def read_after(cur, batch_size):
            if cur is None or cur[0] == "a":
                head = query.filter(assessed)
                if cur is not None:
                    head = head.filter(sid > cur[1])
                first = head.add_columns(pool).order_by(sid).limit(batch_size).all()
            else:
                first = []
            rest = []
            if len(first) < batch_size:
                tail = query.filter(tail_scope)
                if first:
                    # A row whose tier flips between the two reads is excluded in SQL,
                    # before LIMIT: deduped afterwards it cost a slot, so a short read
                    # looked exhausted and cut every later row (Argon, r11-45 v1).
                    # A pool row is not excluded: the tail is where it is shown when
                    # it shows no verdict, and the emit rule below skips it otherwise.
                    tail = tail.filter(~sid.in_([s.server_id for s, p in first if not p]))
                if cur is not None and cur[0] == "u":
                    tail = tail.filter(sid > cur[1])
                rest = (tail.add_columns(pool, stored_a).order_by(sid)
                        .limit(batch_size - len(first)).all())
            return ([("a", s, bool(p), True) for s, p in first]
                    + [("u", s, bool(p), bool(a)) for s, p, a in rest])

        def shown_here(b, is_pool, is_stored_a, shown):
            """True when this read is the row's place in the (shown bucket, id) order."""
            if not move or not is_pool:
                return True          # stored bucket == placement, as before
            verdict = isinstance(shown, str) and shown in TIERS
            if b == "a":
                return verdict       # a pool row showing no verdict is placed in the tail
            return not verdict if is_stored_a else True

        # With ?risk_tier= a row whose shown tier differs from its stored one is
        # dropped below; a hidden tier must not be inferable from which rows the
        # filter returns. So the page reads on (internal cursor) until limit+1 rows
        # are kept or the matches run out. If the round budget runs out first, the
        # cursor resumes after the last row SCANNED (sealed), so the next page always
        # makes progress instead of re-reading the same dropped rows (Argon r11-45 v2).
        kept, kept_ids, tiers, cur = [], set(), {}, cursor
        exhausted = False
        for rnd in range(_MAX_READ_ROUNDS):
            # Without ?risk_tier= the first round reads limit+1, as before. Placing pool
            # rows by their shown tier can drop rows in a round (hidden rows in the
            # verdict read, released ones re-scanned by the unassessed read), so a later
            # round reads a full page: at limit=10 a q=x402 page otherwise came back empty
            # with a cursor after 44 rows (Argon r11-63 v1).
            batch_size = first_batch if rnd == 0 else max(first_batch, MAX_LIMIT + 1)
            batch = read_after(cur, batch_size)
            tiers.update(_shown_tiers(db_session, [r[1] for r in batch]))
            for b, s, is_pool, is_stored_a in batch:
                if s.server_id not in kept_ids and (
                        not risk_tier or tiers[s.server_id] == risk_tier) and shown_here(
                            b, is_pool, is_stored_a, tiers[s.server_id]):
                    kept.append((b, s))
                    kept_ids.add(s.server_id)
            if batch:
                cur = (batch[-1][0], batch[-1][1].server_id)
            if len(kept) > limit or len(batch) < batch_size:
                exhausted = len(batch) < batch_size
                break
        if len(kept) > limit:
            kept = kept[:limit]
            resume = (kept[-1][0], kept[-1][1].server_id)
        else:
            resume = None if exhausted else cur
        next_cursor = _seal_cursor(*resume) if resume else None
        results = [s for _, s in kept]
    except OperationalError as e:
        if is_statement_timeout(e):
            raise HTTPException(status_code=503, detail=_READ_BUDGET_DETAIL) from e
        raise


    return {
        "results": [
            {
                "server_id": server.server_id,
                "name": server.name,
                "registry_source": server.registry_source,
                "url": server.url,
                "description": server.description,
                "risk_tier": tiers[server.server_id],
                "last_assessed": server.last_assessed
            } for server in results
        ],
        "count": len(results),
        "next_cursor": next_cursor,
    }

if __name__ == "__main__":
    from fastapi.testclient import TestClient
    from app.db import Base, engine
    from app.models import McpServerRegistry
    from sqlalchemy.orm import sessionmaker

    # Setup test database
    Base.metadata.create_all(engine)
    SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

    # Override dependency for testing
    app.dependency_overrides[get_session] = lambda: SessionLocal()

    # Create test data
    test_servers = [
        McpServerRegistry(
            server_id="1",
            name="Test Server 1",
            registry_source="source1",
            url="http://test1.com",
            description="Test description 1",
            risk_tier="low",
            last_assessed="2023-01-01"
        ),
        McpServerRegistry(
            server_id="2",
            name="Test Server 2",
            registry_source="source2",
            url="http://test2.com",
            description="Test description 2",
            risk_tier="medium",
            last_assessed="2023-01-02"
        ),
        McpServerRegistry(
            server_id="3",
            name="Partial Match Server",
            registry_source="source1",
            url="http://partial.com",
            description="Partial match description",
            risk_tier="high",
            last_assessed="2023-01-03"
        )
    ]

    # Add test data to session
    session = SessionLocal()
    session.add_all(test_servers)
    session.commit()

    # Create test client
    client = TestClient(app)

    # Test name filter
    response = client.get("/servers/search?name=Test")
    assert len(response.json()["results"]) == 2
    assert all("Test Server" in server["name"] for server in response.json()["results"])

    # Test partial name match
    response = client.get("/servers/search?name=Partial")
    assert len(response.json()["results"]) == 1
    assert response.json()["results"][0]["name"] == "Partial Match Server"

    # Test registry_source filter
    response = client.get("/servers/search?registry_source=source1")
    assert len(response.json()["results"]) == 2
    assert all(server["registry_source"] == "source1" for server in response.json()["results"])

    # Test risk_tier filter
    response = client.get("/servers/search?risk_tier=medium")
    assert len(response.json()["results"]) == 1
    assert response.json()["results"][0]["risk_tier"] == "medium"

    # Test limit
    response = client.get("/servers/search?limit=1")
    assert len(response.json()["results"]) == 1

    # Test all filters combined
    response = client.get("/servers/search?name=Test&registry_source=source1&risk_tier=low")
    assert len(response.json()["results"]) == 1
    assert response.json()["results"][0]["name"] == "Test Server 1"

    print("PASS")