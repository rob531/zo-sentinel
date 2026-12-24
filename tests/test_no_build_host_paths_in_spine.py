"""r11-101: no spine-mounted module may read a build-host path.

GET /api/directive-queue/health (services/active/directive_queue_health) counted
*.json under /home/workspace/zo_sentinel/directives/{pending,proposed}. That tree
lives on the build host; on the mcplookup Fly machine /home/workspace does not
exist, so the public route answered total_pending=0 / total_proposed=0 on every
call, and an unreadable queue read as an empty, healthy one. It was unregistered
and its staged twins (which read the same dirs) were vetoed.

This census is static (CI mounts no spine services, so it reads the generated
spine and the module sources, never imports them): every SPINE_MOUNTS module is
parsed and any string constant naming /home/workspace outside an
`if __name__ == "__main__":` block fails the test.
"""
from __future__ import annotations

import ast
import importlib.util
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BUILD_HOST_PREFIX = "/home/workspace"
VETOED_TWINS = (
    "directive_queue_health_api",
    "directive_queue_health_service",
    "directive_queue_starvation_timeline",
)


def _spine_mounts() -> list[dict]:
    spec = importlib.util.spec_from_file_location("_spine_generated_r11_101", ROOT / "app" / "_spine_generated.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return list(mod.SPINE_MOUNTS)


def _module_file(import_path: str) -> Path | None:
    base = ROOT.joinpath(*import_path.split("."))
    for p in (base.with_suffix(".py"), base / "__init__.py"):
        if p.is_file():
            return p
    return None


def _is_main_guard(node: ast.AST) -> bool:
    if not isinstance(node, ast.If):
        return False
    t = node.test
    return (isinstance(t, ast.Compare) and isinstance(t.left, ast.Name) and t.left.id == "__name__"
            and any(isinstance(c, ast.Constant) and c.value == "__main__" for c in t.comparators))


def build_host_constants(src: str) -> list[tuple[int, str]]:
    tree = ast.parse(src)
    body = [n for n in tree.body if not _is_main_guard(n)]
    hits = []
    for top in body:
        for n in ast.walk(top):
            if isinstance(n, ast.Constant) and isinstance(n.value, str) and BUILD_HOST_PREFIX in n.value:
                hits.append((n.lineno, n.value))
    return hits


def test_census_detects_the_shape():
    bad = 'def f(p="/home/workspace/zo_sentinel/directives/pending/"):\n    return p\n'
    main_only = 'if __name__ == "__main__":\n    print("/home/workspace/x")\n'
    ok = 'def f(p="/data/directives"):\n    return p\n'
    assert build_host_constants(bad), "census must flag a default-arg build-host path"
    assert not build_host_constants(main_only), "a __main__ self-test is not served"
    assert not build_host_constants(ok)


def test_no_spine_module_reads_build_host_paths():
    mounts = _spine_mounts()
    assert len(mounts) >= 20, "degenerate spine: %d mounts" % len(mounts)
    offenders, unresolved = [], []
    for m in mounts:
        f = _module_file(m["import_path"])
        if f is None:
            unresolved.append(m["import_path"])
            continue
        # An SOA service keeps its I/O in sibling modules (logic.py, contract.py): scan its whole dir.
        files = sorted(f.parent.glob("*.py")) if f.parent.parent == ROOT / "services" / "active" else [f]
        for g in files:
            for line, value in build_host_constants(g.read_text(encoding="utf-8", errors="replace")):
                offenders.append("%s:%d %r" % (g.relative_to(ROOT).as_posix(), line, value[:80]))
    assert len(unresolved) < len(mounts) / 2, "too few mounted modules resolvable: %s" % unresolved[:5]
    assert not offenders, "spine-mounted modules read build-host paths (absent on Fly):\n" + "\n".join(offenders)


def test_directive_queue_health_unregistered():
    names = {m["name"] for m in _spine_mounts()}
    assert "directive_queue_health" not in names
    assert not (ROOT / "services" / "active" / "directive_queue_health" / "service.toml").exists()


def test_directive_dir_twins_vetoed():
    for twin in VETOED_TWINS:
        d = ROOT / "services" / "staged" / twin
        assert d.is_dir(), "staged twin moved or renamed: %s" % twin
        veto = json.loads((d / "_veto.json").read_text(encoding="utf-8-sig"))
        assert str(veto.get("reason") or "").strip(), "%s veto has no reason" % twin
