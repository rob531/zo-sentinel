"""Declared bounds for public paging query params (r11-95).

A negative LIMIT/OFFSET or one past int64 reached Postgres raw and came back as
a 500 on public routes (/servers?limit=-1, /servers/{id}/disputes?offset=-1,
/servers/ranked-by-risk?offset=2**63). These bounds make FastAPI answer 422
before the handler runs. MAX_OFFSET is int32 max: far past any real page and
far below the int64 limit Postgres enforces.
"""

MAX_OFFSET = 2**31 - 1


def max_page(max_page_size: int) -> int:
    """Largest page for which (page - 1) * max_page_size <= MAX_OFFSET."""
    return MAX_OFFSET // max_page_size + 1
