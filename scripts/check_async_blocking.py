#!/usr/bin/env python3
"""check_async_blocking -- CI gate: no MOUNTED async route handler may block the event loop.

One blocking call (requests.*, sync httpx, time.sleep, subprocess.*, socket.*, urllib urlopen) inside
an `async def` route handler stalls the whole uvicorn worker and every route it serves
(r11-90: GET /dashboard/overview did requests.post through a module-local helper; PR#17750 unmounted it).

Run from the repo root with no arguments:  python scripts/check_async_blocking.py
Scans the MOUNTED modules: app/_spine_generated.py import_paths, app/main.py itself and the modules
app/main.py imports (`from .x import` / `from . import a, b`). For every async route-decorated handler
it follows module-local sync helpers it calls, module-local async helpers it AWAITS, and relatively
imported helpers, never descending into nested defs (e.g. handed to run_in_threadpool).
Prints one `path:handler [calls]` line per offender; exit 1 if any, 0 if none, 2 if the tree is
unreadable (never a traceback). Stdlib only. Known limits: methods (`self.f()`), functools.partial,
absolute cross-package helper imports, blocking calls on objects (`session.get`).
"""
from __future__ import annotations

import ast
import posixpath
import re
import sys
from pathlib import Path

ROUTE_VERBS = ("get", "post", "put", "delete", "patch", "head", "options", "api_route", "websocket")
HTTPX_SYNC = ("get", "post", "put", "delete", "patch", "head", "options", "request", "stream", "Client")
SUBPROCESS_CALLS = ("run", "call", "check_call", "check_output", "Popen", "getoutput", "getstatusoutput")
SOCKET_CALLS = ("create_connection", "getaddrinfo", "gethostbyname", "gethostbyaddr", "socket")
NESTED = (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda, ast.ClassDef)


# ----------------------------------------------------------------------------- census core
def _chain(n) -> list[str]:
    parts = []
    while isinstance(n, ast.Attribute):
        parts.append(n.attr)
        n = n.value
    if isinstance(n, ast.Name):
        parts.append(n.id)
        return list(reversed(parts))
    return []


def walk_own(fn):
    """Nodes of fn's own body: never descends into nested defs/lambdas/classes."""
    stack = list(ast.iter_child_nodes(fn))
    while stack:
        n = stack.pop()
        yield n
        if isinstance(n, NESTED):
            continue
        stack.extend(ast.iter_child_nodes(n))


def _imports(nodes) -> tuple[dict, dict]:
    """(absolute aliases name->dotted, relative imports name->(level, module|None, attr|None))."""
    al, rel = {}, {}
    for n in nodes:
        if isinstance(n, ast.Import):
            for a in n.names:
                al[a.asname or a.name.split(".")[0]] = a.name if a.asname else a.name.split(".")[0]
        elif isinstance(n, ast.ImportFrom):
            for a in n.names:
                if n.level == 0 and n.module:
                    al[a.asname or a.name] = n.module + "." + a.name
                elif n.level > 0:
                    rel[a.asname or a.name] = (n.level, n.module, a.name)
    return al, rel


def module_level_nodes(t):
    out = []
    for n in t.body:
        out.append(n)
        if isinstance(n, (ast.If, ast.Try)):
            out.extend(ast.walk(n))
    return out


def is_blocking(c: list[str], al: dict[str, str]) -> bool:
    if not c:
        return False
    real = al.get(c[0], c[0]).split(".") + c[1:]
    head, tail = real[0], (real[-1] if len(real) > 1 else None)
    if head == "requests":
        # requests.get/post/request/...; never exception or data classes (requests.Timeout, requests.codes.ok)
        return tail is not None and tail[:1].islower() and "exceptions" not in real and "codes" not in real \
            and "utils" not in real and "structures" not in real
    if head == "subprocess":
        return tail in SUBPROCESS_CALLS
    if head == "socket":
        return tail in SOCKET_CALLS
    if head == "urllib" and "request" in real:
        return tail in ("urlopen", "urlretrieve")
    if head == "time":
        return tail == "sleep"
    if head == "httpx":
        return tail in HTTPX_SYNC
    return False


