"""Every indexable static page carries its own social card (r11-04).

Only / declared Open Graph / Twitter tags. /scan, /dispute and /roadmap had
none, so a link to them pasted into Slack, LinkedIn, X or Discord rendered as a
bare URL with no title, description or image. Each STATIC_PAGES path must
declare exactly one of each core tag; og:url must equal the page's own
canonical (never another page's), and og:image must be an absolute https URL on
our origin that the app actually serves.
"""
from __future__ import annotations

import re

import pytest

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402

from app.main import app  # noqa: E402
from app.public_pages import STATIC_PAGES  # noqa: E402

ORIGIN = "https://ai-assaymark.ai"
_REQUIRED = (
    ("property", "og:type"),
    ("property", "og:site_name"),
    ("property", "og:title"),
    ("property", "og:description"),
    ("property", "og:url"),
    ("property", "og:image"),
    ("property", "og:image:width"),
    ("property", "og:image:height"),
    ("property", "og:image:alt"),
    ("name", "twitter:card"),
    ("name", "twitter:title"),
    ("name", "twitter:description"),
    ("name", "twitter:image"),
    ("name", "twitter:image:alt"),
)


def _uncommented(html: str) -> str:
    # A tag inside <!-- --> is not a tag a crawler reads; never let it satisfy the card.
    return re.sub(r"<!--.*?-->", "", html, flags=re.S)


def _meta(html: str, attr: str, key: str) -> list:
    html = _uncommented(html)
    pat = re.compile(
        r'<meta\s+' + attr + r'="' + re.escape(key) + r'"\s+content="([^"]*)"\s*/?>',
        re.IGNORECASE,
    )
    return pat.findall(html)


# Lookup pages: out of the sitemap by design (public_pages.STATIC_PAGES), but a link to them is
# still pasted into chat apps, so they carry the same card and a self-canonical (r11-20).
SHARE_PAGES = ("/perspectives", "/threat-intel", "/ask")


@pytest.mark.parametrize("path", STATIC_PAGES + SHARE_PAGES)
def test_static_page_has_complete_social_card(path):
    client = TestClient(app)
    resp = client.get(path)
    assert resp.status_code == 200
    html = resp.text
    for attr, key in _REQUIRED:
        found = _meta(html, attr, key)
        assert len(found) == 1, f"{path}: expected exactly 1 {key}, got {found}"
        assert found[0].strip(), f"{path}: {key} is empty"

    assert _meta(html, "property", "og:url")[0] == ORIGIN + path, f"{path}: og:url is not this page's canonical"
    assert _meta(html, "name", "twitter:card")[0] == "summary_large_image"

    for attr, key in (("property", "og:image"), ("name", "twitter:image")):
        img = _meta(html, attr, key)[0]
        assert img.startswith(ORIGIN + "/"), f"{path}: {key} {img!r} is not on our https origin"
        served = client.get(img[len(ORIGIN):])
        assert served.status_code == 200, f"{path}: {key} {img!r} -> {served.status_code}"
        assert served.headers.get("content-type", "").startswith("image/"), f"{path}: {key} not served as an image"


def test_static_pages_list_is_not_empty():
    # Degenerate guard: an emptied STATIC_PAGES would make the parametrized test vacuous.
    assert {"/", "/roadmap", "/scan", "/dispute", "/disclaimer"} <= set(STATIC_PAGES)


@pytest.mark.parametrize("path", SHARE_PAGES)
def test_share_page_canonical_is_itself(path):
    resp = TestClient(app).get(path)
    assert resp.status_code == 200
    canon = re.findall(r'<link\s+rel="canonical"\s+href="([^"]*)"\s*/?>', _uncommented(resp.text), re.IGNORECASE)
    assert canon == [ORIGIN + path], f"{path}: canonical {canon!r} is not exactly this page"


def test_share_pages_stay_out_of_the_sitemap():
    # The card is for sharing, not indexing: the lookup forms stay out of STATIC_PAGES/pages.xml.
    assert not set(SHARE_PAGES) & set(STATIC_PAGES)
