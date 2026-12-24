"""r11-126: no spine-mounted module may read a model attribute the model does not have.

GET /api/org/{org_id}/risk_summary (services/active/org_risk_summary) filtered
McpServerRegistry on `org_id` / `org`. The model has neither column, and no
server-to-org relation exists, so the public route answered
500 {"detail":"McpServerRegistry has no org identifier column"} on every call
(prod, 2026-12-24). It was unregistered. Its staged twins, which either read the
same missing column or drop the org filter and summarise the whole registry, are
vetoed so that promotion cannot re-mount them.

This census is static. CI mounts no spine services, so it never imports the
mounted modules. It reads the generated spine, parses each mounted module (for
an SOA service, its whole dir), and checks every `<Model>.<attr>` it finds
outside an `if __name__ == "__main__":` block against the real mapped class in
app.models.
"""
from __future__ import annotations

import ast
import importlib.util
import json
import os
import sys
from pathlib import Path

os.environ.setdefault("DATABASE_URL", "sqlite://")
ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

VETOED_TWINS = (
    "org_risk_summary_api",
    "org_server_risk_summary_api",
    "risk_tier_by_org",
    "org_risk_tiers",
)

# A hit inside a helper that no route can reach. Each entry is re-proved
# unreachable below (undecorated def, name referenced nowhere else in the
# served tree). It is not a blanket exemption.
KNOWN_UNSERVED = {
    ("services/active/ask_corpus_health/__init__.py", "McpServerRegistry.id"): "get_server_verdict",
}


def _models() -> dict[str, type]:
    import app.models as models

    return {n: c for n, c in vars(models).items()
            if isinstance(c, type) and hasattr(c, "__table__") and hasattr(c, "__mapper__")}