class Module:
    """Parsed context of one module, built lazily by the census resolver."""

    def __init__(self, path: str, tree):
        self.path, self.tree = path, tree
        self.al, self.rel = _imports(module_level_nodes(tree))
        self.local = {n.name: n for n in module_level_nodes(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))}


class Resolver:
    def __init__(self, reader, files: set[str]):
        self.reader, self.files, self.cache = reader, files, {}

    def module(self, path: str):
        if path not in self.cache:
            src = self.reader.show(path)
            try:
                self.cache[path] = Module(path, ast.parse(src)) if src is not None else None
            except SyntaxError:
                self.cache[path] = None
        return self.cache[path]

    def rel_path(self, here: str, level: int, module: str | None) -> str | None:
        base = posixpath.dirname(here)
        for _ in range(level - 1):
            base = posixpath.dirname(base)
        stem = posixpath.join(base, *(module.split(".") if module else []))
        for c in (stem + ".py", stem + "/__init__.py"):
            c = c.lstrip("/")
            if c in self.files:
                return c
        return None

    def target(self, mod: Module, name: str):
        """(Module, def) a single-name call refers to: local def or relatively imported def."""
        if name in mod.local:
            return mod, mod.local[name]
        if name in mod.rel:
            level, module, attr = mod.rel[name]
            p = self.rel_path(mod.path, level, module)
            m = self.module(p) if p else None
            if m and attr in m.local:
                return m, m.local[attr]
        return None, None


def blocking_in(fn, mod: Module, res: Resolver, seen: set) -> list[str]:
    own = list(walk_own(fn))
    fal, frel = _imports(own)
    al = {**mod.al, **fal}
    awaited = {id(n.value) for n in own if isinstance(n, ast.Await)}
    for n in own:
        if isinstance(n, ast.Call) and _chain(n.func)[-1:] in (["gather"], ["create_task"], ["ensure_future"], ["wait_for"], ["shield"]):
            awaited.update(id(x) for x in n.args)
        if isinstance(n, ast.AsyncWith):
            for it in n.items:
                awaited.add(id(it.context_expr))
    out = []
    for n in own:
        if not isinstance(n, ast.Call):
            continue
        c = _chain(n.func)
        if id(n) not in awaited and is_blocking(c, al):
            out.append("%d:%s" % (n.lineno, ".".join(c)))
            continue
        if len(c) != 1 or c[0] in fal or c[0] in frel:
            continue
        tm, td = follow(res, mod, c[0])
        if td is None or (tm.path, td.name) in seen:
            continue
        # a sync helper runs on the loop when called; an async helper runs on the loop when awaited
        if isinstance(td, ast.FunctionDef) and id(n) in awaited:
            continue
        if isinstance(td, ast.AsyncFunctionDef) and id(n) not in awaited:
            continue
        seen.add((tm.path, td.name))
        out += ["%s->%s" % (c[0], s) for s in blocking_in(td, tm, res, seen)]
    return out


def follow(res: Resolver, mod: Module, name: str):
    return res.target(mod, name)


def route_paths(fn) -> list[str]:
    rt = []
    for d in fn.decorator_list:
        if isinstance(d, ast.Call) and isinstance(d.func, ast.Attribute) and d.func.attr in ROUTE_VERBS:
            p = None
            if d.args and isinstance(d.args[0], ast.Constant):
                p = d.args[0].value
            for k in d.keywords:
                if k.arg == "path" and isinstance(k.value, ast.Constant):
                    p = k.value.value
            rt.append(p if isinstance(p, str) else "<dynamic>")  # non-literal path is still a route
    return rt


