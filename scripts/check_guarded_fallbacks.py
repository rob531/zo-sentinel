#!/usr/bin/env python3
"""CI gate (r11-107 / AC02): no reachable guarded-import fallback may serve a stand-in.

A module that does `try: from .logic import f / except Exception: def f(...): return {...}` serves the
stand-in whenever the sibling is not shipped (r11-99b: fabricated CVEs on prod). Run from the repo
root with no arguments. Scope: every .py under services/active/<svc>/ and services/staged/<svc>/
unless services/staged/<svc>/_veto.json parses to a truthy JSON value (the promoter's G11 rule).
Prints `path:line: stand-in name(s)` per offender; rc 1 if any, 0 if none. Stdlib only.
"""
from __future__ import annotations

import ast
import json
import sys
from pathlib import Path, PurePosixPath

TIERS = ("services/active", "services/staged")
TRY = tuple(c for c in (ast.Try, getattr(ast, "TryStar", None)) if c)
CATCHERS = {"ImportError", "ModuleNotFoundError", "Exception", "BaseException"}


def _catches_import(h: ast.ExceptHandler) -> bool:
    if h.type is None:
        return True
    names = h.type.elts if isinstance(h.type, ast.Tuple) else [h.type]
    for n in names:
        nm = n.attr if isinstance(n, ast.Attribute) else (n.id if isinstance(n, ast.Name) else None)
        if nm in CATCHERS:
            return True
    return False


def _is_literal(v) -> bool:
    return isinstance(v, (ast.Dict, ast.List, ast.Set, ast.Lambda, ast.DictComp, ast.ListComp, ast.SetComp))


def _only_raises(fn) -> bool:
    body = [s for s in fn.body if not (isinstance(s, ast.Expr) and isinstance(s.value, ast.Constant)
                                       and isinstance(s.value.value, str))]
    return bool(body) and all(isinstance(s, ast.Raise) for s in body)


def _targets(t) -> list[str]:
    if isinstance(t, ast.Name):
        return [t.id]
    if isinstance(t, (ast.Tuple, ast.List)):
        return [x for e in t.elts for x in _targets(e)]
    return []


def _stand_ins(body) -> list[str]:
    out, stack = [], list(body)
    while stack:
        n = stack.pop(0)
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
            if not _only_raises(n):
                out.append(n.name)
        elif isinstance(n, ast.Assign) and _is_literal(n.value):
            for t in n.targets:
                out += _targets(t)
        elif isinstance(n, ast.AnnAssign) and n.value is not None and _is_literal(n.value):
            out += _targets(n.target)
        elif isinstance(n, (ast.If, ast.With)):
            stack.extend(getattr(n, "body", []) + getattr(n, "orelse", []))
        elif isinstance(n, TRY):
            stack.extend(n.body + n.orelse + [s for h in n.handlers for s in h.body])
    return [x for x in out if not (x.startswith("__") and x.endswith("__"))]


def _module_trys(t: ast.Module):
    stack = list(t.body)
    while stack:
        n = stack.pop(0)
        if isinstance(n, TRY):
            yield n
            stack.extend(n.body + n.orelse + n.finalbody + [s for h in n.handlers for s in h.body])
        elif isinstance(n, ast.If):
            stack.extend(n.body + n.orelse)


def _rel_imports(body) -> list[ast.ImportFrom]:
    return [n for s in body for n in ast.walk(s) if isinstance(n, ast.ImportFrom) and n.level >= 1]


def _exists(base: PurePosixPath, dotted: str, files: set[str]) -> bool:
    p = base.joinpath(*dotted.split("."))
    return p.as_posix() + ".py" in files or (p / "__init__.py").as_posix() in files


def _init_names(base: PurePosixPath, root: Path, files: set[str]) -> set[str]:
    init = (base / "__init__.py").as_posix()
    if init not in files:
        return set()
    names: set[str] = set()
    try:
        for n in ast.parse((root / init).read_text(encoding="utf-8-sig", errors="replace")).body:
            if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                names.add(n.name)
            elif isinstance(n, ast.Assign):
                for tg in n.targets:
                    names.update(_targets(tg))
            elif isinstance(n, ast.AnnAssign) and n.value is not None:
                names.update(_targets(n.target))
            elif isinstance(n, (ast.Import, ast.ImportFrom)):
                names.update(a.asname or a.name.split(".")[0] for a in n.names)
    except (SyntaxError, ValueError, RecursionError):
        pass
    return names


def _missing(path: str, imp: ast.ImportFrom, files: set[str], root: Path) -> list[str]:
    base = PurePosixPath(path).parent
    for _ in range(imp.level - 1):
        base = base.parent
    dots = "." * imp.level
    if imp.module:
        return [] if _exists(base, imp.module, files) else [dots + imp.module]
    return [dots + a.name for a in imp.names
            if not _exists(base, a.name, files) and a.name not in _init_names(base, root, files)]


def _vetoed(root: Path, svc: str) -> bool:
    try:
        return bool(json.loads((root / svc / "_veto.json").read_text(encoding="utf-8").lstrip("\ufeff")))
    except (OSError, ValueError, TypeError, RecursionError):
        return False


def scan(root: Path) -> list[tuple[str, int, list[str]]]:
    files: set[str] = set()
    for tier in TIERS:
        d = root / tier
        if d.is_dir():
            files.update(p.relative_to(root).as_posix() for p in d.rglob("*.py"))
    vetoed: dict[str, bool] = {}
    bad = []
    for path in sorted(files):
        parts = path.split("/")
        if len(parts) < 4:
            continue
        svc = "/".join(parts[:3])
        if parts[1] == "staged":
            if svc not in vetoed:
                vetoed[svc] = _vetoed(root, svc)
            if vetoed[svc]:
                continue
        try:
            src = (root / path).read_text(encoding="utf-8-sig", errors="replace")
            if "try" not in src or "import" not in src:
                continue
            tree = ast.parse(src)
        except (OSError, SyntaxError, ValueError, RecursionError) as e:
            print("%s: unparseable (%s)" % (path, type(e).__name__), file=sys.stderr)
            continue
        for tr in _module_trys(tree):
            imps = _rel_imports(tr.body)
            if not imps or not any(_missing(path, i, files, root) for i in imps):
                continue
            stands = sorted({s for h in tr.handlers if _catches_import(h) for s in _stand_ins(h.body)})
            if stands:
                bad.append((path, tr.lineno, stands))
    return bad


def main() -> int:
    try:
        bad = scan(Path.cwd())
    except Exception as e:  # noqa: BLE001 - a gate must never traceback
        print("check_guarded_fallbacks: internal error: %s: %s" % (type(e).__name__, e), file=sys.stderr)
        return 2
    for path, line, stands in bad:
        print("%s:%d: guarded relative import with missing sibling serves stand-in %s"
              % (path, line, ", ".join(stands)))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
