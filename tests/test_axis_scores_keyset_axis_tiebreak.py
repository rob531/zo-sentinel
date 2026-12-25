"""Two-pole test: /axis-scores keyset must not skip a server's remaining axes (r11-143).

One scoring batch stamps every axis of a server with the same scored_at, so the old
keyset (scored_at DESC, server_id ASC) was NOT unique. A page that ended mid-server
anchored the cursor on (ts, server_id) and the next page asked for `server_id > s`,
skipping that server's other axes. On prod (2026-12-24), walking ?limit=3 lost 113 of
201 rows. The fix adds the primary key `id` as the final ORDER BY column and cursor key.

Invariants:
  * walking next_cursor at any page size visits every row exactly once;
  * a cursor minted before `id` existed (no 'id' key) is still accepted (200);
  * a malformed `id` is a 400, never a 500.
"""
import base64
import json
from datetime import datetime

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, update
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import get_session
from app.models import Base, McpLlmAxisScore

import axis_scores_query_api

_AXES = ["overall_risk", "auth_strength", "exploit_surface", "data_sensitivity",
         "capability_breadth", "supply_chain", "operator_trust"]
_TS1 = datetime(2026, 12, 24, 22, 5, 37, 452790)
_TS2 = datetime(2026, 12, 23, 10, 0, 0)
# (server_id, scored_at or None) groups; every group carries all 7 axes.
_GROUPS = [("s_null_a", None), ("s_null_b", None),
           ("s_b", _TS1), ("s_a", _TS1), ("s_c", _TS2)]


def _mk_client():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False},
                           poolclass=StaticPool)
    Base.metadata.create_all(engine)
    db = sessionmaker(bind=engine)()
    i = 0
    null_ids = []
    # Interleave inserts so id order != (server_id, axis) order.
    for axis in reversed(_AXES):
        for sid, ts in reversed(_GROUPS):
            i += 1
            db.add(McpLlmAxisScore(id=i, server_id=sid, axis_name=axis, model_version="v3",
                                   label="X", label_index=1, p_top=0.5, p_critical=None,
                                   p_danger=None, escalated=None,
                                   scored_at=ts or datetime(2000, 1, 1)))
            if ts is None:
                null_ids.append(i)
    db.commit()
    # scored_at has server_default now(): a NULL needs an explicit UPDATE.
    db.execute(update(McpLlmAxisScore).where(McpLlmAxisScore.id.in_(null_ids))
               .values(scored_at=None))
    db.commit()
    app = FastAPI()
    app.include_router(axis_scores_query_api.router)
    app.dependency_overrides[get_session] = lambda: db
    return TestClient(app)


@pytest.fixture
def client():
    return _mk_client()


def _walk(client, limit):
    seen, cursor = [], None
    for _ in range(200):
        params = {"limit": limit}
        if cursor:
            params["cursor"] = cursor
        r = client.get("/axis-scores", params=params)
        assert r.status_code == 200, r.text
        body = r.json()
        seen.extend((row["server_id"], row["axis_name"]) for row in body["rows"])
        cursor = body["next_cursor"]
        if cursor is None:
            return seen
    pytest.fail("runaway next_cursor")


@pytest.mark.parametrize("limit", [1, 2, 3, 5, 6, 7, 8, 13])
def test_walk_visits_every_axis_once(client, limit):
    seen = _walk(client, limit)
    expected = {(sid, ax) for sid, _ in _GROUPS for ax in _AXES}
    assert len(seen) == len(set(seen)), f"limit={limit}: duplicate rows {seen}"
    assert set(seen) == expected, (
        f"limit={limit}: {len(expected - set(seen))} of {len(expected)} rows skipped: "
        f"{sorted(expected - set(seen))[:8]}")


def test_walk_order_is_server_grouped(client):
    seen = _walk(client, 4)
    sids = [s for s, _ in seen]
    assert sids == (["s_null_a"] * 7 + ["s_null_b"] * 7 + ["s_a"] * 7
                    + ["s_b"] * 7 + ["s_c"] * 7)


def _b64(obj):
    return base64.b64encode(json.dumps(obj).encode()).decode()


def test_legacy_cursor_without_id_still_accepted(client):
    r = client.get("/axis-scores", params={
        "limit": 2, "cursor": _b64({"scored_at": _TS1.isoformat(), "server_id": "s_a"})})
    assert r.status_code == 200, r.text
    # Old predicate: same ts and server_id > 's_a' -> s_b's axes, then s_c.
    assert {row["server_id"] for row in r.json()["rows"]} <= {"s_b", "s_c"}


@pytest.mark.parametrize("bad_id", [True, "7", 1.5, 2 ** 63, -(2 ** 63) - 1, [1], {"a": 1}])
def test_malformed_id_is_400(client, bad_id):
    r = client.get("/axis-scores", params={"cursor": _b64(
        {"scored_at": _TS1.isoformat(), "server_id": "s_a", "id": bad_id})})
    assert r.status_code == 400, (bad_id, r.status_code, r.text)


def test_null_id_is_legacy_not_error(client):
    r = client.get("/axis-scores", params={"cursor": _b64(
        {"scored_at": None, "server_id": "s_null_a", "id": None})})
    assert r.status_code == 200, r.text
