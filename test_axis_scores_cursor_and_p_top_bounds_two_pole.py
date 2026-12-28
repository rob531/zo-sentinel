"""test_axis_scores_cursor_and_p_top_bounds_two_pole.py -- regression guard for two live
defects on the public, unauthenticated GET /axis-scores (prod, 2026-12-24 ~23:20Z):

  BUG 1: ?cursor=garbage -> 500 Internal Server Error. The client-supplied cursor was
         decoded inline (base64 -> json -> ['scored_at'] -> fromisoformat) with no guard,
         so a non-base64 value, base64 of a non-object, a missing key or a bad timestamp
         each raised inside the handler. Measured on prod: cursor=garbage 500 (0.06s),
         cursor=eyJ4IjoxfQ (base64 of {"x":1}) 500 (0.13s).
  BUG 2: ?min_p_top=nan -> 200 after 17.8s with rows=[] total=0. The float parser
         accepts nan/inf, and `p_top >= NaN` scans the table twice (page + count) for
         an answer that is always empty. p_top is a probability: bound it to [0, 1].

Hermetic (in-memory SQLite, no network, no `from app import app`): mounts the LIVE
router from axis_scores_query_api on a bare FastAPI app with get_session overridden,
so Query validation (the BUG 2 fix) is exercised through the real request path.

POLES:
  POLE B1 (RED on main): every malformed cursor shape -> 400, never 500.
  POLE B2 (RED on main): min_p_top/max_p_top of nan, inf, -inf, 1.5, -0.1 -> 422.
  POLE B3 (RED on main): a page ending on a NULL-scored_at row mints a scored_at=None
          cursor; walking it must reach every row once (was `scored_at < None` -> 500).
  POLE A  (control, GREEN on both): a real next_cursor minted by page 1 still walks to
          page 2 with no overlap and no gap; in-range min_p_top/max_p_top filter rows
          exactly.

FAIL CONTROL: Pole A asserts the exact rows returned, so a fix that "passed" by
rejecting every cursor or every p_top filter fails here.
"""
from __future__ import annotations

import base64
import json
from datetime import datetime, timedelta

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import get_session
from app.models import McpLlmAxisScore, McpServerRegistry
import axis_scores_query_api


def _client(rows, null_scored_ids=()):
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False},
                        poolclass=StaticPool)
    McpLlmAxisScore.__table__.create(eng)
    McpServerRegistry.__table__.create(eng)  # shown_scores reads it
    Session = sessionmaker(bind=eng, autoflush=False, autocommit=False)
    db = Session()
    for r in rows:
        db.add(r)
    db.commit()
    if null_scored_ids:
        # scored_at has a server_default (now()), so a None on insert is stamped; NULL it
        # explicitly, as a real NULL-scored_at row on prod is.
        db.query(McpLlmAxisScore).filter(McpLlmAxisScore.id.in_(list(null_scored_ids))) \
            .update({McpLlmAxisScore.scored_at: None}, synchronize_session=False)
        db.commit()
        n = db.query(McpLlmAxisScore).filter(McpLlmAxisScore.scored_at.is_(None)).count()
        assert n == len(null_scored_ids), f"harness: {n} NULL rows, wanted {len(null_scored_ids)}"
    app = FastAPI()
    app.include_router(axis_scores_query_api.router)
    app.dependency_overrides[get_session] = lambda: db
    return TestClient(app, raise_server_exceptions=False)


def _row(i, scored_at, p_top=0.9):
    return McpLlmAxisScore(id=i, server_id=f"s{i:03d}", axis_name="overall_risk",
                           label="High", label_index=3, p_top=p_top, escalated=True,
                           model_version="v3.4", scored_at=scored_at)


def _b64(obj) -> str:
    return base64.b64encode(json.dumps(obj).encode("utf-8")).decode("ascii")


BASE = datetime(2026, 12, 1, 0, 0, 0)

BAD_CURSORS = [
    "garbage",                                   # not base64 (prod 500)
    _b64({"x": 1}),                              # object, missing keys (prod 500)
    _b64([1, 2]),                                # not an object
    _b64("str"),                                 # not an object
    _b64({"scored_at": "not-a-date", "server_id": "s001"}),
    _b64({"scored_at": 12345, "server_id": "s001"}),
    _b64({"scored_at": "2026-12-01T00:00:00", "server_id": 7}),
    _b64({"scored_at": "2026-12-01T00:00:00"}),  # missing server_id
    base64.b64encode(b"\xff\xfe\xfd").decode(),  # base64 of invalid utf-8
    "%%%%",
    # Argon QA-20261224T230900Z-2144 escapes (each a 500 on the first fix):
    base64.b64encode(("[" * 2000 + "]" * 2000).encode()).decode(),   # deep JSON
    base64.b64encode(b'{"scored_at":null,"server_id":"\\ud800"}').decode(),  # surrogate
    base64.b64encode(b'{"scored_at":null,"server_id":"a\\u0000b"}').decode(),  # NUL (PG)
    base64.b64encode(("{\"a\":" * 300 + "1" + "}" * 300).encode()).decode(),  # deep, under cap
    "A" * 5000,                                  # oversized
]