def census_module(mod: Module, res: Resolver) -> tuple[int, list[dict]]:
    seen_routes, bad = 0, []
    registered = set()
    for c in ast.walk(mod.tree):
        if isinstance(c, ast.Call) and isinstance(c.func, ast.Attribute) and c.func.attr in ("add_api_route", "add_api_websocket_route", "add_websocket_route", "add_route"):
            for x in list(c.args[1:2]) + [k.value for k in c.keywords if k.arg in ("endpoint", "route")]:
                if isinstance(x, ast.Name):
                    registered.add(x.id)
    for f in ast.walk(mod.tree):
        if not isinstance(f, ast.AsyncFunctionDef):
            continue
        rt = route_paths(f) or (["<add_api_route>"] if f.name in registered else [])
        if not rt:
            continue
        seen_routes += 1
        hits = blocking_in(f, mod, res, {(mod.path, f.name)})
        if hits:
            bad.append({"path": mod.path, "handler": f.name, "route": rt[0], "lineno": f.lineno, "calls": hits})
    return seen_routes, bad


def census_source(path: str, src: str, files: dict[str, str] | None = None) -> tuple[int, list[dict]]:
    """Single-source convenience for hermetic checks (files = other modules for relative imports)."""
    files = dict(files or {})
    files[path] = src

    class R:
        def show(self, p):
            return files.get(p)
    res = Resolver(R(), set(files))
    mod = res.module(path)
    if mod is None:
        raise SyntaxError(path)
    return census_module(mod, res)


def mounted_paths(spine: str, main: str, files: set[str]) -> list[str]:
    mods = re.findall(r"'import_path': '([^']+)'", spine)
    paths = {"app/main.py"} if "app/main.py" in files else set()
    try:
        mt = ast.parse(main)
    except SyntaxError:
        mt = None
    if mt is not None:
        for n in ast.walk(mt):
            if isinstance(n, ast.ImportFrom) and n.level == 1:
                if n.module:
                    mods.append("app." + n.module)
                else:
                    mods += ["app." + a.name for a in n.names]
    for m in set(mods):
        for c in (m.replace(".", "/") + ".py", m.replace(".", "/") + "/__init__.py"):
            if c in files:
                paths.add(c)
                break
    return sorted(paths)


def census(reader) -> dict:
    """reader: obj with .files() -> set[str] | None and .show(path) -> str | None."""
    files = reader.files()
    spine, main = reader.show("app/_spine_generated.py"), reader.show("app/main.py")
    if not files or spine is None or main is None or "'import_path':" not in spine:
        return {"measured": False, "verdict": "UNKNOWN", "why": "tree, spine or app/main.py unreadable"}
    paths = mounted_paths(spine, main, files)
    if len(paths) < 5:
        return {"measured": False, "verdict": "UNKNOWN", "why": "only %d mounted modules resolved" % len(paths)}
    res = Resolver(reader, files)
    routes, bad, unparsed = 0, [], []
    for p in paths:
        mod = res.module(p)
        if mod is None:
            unparsed.append(p)
            continue
        r, b = census_module(mod, res)
        routes += r
        bad += b
    if unparsed:
        return {"measured": False, "verdict": "UNKNOWN", "why": "unreadable mounted modules", "unparsed": unparsed}
    return {"measured": True, "verdict": "BLOCKING_ON_LOOP" if bad else "CLEAN_UNGATED",
            "mounted_modules": len(paths), "async_route_handlers": routes, "offenders": bad}


class DirReader:
    def __init__(self, root: Path):
        self.root = Path(root)

    def files(self):
        if not self.root.is_dir():
            return None
        return {p.relative_to(self.root).as_posix() for p in self.root.rglob("*.py")}

    def show(self, p):
        try:
            return (self.root / p).read_text(encoding="utf-8")
        except Exception:  # noqa: BLE001
            return None



def main() -> int:
    try:
        r = census(DirReader(Path(".")))
    except Exception as e:  # noqa: BLE001 - never a traceback; unreadable != clean
        print("UNKNOWN: %r" % (e,))
        return 2
    if not r.get("measured"):
        print("UNKNOWN: %s" % r.get("why"))
        return 2
    for o in r["offenders"]:
        print("%s:%s %s" % (o["path"], o["handler"], o["calls"]))
    return 1 if r["offenders"] else 0


if __name__ == "__main__":
    sys.exit(main())
