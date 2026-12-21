"""The /disclaimer "Acknowledge & Enter" button lands on a page that exists (r11-13).

consent_gate.html sent visitors to /dashboard, a path no route serves, so every
acknowledgement ended on a 404. /disclaimer is now in sitemaps/pages.xml, so
search visitors reach that button. Its target must answer 200 with HTML.
"""
from __future__ import annotations

import re

import pytest

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402

from app.main import app  # noqa: E402

_HREF = re.compile(r'window\.location\.href\s*=\s*"([^"]+)"')


def test_disclaimer_enter_target_is_served():
    c = TestClient(app)
    page = c.get("/disclaimer")
    assert page.status_code == 200
    targets = _HREF.findall(page.text)
    # Degenerate guard: no redirect found would make the check below vacuous.
    assert len(targets) == 1, f"expected exactly 1 enter target, got {targets}"
    target = targets[0]
    assert target.startswith("/") and not target.startswith("//"), f"not a same-origin path: {target!r}"
    r = c.get(target, follow_redirects=False)
    assert r.status_code == 200, f"enter target {target!r} answered {r.status_code}"
    assert "text/html" in r.headers.get("content-type", ""), target
