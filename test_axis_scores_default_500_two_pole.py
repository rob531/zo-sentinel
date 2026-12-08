"""test_axis_scores_default_500_two_pole.py -- regression guard for the live
GET /axis-scores 500 (both prod hosts returned a fast ~0.15s 500 on 2026-12-07).

Hermetic (in-memory SQLite, no network, no `from app import app`), same style as
test_serving_allowlist_two_pole.py. Exercises the LIVE mounted handler
axis_scores_query_api.get_axis_scores directly with the exact params a no-query-string
GET /axis-scores resolves to.

TWO independent defects on the default (no-param) path, both now fixed by the same
guarded-isoformat idiom the sibling handlers already use:

  BUG 1 (PRIMARY, fired on EVERY prod request): next_cursor was built by putting the raw
         datetime last_result.scored_at into json.dumps -> TypeError: datetime not JSON
         serializable. next_cursor is built whenever matching rows > limit, which on prod
         (millions of axis-score rows) is always -> deterministic 500.
  BUG 2 (SECONDARY): the row's scored_at.isoformat() was unguarded while scored_at is
         nullable; in Postgres ORDER BY scored_at DESC is NULLS FIRST so a NULL row sits at
         the top of the default page -> AttributeError on None.isoformat() -> 500.

POLES:
  POLE B1 (RED pre-fix): > limit rows present -> next_cursor must build without raising,
          and must base64/json round-trip to a dict.
  POLE B2 (RED pre-fix): a NULL-scored_at row inside the page -> handler returns 200-shape
          with that row's scored_at == None, no crash.
  POLE A  (control): a small all-non-null set returns cleanly with no next_cursor.

FAIL CONTROL: each pole asserts a concrete post-condition (cursor decodes; null row
present with scored_at None; control returns the exact rows) so a handler that still
raised, or that silently dropped rows, fails -- the test is discriminating, not a
tautology.
"""
from __future__ import annotations

import asyncio
import base64
import json
from datetime import datetime, timedelta

from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.models import McpLlmAxisScore
from axis_scores_query_api import get_axis_scores

# What FastAPI resolves a no-query-string GET /axis-scores to (Query(...) defaults).
_DEFAULTS = dict(server_id=None, axis_name=None, min_p_top=None, max_p_top=None,
                 escalated=None, cursor=None)


def _db():
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False},
                        poolclass=StaticPool)
    McpLlmAxisScore.__table__.create(eng)
    return sessionmaker(bind=eng, autoflush=False, autocommit=False)()


def _row(i, scored_at):
    return McpLlmAxisScore(id=i, server_id=f"s{i:03d}", axis_name="overall_risk",
                           label="High", label_index=3, p_top=0.9, escalated=True,
                           model_version="v3.4", scored_at=scored_at)


def _call(db, limit):
    return asyncio.new_event_loop().run_until_complete(
        get_axis_scores(limit=limit, db=db, **_DEFAULTS))


def _pole_b1_cursor_over_limit():
    db = _db()
    base = datetime(2026, 12, 1, 0, 0, 0)
    for i in range(1, 56):  # 55 rows > limit 50 -> next_cursor is built (BUG 1 path)
        db.add(_row(i, base + timedelta(minutes=i)))
    db.commit()
    resp = _call(db, limit=50)
    assert len(resp.rows) == 50, f"expected 50 rows, got {len(resp.rows)}"
    assert resp.total == 55, f"expected total 55, got {resp.total}"
    assert resp.next_cursor, "next_cursor must be built when rows > limit"
    decoded = json.loads(base64.b64decode(resp.next_cursor).decode("utf-8"))
    assert set(decoded) == {"scored_at", "server_id"}, f"bad cursor shape: {decoded}"
    assert isinstance(decoded["scored_at"], str), \
        f"cursor scored_at must be a JSON string (ISO), got {type(decoded['scored_at'])}"
    db.close()
    return "cursor built + round-trips as ISO string"


def _pole_b2_null_scored_at():
    db = _db()
    db.add(_row(1, datetime(2026, 12, 1, 0, 0, 0)))
    db.add(_row(2, datetime(2026, 12, 1, 0, 1, 0)))
    db.commit()
    # Force a genuine NULL (server_default=func.now() replaces an explicit None on insert).
    db.execute(text("UPDATE mcp_llm_axis_scores SET scored_at = NULL WHERE id = 2"))
    db.commit()
    db.expire_all()
    resp = _call(db, limit=50)
    assert len(resp.rows) == 2, f"null row must not be dropped, got {len(resp.rows)}"
    by_sid = {r.server_id: r.scored_at for r in resp.rows}
    assert by_sid["s002"] is None, f"null-scored_at row must serialize None, got {by_sid}"
    assert by_sid["s001"] is not None, "non-null row must keep its timestamp"
    db.close()
    return "null-scored_at row served as None, not a crash"


def _pole_a_control():
    db = _db()
    base = datetime(2026, 12, 1, 0, 0, 0)
    for i in range(1, 4):  # 3 rows < limit -> no next_cursor
        db.add(_row(i, base + timedelta(minutes=i)))
    db.commit()
    resp = _call(db, limit=50)
    assert len(resp.rows) == 3 and resp.total == 3, f"control shape wrong: {resp}"
    assert resp.next_cursor is None, "no cursor expected under limit"
    assert all(isinstance(r.scored_at, str) for r in resp.rows), "non-null -> ISO string"
    db.close()
    return "control OK, 3 rows, no cursor"


def main() -> None:
    print("POLE B1 (>limit cursor):", _pole_b1_cursor_over_limit())
    print("POLE B2 (null scored_at):", _pole_b2_null_scored_at())
    print("POLE A  (control):       ", _pole_a_control())
    print("PASS")


if __name__ == "__main__":
    main()
