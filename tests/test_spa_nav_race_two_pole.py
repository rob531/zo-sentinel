"""r11-330: the /app SPA let a slow view from a page the user already left paint over the current page.

render() started each view and never told the old one it was stale. viewDashboard awaits
/api/dashboard/summary and then /api/top; viewReports awaits only the summary. Click Reports
before /api/top answers and Reports paints first, then Dashboard overwrites #view under the
'Reports & audit exports' title and the 'Export Portfolio CSV' button disappears. Its catch had
the same reach (a stale error replaced the live page), and a slow verdict renamed the title.

Fix: render() bumps navSeq (and exSeq); every async view keeps the seq it started under and
returns, without touching the DOM, after any await (try or catch) once a newer navigation began.

These tests run the page's own <script> under node with a stub DOM and a hand-driven fetch.
Pole B (origin/main): the race scenarios are RED. Pole A (fix): all GREEN; controls GREEN on both.
"""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
HTML = ROOT / "app" / "static" / "app.html"
HARNESS = Path(__file__).with_name("spa_nav_harness.js")
needs_node = pytest.mark.skipif(not shutil.which("node"), reason="node runs the page's own code")


def _run(scenario):
    out = subprocess.run([shutil.which("node"), str(HARNESS), str(HTML), scenario], text=True,
                         capture_output=True, timeout=60, check=True).stdout
    r = json.loads(out)
    assert r["error"] is None, r["error"]
    return r


@needs_node
def test_stale_dashboard_does_not_overwrite_reports():
    r = _run("dashboard_top_after_reports")
    assert r["title"] == "Reports & audit exports"
    assert "Export Portfolio CSV" in r["view"]
    assert "STALE_DASHBOARD_ROW" not in r["view"] and "Critical-risk servers" not in r["view"]


@needs_node
def test_stale_dashboard_error_does_not_replace_reports():
    r = _run("dashboard_error_after_reports")
    assert "Export Portfolio CSV" in r["view"] and "STALE_DASH_ERROR" not in r["view"]


@needs_node
def test_stale_verdict_does_not_overwrite_submit():
    r = _run("detail_after_submit")
    assert r["title"] == "Submit a server" and 'id="surl"' in r["view"]
    assert "STALE_VERDICT_NAME" not in r["view"] + r["title"]


@needs_node
def test_newer_load_of_the_same_route_wins():
    r = _run("dashboard_twice")
    assert "NEW_TOP" in r["view"] and "OLD_TOP" not in r["view"]


@needs_node
def test_stale_search_after_leaving_explore_is_dropped_quietly():
    r = _run("explore_after_submit")
    assert 'id="surl"' in r["view"] and "STALE_SEARCH_ROW" not in r["view"]
    assert r["unhandled"] == []


# --- controls: in-order loads with no navigation render exactly as before (GREEN on both poles)
@needs_node
def test_control_dashboard_renders():
    r = _run("dashboard_alone")
    assert r["title"] == "Overview" and "STALE_DASHBOARD_ROW" in r["view"] and "servers scored" in r["view"]


@needs_node
def test_control_reports_renders():
    r = _run("reports_alone")
    assert r["title"] == "Reports & audit exports" and "Export Portfolio CSV" in r["view"]


@needs_node
def test_control_explore_search_renders():
    r = _run("explore_alone")
    assert r["title"] == "Explore the registry" and "FRESH_SEARCH_ROW" in r["results"]