def _spine_mounts() -> list[dict]:
    spec = importlib.util.spec_from_file_location("_spine_generated_r11_126", ROOT / "app" / "_spine_generated.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return list(mod.SPINE_MOUNTS)


def _module_file(import_path: str) -> Path | None:
    base = ROOT.joinpath(*import_path.split("."))
    for p in (base.with_suffix(".py"), base / "__init__.py"):
        if p.is_file():
            return p
    return None


def _served_files() -> list[Path]:
    out: list[Path] = []
    for m in _spine_mounts():
        f = _module_file(m["import_path"])
        if f is None:
            continue
        files = sorted(f.parent.glob("*.py")) if f.parent.parent == ROOT / "services" / "active" else [f]
        out.extend(g for g in files if g not in out)
    return out


def _is_main_guard(node: ast.AST) -> bool:
    if not isinstance(node, ast.If):
        return False
    t = node.test
    return (isinstance(t, ast.Compare) and isinstance(t.left, ast.Name) and t.left.id == "__name__"
            and any(isinstance(c, ast.Constant) and c.value == "__main__" for c in t.comparators))


def missing_model_attrs(src: str, models: dict[str, type]) -> list[tuple[int, str, str | None]]:
    """(line, 'Model.attr', enclosing top-level def or None) for every attr the model lacks."""
    tree = ast.parse(src)
    # Local name -> model class name. `from app.models import McpServerRegistry as R`
    # binds R; a bare name still resolves to itself.
    names = {n: n for n in models}
    for n in ast.walk(tree):
        if isinstance(n, ast.ImportFrom) and n.module == "app.models":
            for a in n.names:
                if a.asname and a.name in models:
                    names[a.asname] = a.name

    def _model_of(v: ast.AST) -> str | None:
        if isinstance(v, ast.Name) and v.id in names:
            return names[v.id]
        if isinstance(v, ast.Attribute) and v.attr in models:  # models.McpServerRegistry / app.models.X
            return v.attr
        return None

    hits = []
    for top in tree.body:
        if _is_main_guard(top):
            continue
        owner = top.name if isinstance(top, (ast.FunctionDef, ast.AsyncFunctionDef)) else None
        for n in ast.walk(top):
            attr, model = None, None
            if isinstance(n, ast.Attribute):
                model, attr = _model_of(n.value), n.attr
            elif (isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id == "getattr"
                    and len(n.args) >= 2 and isinstance(n.args[1], ast.Constant) and isinstance(n.args[1].value, str)):
                model, attr = _model_of(n.args[0]), n.args[1].value
            if model is not None and not hasattr(models[model], attr):
                hits.append((n.lineno, "%s.%s" % (model, attr), owner))
    return hits


def test_census_detects_the_shape():
    models = _models()
    assert "McpServerRegistry" in models and len(models) >= 5, "degenerate model map: %s" % sorted(models)
    bad = ("from app.models import McpServerRegistry\n"
           "def f(db, org_id):\n"
           "    return db.query(McpServerRegistry).filter(McpServerRegistry.org_id == org_id).all()\n")
    guarded = ("def _col():\n"
               "    if hasattr(McpServerRegistry, 'org'):\n"
               "        return McpServerRegistry.org\n")
    main_only = 'if __name__ == "__main__":\n    print(McpServerRegistry.org_id)\n'
    ok = "def f(db, sid):\n    return db.query(McpServerRegistry).filter(McpServerRegistry.server_id == sid)\n"
    assert [h[1] for h in missing_model_attrs(bad, models)] == ["McpServerRegistry.org_id"]
    assert missing_model_attrs(guarded, models), "a hasattr guard does not make a missing column exist"
    assert not missing_model_attrs(main_only, models), "a __main__ self-test is not served"
    aliased = ("from app.models import McpServerRegistry as R\n"
               "def f(db, o):\n    return db.query(R).filter(R.org_id == o)\n")
    via_module = "import app.models as models\ndef f():\n    return models.McpServerRegistry.org\n"
    via_getattr = "def f():\n    return getattr(McpServerRegistry, 'org_id')\n"
    for shape in (aliased, via_module, via_getattr):
        assert missing_model_attrs(shape, models), "census missed shape:\n" + shape
    assert not missing_model_attrs("from app.models import McpServerRegistry as R\nx = R.server_id\n", models)
    assert not missing_model_attrs(ok, models)


def test_no_spine_module_reads_a_missing_model_attr():
    models = _models()
    files = _served_files()
    assert len(files) >= 20, "degenerate spine: %d served files" % len(files)
    offenders, unserved_seen = [], set()
    for g in files:
        rel = g.relative_to(ROOT).as_posix()
        try:
            hits = missing_model_attrs(g.read_text(encoding="utf-8", errors="replace"), models)
        except SyntaxError as exc:  # fail closed: an unparseable served file is unaudited, not clean
            offenders.append("%s: unparseable (%s)" % (rel, exc.msg))
            continue
        for line, ref, owner in hits:
            want = KNOWN_UNSERVED.get((rel, ref))
            if want is not None and owner == want:
                unserved_seen.add((rel, ref))
                continue
            offenders.append("%s:%d %s" % (rel, line, ref))
    assert not offenders, "spine-mounted modules read model attributes that do not exist:\n" + "\n".join(offenders)
    # A stale exemption is a lie about the tree: drop it once the hit is gone.
    assert unserved_seen == set(KNOWN_UNSERVED), "stale KNOWN_UNSERVED: %s" % (set(KNOWN_UNSERVED) - unserved_seen)


def _refs(node: ast.AST, name: str) -> bool:
    for n in ast.walk(node):
        if ((isinstance(n, ast.Name) and n.id == name and not isinstance(n.ctx, ast.Store))
                or (isinstance(n, ast.Attribute) and n.attr == name)
                or (isinstance(n, ast.alias) and name in (n.name, n.asname))):
            return True
    return False


def _main_only_defs(tree: ast.Module) -> set[str]:
    """Top-level undecorated defs referenced only from the `__main__` block (self-tests)."""
    tops = [n for n in tree.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and not n.decorator_list]
    out = set()
    for d in tops:
        in_main = any(_is_main_guard(n) and _refs(n, d.name) for n in tree.body)
        elsewhere = any(n is not d and not _is_main_guard(n) and _refs(n, d.name) for n in tree.body)
        if in_main and not elsewhere:
            out.add(d.name)
    return out


def test_known_unserved_hits_are_unreachable():
    served = _served_files()
    for (rel, _ref), fn in KNOWN_UNSERVED.items():
        tree = ast.parse((ROOT / rel).read_text(encoding="utf-8", errors="replace"))
        defs = [n for n in tree.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name == fn]
        assert len(defs) == 1, "%s: expected one def %s" % (rel, fn)
        assert not defs[0].decorator_list, "%s.%s is decorated: it may be a route" % (rel, fn)
        for g in served:
            t = ast.parse(g.read_text(encoding="utf-8", errors="replace"))
            own = g.relative_to(ROOT).as_posix() == rel
            skip = _main_only_defs(t) if own else set()
            for top in t.body:
                if _is_main_guard(top) or getattr(top, "name", None) == fn or getattr(top, "name", None) in skip:
                    continue
                assert not _refs(top, fn), "%s references %s: it may be reachable" % (g.relative_to(ROOT).as_posix(), fn)


def test_reachability_check_detects_a_route_caller():
    src = ("def helper(x):\n    return x\n"
           "@router.get('/a')\ndef route():\n    return helper(1)\n"
           "def _self_test():\n    helper(0)\n"
           "if __name__ == '__main__':\n    _self_test()\n")
    t = ast.parse(src)
    assert _main_only_defs(t) == {"_self_test"}
    route = [n for n in t.body if getattr(n, "name", None) == "route"][0]
    assert _refs(route, "helper"), "a route that calls the helper must count as a reference"


def test_org_risk_summary_unregistered():
    names = {m["name"] for m in _spine_mounts()}
    assert "org_risk_summary" not in names
    assert not (ROOT / "services" / "active" / "org_risk_summary" / "service.toml").exists()


def test_org_twins_vetoed():
    for twin in VETOED_TWINS:
        d = ROOT / "services" / "staged" / twin
        assert d.is_dir(), "staged twin moved or renamed: %s" % twin
        veto = json.loads((d / "_veto.json").read_text(encoding="utf-8-sig"))
        assert str(veto.get("reason") or "").strip(), "%s veto has no reason" % twin
