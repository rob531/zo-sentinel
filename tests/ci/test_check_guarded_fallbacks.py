"""Two-pole test for scripts/check_guarded_fallbacks.py (r11-107 / AC02)."""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

GATE = Path(__file__).resolve().parents[2] / "scripts" / "check_guarded_fallbacks.py"
TRY = "try:\n    from .logic import f\nexcept Exception:\n%s\n"


def _run(root: Path):
    r = subprocess.run([sys.executable, str(GATE)], cwd=root, capture_output=True, text=True, timeout=120)
    return r.returncode, r.stdout + r.stderr


def _tree(root: Path, files: dict) -> Path:
    for p, s in files.items():
        (root / p).parent.mkdir(parents=True, exist_ok=True)
        (root / p).write_text(s, encoding="utf-8")
    return root


BAD = [
    ("def_in_staged_init", {"services/staged/s1/__init__.py": TRY % "    def f(x):\n        return {'ok': 1}"}, "f"),
    ("dict_in_active_router", {"services/active/s2/router.py": TRY % "    f = {'a': 1}"}, "f"),
    ("async_def_bare_except", {"services/active/s3/router.py": "try:\n    from . import logic\nexcept:\n    async def g():\n        return 1\n"}, "g"),
    ("nested_in_if", {"services/active/s4/router.py": "if True:\n    " + (TRY % "    f = [1]").replace("\n", "\n    ").rstrip() + "\n"}, "f"),
    ("nested_handler_try", {"services/active/s5/router.py": "try:\n    from .a import f\nexcept ImportError:\n    try:\n        from .b import f\n    except (ValueError, ImportError):\n        f = lambda: 1\n"}, "f"),
    ("parent_relative", {"services/active/s6/sub/router.py": "try:\n    from ..logic import f\nexcept Exception:\n    def f():\n        return 2\n"}, "f"),
    ("try_star", {"services/active/s9/router.py": "try:\n    from .nope import f\nexcept* ImportError:\n    def f():\n        return {}\n"}, "f"),
    ("deep_veto_not_exempt", {"services/staged/s10/router.py": TRY % "    f = {}", "services/staged/s10/_veto.json": "[" * 200000}, "f"),
    ("vetoed_empty_dict_still_scanned", {"services/staged/s7/router.py": TRY % "    f = {}", "services/staged/s7/_veto.json": "{}"}, "f"),
    ("unparseable_veto_still_scanned", {"services/staged/s8/router.py": TRY % "    f = {}", "services/staged/s8/_veto.json": "nope"}, "f"),
]
GOOD = [
    ("sibling_present", {"services/active/g1/router.py": TRY % "    def f():\n        return {}", "services/active/g1/logic.py": "def f():\n    return 1\n"}),
    ("sibling_pkg_present", {"services/active/g2/router.py": TRY % "    f = {}", "services/active/g2/logic/__init__.py": ""}),
    ("vetoed_staged", {"services/staged/g3/router.py": TRY % "    f = {'a': 1}", "services/staged/g3/_veto.json": '{"reason": "r"}'}),
    ("none_assignment", {"services/active/g4/router.py": TRY % "    f = None"}),
    ("raise_only_def", {"services/active/g5/router.py": TRY % "    def f():\n        raise RuntimeError('x')"}),
    ("class_and_scalar", {"services/active/g6/router.py": TRY % "    class f:\n        pass\n    __version__ = {'a': 1}\n    K = 'x'\n    T = (1, 2)"}),
    ("from_dot_import_defined_in_init", {"services/active/g7/__init__.py": "logic = 1\n", "services/active/g7/router.py": "try:\n    from . import logic\nexcept Exception:\n    def f():\n        return 1\n"}),
    ("annassign_in_init", {"services/active/g11/__init__.py": "logic: int = 3\n", "services/active/g11/router.py": "try:\n    from . import logic\nexcept ImportError:\n    logic = {}\n"}),
    ("non_import_handler", {"services/active/g8/router.py": "try:\n    from .logic import f\nexcept KeyError:\n    f = {}\n"}),
    ("absolute_import", {"services/active/g9/router.py": "try:\n    from app.x import f\nexcept Exception:\n    f = {}\n"}),
    ("unparseable_file_no_traceback", {"services/active/g10/router.py": "def (:\n"}),
    ("empty", {}),
]


@pytest.mark.parametrize("name,files,stand_in", BAD, ids=[b[0] for b in BAD])
def test_bad_rc1(tmp_path, name, files, stand_in):
    rc, out = _run(_tree(tmp_path, files))
    assert rc == 1, out
    assert stand_in in out and "Traceback" not in out


@pytest.mark.parametrize("name,files", GOOD, ids=[g[0] for g in GOOD])
def test_good_rc0(tmp_path, name, files):
    rc, out = _run(_tree(tmp_path, files))
    assert rc == 0, out
    assert "Traceback" not in out


def test_bom_veto_still_vetoes(tmp_path):
    rc, _ = _run(_tree(tmp_path, {"services/staged/b/router.py": TRY % "    f = {'a': 1}"}))
    assert rc == 1
    (tmp_path / "services/staged/b/_veto.json").write_bytes(b'\xef\xbb\xbf{"r": 1}')
    assert _run(tmp_path)[0] == 0


def test_repo_is_clean():
    rc, out = _run(GATE.parents[1])
    assert rc == 0, out
