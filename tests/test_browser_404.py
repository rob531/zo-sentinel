"""r10-89: browsers get an HTML 404 page on unmatched routes; every API contract keeps JSON."""
import pytest

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402

from app.main import app  # noqa: E402

BROWSER = {"accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8"}
c = TestClient(app)


def test_browser_on_unknown_path_gets_html_404():  # Pole A
    r = c.get("/no-such-page-r10-89", headers=BROWSER, follow_redirects=False)
    assert r.status_code == 404
    assert r.headers["content-type"].startswith("text/html")
    assert "Page not found" in r.text and 'href="/"' in r.text and 'href="/explore"' not in r.text
    assert 'content="noindex"' in r.text and r.headers.get("x-robots-tag") == "noindex"


def test_head_from_browser_matches_get():
    r = c.head("/no-such-page-r10-89", headers=BROWSER)
    assert r.status_code == 404 and r.headers["content-type"].startswith("text/html")
    assert r.content == b""


@pytest.mark.parametrize("headers", [{}, {"accept": "*/*"}, {"accept": "application/json"}])
def test_non_browser_keeps_json_404(headers):  # Pole B: curl/fetch/SDK unchanged
    r = c.get("/no-such-page-r10-89", headers=headers)
    assert r.status_code == 404
    assert r.headers["content-type"].startswith("application/json")
    assert r.json() == {"detail": "Not Found"}


@pytest.mark.parametrize("accept", ["application/json, text/html;q=0",
                                    "application/json;x=text/html", "text/htmlx"])
def test_refused_or_spoofed_html_accept_keeps_json(accept):  # red-team nit 1
    r = c.get("/no-such-page-r10-89", headers={"accept": accept})
    assert r.headers["content-type"].startswith("application/json"), accept


def test_prefix_match_is_by_segment():  # red-team nit 2: /mcpx is not /mcp
    assert c.get("/mcpx", headers=BROWSER).headers["content-type"].startswith("text/html")
    assert c.get("/apix", headers=BROWSER).headers["content-type"].startswith("text/html")


@pytest.mark.parametrize("path", ["/api/no-such-endpoint", "/mcp/nope", "/auth/nope",
                                  "/rbac/nope", "/webhooks/nope", "/static/nope.css",
                                  "/.well-known/nope", "/api", "/mcp", "/probes/nope", "/registry/x/y"])
def test_api_prefixes_keep_json_even_for_browsers(path):
    r = c.get(path, headers=BROWSER)
    assert r.status_code in (404, 405)
    assert not r.headers.get("content-type", "").startswith("text/html"), path
    assert "Page not found" not in r.text, path


def test_route_raised_404_keeps_its_own_body():
    # A matched route that raises 404 itself (endpoint set in scope) is not replaced.
    from fastapi import HTTPException

    @app.get("/__r10_89_probe_raises_404")
    def _probe():
        raise HTTPException(status_code=404, detail="probe-specific")

    try:
        r = c.get("/__r10_89_probe_raises_404", headers=BROWSER)
        assert r.status_code == 404 and r.json() == {"detail": "probe-specific"}
    finally:
        app.router.routes[:] = [rt for rt in app.router.routes
                                if getattr(rt, "path", "") != "/__r10_89_probe_raises_404"]


def test_non_404_errors_untouched():
    r = c.post("/robots.txt", headers=BROWSER)  # GET-only route -> 405, not our page
    assert r.status_code == 405
    assert "Page not found" not in r.text
