"""serving_version_order.py -- flag-gated FIXED ORDER for picking the served model version.

THE HAZARD (2026-12-29, rating judge ruling on zo-fleet-tools PR 1560): among the allowlisted model
versions, the served one is picked by NEWEST scored_at. So a job that re-stamps an OLDER model's
rows moves the shown rating back to that older model with no label changed. The weekly v3.0
rescore did exactly that to 7,050 listings on 2026-12-29: each held a v3.4 or v5 score, got a
fresh v3.0 stamp, and its page fell back to the v3.0 rating.

THE FIX: an explicit, operator-set order of model versions, best first. When it is ON, a listing
is served by the first version in the order that it holds; a timestamp can no longer move a
listing between versions. Versions the order does not name rank after every named one, and among
equal ranks the old rule decides (newest scored_at, then model_version descending).

Same convention as serving_model_allowlist.py:
  * OPT-IN, DEFAULT OFF. Unset / empty SERVING_MODEL_VERSION_ORDER -> None -> every caller keeps
    today's newest-scored_at pick, byte for byte.
  * EXPLICIT. The order is what the operator wrote, comma and/or whitespace separated, best first.
  * It composes with the allowlist: the allowlist says WHICH versions may be served, the order says
    which of them wins.
"""
from __future__ import annotations

import os
from typing import List, Optional

_ENV = "SERVING_MODEL_VERSION_ORDER"


def parse_order(raw: Optional[str]) -> Optional[List[str]]:
    """Best-first list, de-duplicated in order, or None (OFF) when there is nothing in it."""
    if raw is None:
        return None
    out: List[str] = []
    for part in raw.replace(",", " ").split():
        if part not in out:
            out.append(part)
    return out or None


def serving_version_order() -> Optional[List[str]]:
    """The operator-set order (best first), or None = OFF = pick by newest scored_at as before."""
    return parse_order(os.environ.get(_ENV))


def rank_of(model_version: Optional[str], order: Optional[List[str]]) -> int:
    """0 for the best version; len(order) for one the order does not name. 0 when OFF."""
    if not order:
        return 0
    try:
        return order.index(model_version)
    except ValueError:
        return len(order)


def rank_expr(column, order: Optional[List[str]]):
    """SQLAlchemy expression for rank_of(column), or None when OFF (caller adds no ordering)."""
    if not order:
        return None
    from sqlalchemy import case
    return case({v: i for i, v in enumerate(order)}, value=column, else_=len(order))


def rank_sql(column: str, order: Optional[List[str]]) -> tuple:
    """(sql_fragment, params) ranking `column` for a raw psycopg2 query; ("", []) when OFF.
    The fragment ends with a comma so it can be put in front of the existing ORDER BY terms."""
    if not order:
        return "", []
    whens = " ".join("WHEN %s THEN " + str(i) for i in range(len(order)))
    return f"CASE {column} {whens} ELSE {len(order)} END, ", list(order)


if __name__ == "__main__":  # hermetic self-test (no DB, no network)
    os.environ.pop(_ENV, None)
    assert serving_version_order() is None, "unset must be OFF"
    for empty in ("", "  ", ",", " , "):
        os.environ[_ENV] = empty
        assert serving_version_order() is None, f"{empty!r} must be OFF"
    os.environ[_ENV] = "v5, v3.4  v3.0,v5"
    o = serving_version_order()
    assert o == ["v5", "v3.4", "v3.0"], o
    assert [rank_of(v, o) for v in ("v5", "v3.4", "v3.0", "other", None)] == [0, 1, 2, 3, 3]
    assert rank_of("anything", None) == 0
    frag, params = rank_sql("s.model_version", o)
    assert frag == "CASE s.model_version WHEN %s THEN 0 WHEN %s THEN 1 WHEN %s THEN 2 ELSE 3 END, ", frag
    assert params == o and rank_sql("x", None) == ("", [])
    assert rank_expr(None, None) is None
    os.environ.pop(_ENV, None)
    print("serving_version_order self-test: PASS")
