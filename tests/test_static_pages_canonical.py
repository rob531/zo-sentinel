"""Every indexable static page names its own canonical URL (r11-02).

The sitemap (sitemaps/pages.xml, STATIC_PAGES) lists /, /roadmap, /scan and
/dispute. Only / carried <link rel="canonical">; the other three did not, so a
crawler reaching them via ?utm=... or a trailing-slash variant had no signal
for which URL is the real one. Each page must declare exactly one canonical,
and it must equal the URL the sitemap lists for it.
"""
from __future__ import annotations

import re

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.public_pages import STATIC_PAGES

ORIGIN = "https://ai-assaymark.ai"
_CANON = re.compile(r'<link\s+rel="canonical"\s+href="([^"]+)"\s*/?>', re.IGNORECASE)


@pytest.mark.parametrize("path", STATIC_PAGES)
def test_static_page_has_one_canonical_matching_sitemap(path):
    resp = TestClient(app).get(path)
    assert resp.status_code == 200
    found = _CANON.findall(resp.text)
    assert len(found) == 1, f"{path}: expected exactly 1 canonical link, got {found}"
    assert found[0] == ORIGIN + path, f"{path}: canonical {found[0]!r} != sitemap loc"


def test_static_pages_list_is_not_empty():
    # Degenerate guard: an emptied STATIC_PAGES would make the parametrized test vacuous.
    assert {"/", "/roadmap", "/scan", "/dispute"} <= set(STATIC_PAGES)
