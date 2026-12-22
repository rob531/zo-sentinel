"""The /disclaimer acknowledgement is honoured by the pages that ask for it (r11-19).

consent_gate.html (served at /disclaimer) set only zo_consent_v1, a cookie no page
reads. Its "Acknowledge & Enter" button sends the visitor to /, whose gate checks
consent_ack, so the visitor was asked to acknowledge again, and again on every
/s/ server page. The cookie the disclaimer writes must be one those readers check.
"""
from __future__ import annotations

import pathlib
import re

import pytest

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402

from app.main import app  # noqa: E402

ROOT = pathlib.Path(__file__).resolve().parents[1]

# Writers: document.cookie = "name=1; ...; path=/; ..."  (either quote style). The
# cookie must be site-wide: without path=/ it would be scoped to /disclaimer and the
# / gate and /s/ notice could not see it.
_WRITE = re.compile(
    r"""document\.cookie\s*=\s*["']\s*([A-Za-z0-9_]+)=1;[^"']*?\bpath=/(?=[;\s"'])""",
    re.IGNORECASE,
)
_LINE_COMMENT = re.compile(r"^\s*//.*$", re.MULTILINE)
_BLOCK_COMMENT = re.compile(r"/\*.*?\*/", re.DOTALL)


def _code(text: str) -> str:
    """Drop JS comments so a commented-out cookie write cannot satisfy the test."""
    return _LINE_COMMENT.sub("", _BLOCK_COMMENT.sub("", text))
# Readers: /(^|;\s*)name=1/.test(document.cookie)  (the \s may be escaped in Python source)
_READ = re.compile(r"""\(\^\|;\\{1,2}s\*\)([A-Za-z0-9_]+)=1/\.test\(document\.cookie\)""")


def _written_by_disclaimer(c: TestClient) -> set[str]:
    page = c.get("/disclaimer")
    assert page.status_code == 200
    return set(_WRITE.findall(_code(page.text)))


def test_disclaimer_writes_the_cookie_the_landing_gate_reads():
    c = TestClient(app)
    written = _written_by_disclaimer(c)
    landing = c.get("/")
    assert landing.status_code == 200
    read = set(_READ.findall(landing.text))
    # Degenerate guards: an empty set on either side would make the check vacuous.
    assert written, "no consent cookie write found on /disclaimer"
    assert read, "no consent cookie read found on /"
    assert read <= written, f"/ reads {sorted(read)}, /disclaimer writes only {sorted(written)}"


def test_disclaimer_writes_the_cookie_the_server_page_notice_reads():
    c = TestClient(app)
    written = _written_by_disclaimer(c)
    src = (ROOT / "app" / "public_pages.py").read_text(encoding="utf-8")
    read = set(_READ.findall(src))
    assert written, "no consent cookie write found on /disclaimer"
    assert read, "no consent cookie read found in the /s/ page notice"
    assert read <= written, f"/s/ notice reads {sorted(read)}, /disclaimer writes only {sorted(written)}"
