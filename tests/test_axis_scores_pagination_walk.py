"""Regression test for the /axis-scores cursor pagination off-by-one pair.

Two coupled bugs in the lookahead/trim pattern of axis_scores_query_api._get_axis_scores
+ get_axis_scores (pre-existing; NOT fixed by #16916, which only cured the 500):

  1. DROPPED BOUNDARY ROW (page 1 -> 2): _get_axis_scores fetched limit+1 but only
     trimmed the lookahead row `if cursor` (never on page 1). next_cursor then anchored
     on results[-1] -- the lookahead row (the limit+1'th), which was NOT returned
     (rows[:limit]). Page 2's filter is strict `<`, so that boundary row was excluded
     there too -> silently dropped from the result set entirely.

  2. PAGINATION DEAD-ENDS AFTER PAGE 2: on a cursored page _get_axis_scores trimmed to
     `limit` BEFORE get_axis_scores checked `len(results) == limit + 1`, so that check
     was never true on page >=2 -> next_cursor was always None -> page 3+ unreachable
     regardless of how many rows remained.

Invariant under test: walking /axis-scores by next_cursor from the first page to a None
cursor must visit EVERY row exactly once, in (scored_at DESC, server_id ASC) order.

All rows carry a DISTINCT scored_at (distinct days) so the walk order is unambiguous and
the sqlite DateTime text format ('YYYY-MM-DD ...' vs isoformat 'YYYY-MM-DDT...') never
decides a comparison -- isolating the pagination logic from a dialect artifact.
"""
from datetime import datetime

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import get_session
from app.models import Base, McpLlmAxisScore

import axis_scores_query_api

# 7 rows, distinct server_id + distinct scored_at day. Insert out of order so the
# endpoint's ORDER BY -- not insertion order -- is what the walk relies on.
# Expected walk order = scored_at DESC: a(06-07) .. g(06-01).
_ROWS = [
    ("s_c", datetime(2026, 6, 5)),
    ("s_a", datetime(2026, 6, 7)),
    ("s_f", datetime(2026, 6, 2)),
    ("s_d", datetime(2026, 6, 4)),
    ("s_b", datetime(2026, 6, 6)),
    ("s_g", datetime(2026, 6, 1)),
    ("s_e", datetime(2026, 6, 3)),
]
EXPECTED_ORDER = ["s_a", "s_b", "s_c", "s_d", "s_e", "s_f", "s_g"]


@pytest.fixture
def client():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine)
    db = Session()
    for i, (sid, ts) in enumerate(_ROWS, start=1):
        db.add(McpLlmAxisScore(id=i, server_id=sid, axis_name="overall_risk",
                               model_version="v3", label="X", label_index=1,
                               p_top=0.5, p_critical=None, p_danger=None,
                               escalated=None, scored_at=ts))
    db.commit()

    app = FastAPI()
    app.include_router(axis_scores_query_api.router)
    app.dependency_overrides[get_session] = lambda: db
    return TestClient(app)


def _walk(client, limit):
    """Follow next_cursor from the first page until it is None. Returns the ordered
    list of server_ids seen. Hard-capped so a (buggy) non-terminating walk fails loudly
    rather than hanging."""
    seen = []
    cursor = None
    for _ in range(50):  # > any valid page count for 7 rows; guards a runaway cursor
        url = f"/axis-scores?limit={limit}"
        if cursor:
            url += f"&cursor={cursor}"
        r = client.get(url)
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["total"] == len(_ROWS), f"total should be full count, got {body['total']}"
        seen.extend(row["server_id"] for row in body["rows"])
        cursor = body["next_cursor"]
        if cursor is None:
            break
    else:
        pytest.fail("pagination did not terminate within the page cap (runaway next_cursor)")
    return seen


@pytest.mark.parametrize("limit", [2, 3, 7])
def test_full_walk_visits_every_row_once_in_order(client, limit):
    seen = _walk(client, limit)
    # Bug 1 (dropped boundary row) and bug 2 (dead-end after page 2) both surface here:
    # the buggy walk returns a strict subset. The fix must return all rows, no dup, in order.
    assert seen == EXPECTED_ORDER, (
        f"limit={limit}: walk must visit every row once in scored_at-DESC order; "
        f"got {seen}"
    )


def test_single_page_when_limit_covers_all(client):
    # limit >= total: exactly one page, next_cursor None, no lookahead leak.
    r = client.get("/axis-scores?limit=10")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["next_cursor"] is None
    assert [row["server_id"] for row in body["rows"]] == EXPECTED_ORDER
    assert len(body["rows"]) == len(_ROWS)


# Rows that SHARE a scored_at (the common prod case: a batch score stamps every row with
# the same func.now()). The keyset tiebreak must walk these in server_id-ASC order across
# a page boundary. The wrong `<` direction dropped the tied rows after the cursor and
# re-admitted an already-seen one -- distinct-timestamp rows never exercised it.
_TIE_TS = datetime(2026, 6, 4)
_TIED_SERVER_IDS = ["s_t1", "s_t2", "s_t3", "s_t4", "s_t5"]


@pytest.fixture
def tie_client():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine)
    db = Session()
    # insert out of server_id order; all share _TIE_TS
    for i, sid in enumerate([_TIED_SERVER_IDS[2], _TIED_SERVER_IDS[0], _TIED_SERVER_IDS[4],
                             _TIED_SERVER_IDS[1], _TIED_SERVER_IDS[3]], start=1):
        db.add(McpLlmAxisScore(id=i, server_id=sid, axis_name="overall_risk",
                               model_version="v3", label="X", label_index=1,
                               p_top=0.5, p_critical=None, p_danger=None,
                               escalated=None, scored_at=_TIE_TS))
    db.commit()
    app = FastAPI()
    app.include_router(axis_scores_query_api.router)
    app.dependency_overrides[get_session] = lambda: db
    return TestClient(app)


@pytest.mark.parametrize("limit", [2, 3])
def test_full_walk_over_tied_timestamps(tie_client, limit):
    seen = _walk_rows(tie_client, limit, total=len(_TIED_SERVER_IDS))
    assert seen == _TIED_SERVER_IDS, (
        f"limit={limit}: equal-scored_at rows must be walked once in server_id-ASC order; "
        f"got {seen}"
    )


def _walk_rows(client, limit, total):
    seen = []
    cursor = None
    for _ in range(50):
        url = f"/axis-scores?limit={limit}"
        if cursor:
            url += f"&cursor={cursor}"
        r = client.get(url)
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["total"] == total
        seen.extend(row["server_id"] for row in body["rows"])
        cursor = body["next_cursor"]
        if cursor is None:
            break
    else:
        pytest.fail("pagination did not terminate within the page cap (runaway next_cursor)")
    return seen
