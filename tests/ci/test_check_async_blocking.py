"""Two-pole test for scripts/check_async_blocking.py (r11-93 / AB02)."""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

GATE = Path(__file__).resolve().parents[2] / "scripts" / "check_async_blocking.py"
HDR = "import requests\nimport time\nimport httpx\nfrom fastapi import APIRouter\nrouter = APIRouter()\n\n"


def _tree(root: Path, body: str, extra: dict | None = None) -> Path:
    spine = "".join("  {'import_path': 'app.m%d'},\n" % i for i in range(5)) + "  {'import_path': 'root_api'},\n"
    files = {"app/_spine_generated.py": "SPINE = [\n" + spine + "]\n",
             "app/main.py": "from . import m0\n",
             "root_api.py": HDR + "@router.get('/r')\ndef r():\n    return {}\n"}
    files.update({"app/m%d.py" % i: HDR + "@router.get('/p%d')\ndef p%d():\n    return {}\n" % (i, i) for i in range(1, 5)})
    files["app/m0.py"] = HDR + body
    files.update(extra or {})
    for p, s in files.items():
        (root / p).parent.mkdir(parents=True, exist_ok=True)
        (root / p).write_text(s, encoding="utf-8")
    return root


def _run(root: Path):
    r = subprocess.run([sys.executable, str(GATE)], cwd=root, capture_output=True, text=True, timeout=120)
    return r.returncode, r.stdout + r.stderr


@pytest.mark.parametrize("name,body,extra", [
    ("direct", "@router.get('/x')\nasync def bad_direct():\n    time.sleep(1)\n", None),
    ("sync_helper", "def h():\n    return requests.get('u')\n@router.get('/x')\nasync def bad_sync():\n    return h()\n", None),
    ("awaited_async_helper", "async def h():\n    return requests.post('u')\n@router.get('/x')\nasync def bad_async():\n    return await h()\n", None),
    ("dynamic_path", "P = '/x'\n@router.get(P)\nasync def bad_dyn():\n    time.sleep(1)\n", None),
    ("fstring_path", "@router.get(f'/a/{1}')\nasync def bad_fs():\n    time.sleep(1)\n", None),
    ("add_api_route", "async def bad_reg():\n    time.sleep(1)\nrouter.add_api_route('/x', bad_reg)\n", None),
    ("helper_in_try", "try:\n    def h():\n        return requests.get('u')\nexcept Exception:\n    pass\n@router.get('/x')\nasync def bad_try():\n    return h()\n", None),
    ("gathered_async_helper", "import asyncio\nasync def h():\n    requests.get('u')\n@router.get('/x')\nasync def bad_gat():\n    return await asyncio.gather(h())\n", None),
    ("relative_import_helper", "from .logic import run\n@router.get('/x')\nasync def bad_rel():\n    return run()\n",
     {"app/logic.py": "import requests\ndef run():\n    return requests.get('u')\n"}),
])
def test_blocking_handlers_fail(tmp_path, name, body, extra):
    rc, out = _run(_tree(tmp_path, body, extra))
    assert rc == 1, out
    assert "app/m0.py:bad_" in out and "Traceback" not in out


@pytest.mark.parametrize("body", [
    "@router.get('/x')\nasync def good_async():\n    async with httpx.AsyncClient() as c:\n        await c.get('u')\n    return {}\n",
    "@router.get('/x')\ndef good_sync():\n    return requests.get('u')\n",
    "@router.get('/x')\nasync def good_exc():\n    try:\n        pass\n    except requests.Timeout:\n        pass\n    return {}\n",
])
def test_clean_handlers_pass(tmp_path, body):
    rc, out = _run(_tree(tmp_path, body))
    assert rc == 0, out


def test_unreadable_tree_is_not_clean_and_not_a_traceback(tmp_path):
    rc, out = _run(tmp_path)
    assert rc == 2 and "Traceback" not in out


def test_real_tree_is_clean():
    root = GATE.parents[1]
    rc, out = _run(root)
    assert rc == 0, out
