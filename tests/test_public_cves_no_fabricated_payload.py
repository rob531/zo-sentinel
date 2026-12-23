"""r11-99b: GET /servers/{server_id}/cves served fabricated CVEs in prod.

services/active/server_cve_search_consumer/router.py guarded `from .logic import`
with a fallback that returns a hardcoded self-test payload, and no logic.py was
ever shipped, so every integer server_id got the same three "Example
vulnerability" entries (CVE-2023-0001 HIGH ...). The service goes back to
staged behind a _veto.json (shape of #17738).

These checks read the spine registry and the tree, so they do not depend on
CI mounting the spine.
"""
from __future__ import annotations

import json
import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

FAKE_IDS = ("CVE-2023-0001", "CVE-2023-0002", "CVE-2023-0003")


def test_cve_stub_service_not_mounted_and_vetoed():
    from app import _spine_generated

    names = {m["name"] for m in _spine_generated.SPINE_MOUNTS}
    assert "server_cve_search_consumer" not in names
    assert not (ROOT / "services/active/server_cve_search_consumer").exists()
    veto = ROOT / "services/staged/server_cve_search_consumer/_veto.json"
    v = json.loads(veto.read_text(encoding="utf-8"))
    assert v.get("by") and v.get("reason")


_GUARDED_LOGIC = re.compile(r"try:\s*\n\s*from \.logic import")


def test_no_active_router_falls_back_when_logic_is_missing():
    """An active service whose router guards `.logic` must ship logic.py;
    otherwise the except branch (a self-test payload) is what prod serves."""
    offenders = []
    for router in sorted((ROOT / "services/active").glob("*/router.py")):
        text = router.read_text(encoding="utf-8", errors="replace").replace("\r\n", "\n")
        if _GUARDED_LOGIC.search(text) and not (router.parent / "logic.py").exists():
            offenders.append(router.parent.name)
    assert offenders == [], offenders


def test_no_active_service_serves_the_fake_cve_ids():
    offenders = []
    for py in sorted((ROOT / "services/active").glob("*/*.py")):
        text = py.read_text(encoding="utf-8", errors="replace")
        if any(f'"{cve}"' in text for cve in FAKE_IDS):
            offenders.append(str(py.relative_to(ROOT)))
    assert offenders == [], offenders
