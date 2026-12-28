"""POST /api/funnel reads its body under a hard cap (r11-79).

The route is unauthenticated. Before this fix it took `payload: dict`, so the
framework parsed a body of ANY size into Python objects before the handler
ran: one large POST could take a <1 GB worker to OOM. The pole that proves the
cap is observable without measuring memory: an oversized body that still
carries a whitelisted event name must NOT be counted (it was never parsed).
"""
import pytest

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402

from app import traffic as T  # noqa: E402
import app.main as _m  # noqa: E402

app = _m.app
# getattr: so origin/main (no constant) fails on BEHAVIOUR, not on import.
_FUNNEL_MAX = getattr(_m, "_FUNNEL_MAX", 1024)

# Real beacons come from browsers; one from software that names itself is filed under
# funnel_bot (app/traffic.py), so the client here sends a browser user agent.
c = TestClient(app, headers={"user-agent": "Mozilla/5.0 (Windows NT 10.0) AppleWebKit/537.36 Chrome/120 Safari/537.36"})


def _count():
    return T.COUNTER.snapshot()["funnel"].get("landing_view", 0)


def _body(pad: int) -> bytes:
    return b'{"event":"landing_view","pad":"' + b"x" * pad + b'"}'


def test_small_valid_beacon_still_counts():
    before = _count()
    r = c.post("/api/funnel", content=b'{"event":"landing_view"}',
               headers={"content-type": "application/json"})
    assert r.status_code == 204
    assert _count() == before + 1


def test_body_at_the_cap_counts():
    body = _body(0)
    body = _body(_FUNNEL_MAX - len(body))
    assert len(body) == _FUNNEL_MAX
    before = _count()
    assert c.post("/api/funnel", content=body,
                  headers={"content-type": "application/json"}).status_code == 204
    assert _count() == before + 1


def test_oversized_body_is_not_parsed_or_counted():
    body = _body(_FUNNEL_MAX)  # valid JSON, valid event, one cap over
    before = _count()
    r = c.post("/api/funnel", content=body, headers={"content-type": "application/json"})
    assert r.status_code == 204
    assert _count() == before


def test_oversized_chunked_body_without_content_length_is_not_counted():
    body = _body(4 * _FUNNEL_MAX)

    def gen():
        for i in range(0, len(body), 256):
            yield body[i:i + 256]

    before = _count()
    r = c.post("/api/funnel", content=gen(), headers={"content-type": "application/json"})
    assert r.status_code == 204
    assert _count() == before


def test_lying_small_content_length_is_still_capped_on_the_stream():
    # The header is advisory: the stream cap is the real bound.
    body = _body(4 * _FUNNEL_MAX)
    before = _count()

    def gen():
        yield body

    r = c.post("/api/funnel", content=gen(),
               headers={"content-type": "application/json", "content-length": "10"})
    assert r.status_code in (204, 400)  # transport may refuse a mismatched length
    assert _count() == before


@pytest.mark.parametrize("raw", [
    b"", b"not json", b"[1,2,3]", b'"landing_view"', b"null", b"[" * 1000,  # under the cap, deep enough for RecursionError
    b'{"event":{"nested":"landing_view"}}', b"\xff\xfe\x00",
])
def test_degenerate_bodies_answer_204_and_count_nothing(raw):
    before = _count()
    r = c.post("/api/funnel", content=raw, headers={"content-type": "application/json"})
    assert r.status_code == 204
    assert _count() == before


def test_bad_content_length_header_is_ignored():
    before = _count()
    r = c.post("/api/funnel", content=b'{"event":"landing_view"}',
               headers={"content-type": "application/json", "content-length": "abc"})
    assert r.status_code in (204, 400)
    assert _count() == before
