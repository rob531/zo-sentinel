"""Public paging params are bounded before they reach Postgres (r11-95).

A negative LIMIT/OFFSET, or one past int64, went to Postgres raw and came back
as a 500 on public routes. Measured on prod 2026-12-23:
/servers?limit=-1, /servers/{id}/disputes?limit=-1 / offset=-1 / limit=2**63,
/servers/{id}/scoring-timeline?offset=2**63, /servers/ranked-by-risk?offset=2**63
all 500. The observable pole: each bad value is answered 422 before the
handler (and its DB session) runs. The census pole: every mounted GET param
named limit/offset/page/page_size declares both bounds, or its handler is on
the short list that clamps it in code.
"""
import pytest

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402

import app.main as _m  # noqa: E402

c = TestClient(_m.app, raise_server_exceptions=False)
BIG = str(2**63)

BAD = [
    "/servers?limit=-1",
    "/servers?limit=0",
    "/servers/zz-test/disputes?limit=-1",
    "/servers/zz-test/disputes?offset=-1",
    f"/servers/zz-test/disputes?limit={BIG}",
    f"/servers/zz-test/disputes?offset={BIG}",
    f"/servers/zz-test/scoring-timeline?offset={BIG}",
    f"/servers/ranked-by-risk?offset={BIG}",
]
# Authed routes (/servers/verdicts, /search/*, /api/perspectives/*) answer 401
# before query validation; the census test below holds their bounds.


@pytest.mark.parametrize("url", BAD)
def test_bad_paging_value_is_422(url):
    r = c.get(url)
    assert r.status_code == 422, (url, r.status_code, r.text[:200])


def test_in_bounds_value_still_validates():
    # A largest-allowed offset passes validation: whatever the route answers
    # next (DB, auth), it is not the paging 422.
    r = c.get(f"/servers/zz-test/disputes?limit=500&offset={2**31 - 1}")
    assert r.status_code != 422


PAGING = {"limit", "offset", "page", "page_size"}
# Handlers that clamp the value in code (read r11-95): min/max before SQL.
CLAMPED_IN_CODE = {
    "/api/probes/axes/attribution": "400 unless 1 <= limit <= 500",
    "/reports/axis-score-variance": "python slice of a fetched list, never SQL",
    "/api/admin/decide/shadow": "slice of a capped record list",
    "/servers/search": "max(1, min(limit, MAX_LIMIT))",
    "/api/servers": "limit and offset clamped, offset <= MAX_OFFSET",
    "/api/top": "max(1, min(limit, 100))",
    "/api/admin/submissions": "max(1, min(limit, 500))",
    "/api/export/portfolio.csv": "max(1, min(limit, 1000))",
}


def _bounds(field_info):
    names = {type(m).__name__ for m in getattr(field_info, "metadata", [])}
    return ("Ge" in names or "Gt" in names), ("Le" in names or "Lt" in names)


def test_every_mounted_paging_param_is_bounded():
    unbounded = []
    for r in _m.app.routes:
        d = getattr(r, "dependant", None)
        if d is None or "GET" not in getattr(r, "methods", ()):
            continue
        if r.path in CLAMPED_IN_CODE:
            continue
        for p in d.query_params:
            if p.name in PAGING:
                lo, hi = _bounds(p.field_info)
                if not (lo and hi):
                    unbounded.append(f"{r.path}?{p.name}")
    assert unbounded == [], unbounded


def test_clamped_list_names_only_live_routes():
    live = {getattr(r, "path", None) for r in _m.app.routes}
    assert set(CLAMPED_IN_CODE) <= live, set(CLAMPED_IN_CODE) - live
