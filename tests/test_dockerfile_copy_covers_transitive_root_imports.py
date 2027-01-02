"""v196 guard: every ROOT module an active service imports (transitively) must be COPY'd.

test_dockerfile_copy_covers_active_services.py checks each service's own import_path.
It does not follow that module's imports. v196 (2027-01-02, 3034f221) passed it while
#22463 added `from url_host_match import ...` to 4 served root modules and no COPY
line shipped url_host_match.py: /spine/health went ok:false, 4/85 ModuleNotFoundError.

This walks module-level imports from every root <name>.py named by a services/active
dir, follows root-module hits transitively, and demands each one appears in a
Dockerfile COPY. Imports inside a try: whose handler catches ImportError /
ModuleNotFoundError / Exception are optional by construction and are skipped.
"""

import ast
import os
import re

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ACTIVE_DIR = os.path.join(REPO_ROOT, "services", "active")
_GUARD_NAMES = {"ImportError", "ModuleNotFoundError", "Exception", "BaseException"}


def _root_modules():
    return {f[:-3] for f in os.listdir(REPO_ROOT)
            if f.endswith(".py") and os.path.isfile(os.path.join(REPO_ROOT, f))}


def _copied_tokens():
    with open(os.path.join(REPO_ROOT, "Dockerfile"), encoding="utf-8", errors="replace") as fh:
        text = re.sub(r"\\\s*\n", " ", fh.read())
    out = set()
    for line in text.splitlines():
        parts = line.split()
        if not parts or parts[0].upper() != "COPY":
            continue
        for tok in parts[1:-1]:
            if tok.startswith("--"):
                continue
            t = tok.strip().rstrip("/")
            while t.startswith("./"):
                t = t[2:]
            out.add(t[:-3] if t.endswith(".py") else t)
    return out


def _guarded(handlers):
    for h in handlers:
        if h.type is None:
            return True
        names = h.type.elts if isinstance(h.type, ast.Tuple) else [h.type]
        if any(isinstance(n, ast.Name) and n.id in _GUARD_NAMES for n in names):
            return True
    return False


def _required_imports(path):
    with open(path, encoding="utf-8", errors="replace") as fh:
        tree = ast.parse(fh.read())
    out = set()

    def visit(node, optional):
        if isinstance(node, ast.Try):
            opt = optional or _guarded(node.handlers)
            for child in node.body:
                visit(child, opt)
            for child in node.handlers + node.orelse + node.finalbody:
                visit(child, optional)
            return
        if not optional:
            if isinstance(node, ast.Import):
                out.update(a.name.split(".")[0] for a in node.names)
            elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
                out.add(node.module.split(".")[0])
        for child in ast.iter_child_nodes(node):
            visit(child, optional)

    visit(tree, False)
    return out


def _uncovered():
    roots = _root_modules()
    copied = _copied_tokens()
    services = [d for d in os.listdir(ACTIVE_DIR)
                if os.path.isdir(os.path.join(ACTIVE_DIR, d)) and not d.startswith((".", "__"))]
    queue = [s for s in services if s in roots]
    seen, need = set(), {}
    while queue:
        mod = queue.pop()
        if mod in seen:
            continue
        seen.add(mod)
        for imp in _required_imports(os.path.join(REPO_ROOT, mod + ".py")):
            if imp in roots and imp != mod:
                need.setdefault(imp, mod)
                queue.append(imp)
    return {m: by for m, by in need.items() if m not in copied}


def test_transitive_root_imports_are_copied():
    missing = _uncovered()
    assert not missing, (
        "root modules imported by active services but absent from the Dockerfile COPY list "
        "(prod raises ModuleNotFoundError at mount): "
        + ", ".join(f"{m} (imported by {by})" for m, by in sorted(missing.items()))
    )
