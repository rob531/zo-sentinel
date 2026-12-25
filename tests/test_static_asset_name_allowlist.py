"""r11-160: /static/media/{filename} and /static/brand/{filename} answered an
unauthenticated 500 for any name over 255 bytes. The handler stat()ed the raw,
untrusted name; on Linux (prod) that raises OSError(ENAMETOOLONG), which
pathlib.Path.is_file() re-raises instead of returning False.

These tests replay the Linux errno on any host by patching Path.stat, so they
are RED on the old handler and GREEN on the allowlist one, Windows included.
"""
from __future__ import annotations

import errno
import pathlib

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.routers import media_assets

_real_stat = pathlib.Path.stat


def _linux_stat(self, *a, **kw):
    if len(self.name.encode("utf-8")) > 255:
        raise OSError(errno.ENAMETOOLONG, "File name too long", str(self))
    return _real_stat(self, *a, **kw)


@pytest.fixture()
def client(monkeypatch):
    monkeypatch.setattr(pathlib.Path, "stat", _linux_stat)
    app = FastAPI()
    app.include_router(media_assets.router)
    return TestClient(app, raise_server_exceptions=False)


LONG = "a" * 300


@pytest.mark.parametrize("route", ["/static/media/", "/static/brand/"])
@pytest.mark.parametrize(
    "name",
    [LONG, LONG + ".png", LONG + ".svg", "a" * 256, "%00", "..", "x.png", "favicon.SVG.bak", ""],
)
def test_unknown_names_are_404_never_500(client, route, name):
    r = client.get(route + name)
    assert r.status_code == 404, (route, name[:20], r.status_code)


def test_shipped_assets_still_served(client):
    r = client.get("/static/media/mcprisky_200k_robot_still.png")
    assert r.status_code == 200 and r.headers["content-type"] == "image/png"
    r = client.get("/static/brand/favicon.svg")
    assert r.status_code == 200 and r.headers["content-type"].startswith("image/svg+xml")
    assert client.get("/favicon.svg").status_code == 200


def test_wrong_suffix_for_route_is_404(client):
    # a shipped brand svg is not a media asset, and a shipped png is not a brand asset
    assert client.get("/static/media/favicon.svg").status_code == 404
    assert client.get("/static/brand/mcprisky_200k_robot_still.png").status_code == 404


def test_traversal_never_reaches_filesystem(client, monkeypatch):
    seen = []

    def spy(self, *a, **kw):
        seen.append(self.name)
        return _linux_stat(self, *a, **kw)

    monkeypatch.setattr(pathlib.Path, "stat", spy)
    for name in ("..%2f..%2fmain.py", "%2e%2e%2fmain.py", LONG):
        assert client.get("/static/media/" + name).status_code == 404
    shipped = {p.name for d in (media_assets._MEDIA, media_assets._BRAND) for p in d.iterdir()}
    assert set(seen) <= shipped, sorted(set(seen) - shipped)