def pole_b1_bad_cursor_is_400():
    c = _client([_row(i, BASE + timedelta(minutes=i)) for i in range(1, 6)])
    bad = []
    for cur in BAD_CURSORS:
        r = c.get("/axis-scores", params={"cursor": cur})
        if r.status_code != 400:
            bad.append((cur, r.status_code))
    assert not bad, f"malformed cursors not answered 400: {bad}"


def pole_b2_p_top_out_of_range_is_422():
    c = _client([_row(i, BASE + timedelta(minutes=i)) for i in range(1, 6)])
    bad = []
    for name in ("min_p_top", "max_p_top"):
        for v in ("nan", "NaN", "inf", "-inf", "1.5", "-0.1"):
            r = c.get("/axis-scores", params={name: v})
            if r.status_code != 422:
                bad.append((name, v, r.status_code))
    assert not bad, f"out-of-range p_top not rejected 422: {bad}"


def pole_a_controls():
    rows = [_row(i, BASE + timedelta(minutes=i), p_top=i / 100.0) for i in range(1, 8)]
    c = _client(rows)
    # real cursor walk: limit 3 over 7 rows -> 3 + 3 + 1, no overlap, no gap
    seen, cur, pages = [], None, 0
    while True:
        params = {"limit": 3}
        if cur:
            params["cursor"] = cur
        r = c.get("/axis-scores", params=params)
        assert r.status_code == 200, (r.status_code, r.text)
        body = r.json()
        seen += [x["server_id"] for x in body["rows"]]
        pages += 1
        cur = body["next_cursor"]
        if not cur:
            break
        assert pages < 10
    want = [f"s{i:03d}" for i in range(7, 0, -1)]  # newest scored_at first
    assert seen == want, f"cursor walk {seen} != {want}"
    # in-range p_top bounds filter exactly
    r = c.get("/axis-scores", params={"min_p_top": 0.03, "max_p_top": 0.05})
    assert r.status_code == 200, r.text
    assert sorted(x["server_id"] for x in r.json()["rows"]) == ["s003", "s004", "s005"]
    assert r.json()["total"] == 3
    r = c.get("/axis-scores", params={"min_p_top": 0, "max_p_top": 1})
    assert r.status_code == 200 and r.json()["total"] == 7



def pole_b3_null_scored_at_cursor_walk():
    # next_cursor mints scored_at=None when a page ends on a NULL-scored_at row (they sort
    # first under DESC NULLS FIRST). Feeding that cursor back was `scored_at < None` -> 500.
    rows = [_row(i, BASE + timedelta(minutes=i)) for i in range(1, 8)]
    c = _client(rows, null_scored_ids=(1, 2, 3))
    seen, cur, pages = [], None, 0
    while True:
        params = {"limit": 2}
        if cur:
            params["cursor"] = cur
        r = c.get("/axis-scores", params=params)
        assert r.status_code == 200, (pages, r.status_code, r.text[:200])
        body = r.json()
        seen += [x["server_id"] for x in body["rows"]]
        pages += 1
        cur = body["next_cursor"]
        if not cur:
            break
        assert pages < 10
    want = ["s001", "s002", "s003", "s007", "s006", "s005", "s004"]
    assert seen == want, f"NULL-first cursor walk {seen} != {want}"


def test_pole_b1_bad_cursor_is_400():
    pole_b1_bad_cursor_is_400()


def test_pole_b2_p_top_out_of_range_is_422():
    pole_b2_p_top_out_of_range_is_422()


def test_pole_b3_null_scored_at_cursor_walk():
    pole_b3_null_scored_at_cursor_walk()


def test_pole_a_controls():
    pole_a_controls()


if __name__ == "__main__":
    fails = 0
    for fn in (pole_b1_bad_cursor_is_400, pole_b2_p_top_out_of_range_is_422,
               pole_b3_null_scored_at_cursor_walk, pole_a_controls):
        try:
            fn()
            print("PASS", fn.__name__)
        except AssertionError as e:
            fails += 1
            print("FAIL", fn.__name__, str(e)[:300])
    raise SystemExit(1 if fails else 0)
