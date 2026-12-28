"""Relander failure-mode (3): real router PRs stranded behind their own placeholder twin (FU-2048).

The builder emits sibling PRs per staged service. `scaffold_<svc>_service_toml`
co-emits the FU-447 placeholder `router.py` (zo_sentinel/publisher/auto_stage.py),
and `build_<svc>_router` carries the real router. Both ADD the same paths. When
the placeholder lands first, the real router PR goes add/add CONFLICTING. Auto-merge
stays armed forever, and `gh pr update-branch` cannot resolve add/add, so neither
failure mode (1) nor (2) in pr-relander.yml can reach it. Measured 2026-12-24:
298 open router PRs, 295 CONFLICTING.

This tool merges origin/main INTO the PR branch and resolves the conflict
deterministically. It never force-pushes: the merge commit is a fast-forward of
the PR head. It does so only when ALL of these hold:

  * every conflicted path is in ONE services/staged/<svc>/ dir and is one of
    router.py / service.toml / __init__.py,
  * router.py is among them and main's router.py carries the FU-447 placeholder
    marker (a REAL router on main means the PR is superseded, so leave it),
  * the PR's router.py is not itself the placeholder,
  * every relative import in the PR's router.py (`from .x import`) resolves to a
    module present on main or in the PR. Landing a router that imports a
    `.logic` nobody built would reintroduce the FU-447 orphan-import break
    (ModuleNotFoundError at mount), which is worse than the placeholder.

Resolution: router.py takes the PR side (the real surface). service.toml and
__init__.py take main's side (the manifest already landed; the PR copy differs
only in emitter comments).

Default is a dry-run census (report-only). `--apply` performs the merge and push
for the relandable class. Pushing with a PAT fires the PR's workflows natively.
"""
from __future__ import annotations

import argparse
import ast
import json
import tomllib
import subprocess
import sys
from collections import Counter
from dataclasses import dataclass, field

MARK = "Placeholder router co-emitted"
STAGED = ("services", "staged")
RESOLVABLE = {"router.py", "service.toml", "__init__.py"}
TAKE_PR_SIDE = {"router.py"}

RELANDABLE = "relandable"


@dataclass
class Verdict:
    cls: str
    dir: str = ""
    conflicts: list[str] = field(default_factory=list)
    missing: list[str] = field(default_factory=list)


def _git(repo: str, *args: str, ok: tuple[int, ...] = (0,)) -> tuple[int, str]:
    p = subprocess.run(["git", "-C", repo, "-c", "rerere.enabled=false", "-c", "core.quotepath=false",
                        *args], capture_output=True, text=True, encoding="utf-8", errors="replace")
    if p.returncode not in ok:
        raise RuntimeError(f"git {' '.join(args)} rc={p.returncode}: {p.stderr.strip()[:300]}")
    return p.returncode, p.stdout


def _show(repo: str, ref: str, path: str) -> str | None:
    rc, out = _git(repo, "show", f"{ref}:{path}", ok=(0, 128))
    return out if rc == 0 else None


def _exists(repo: str, tree: str, path: str) -> bool:
    return _git(repo, "cat-file", "-e", f"{tree}:{path}", ok=(0, 1, 128))[0] == 0


def merge_tree(repo: str, base: str, head: str) -> tuple[str, list[str] | None]:
    """(merged tree oid, conflicted paths or None when clean). No worktree touch.

    -z format: <tree>NUL then, on conflict, <path>NUL... then an empty field."""
    rc, out = _git(repo, "merge-tree", "--write-tree", "--name-only", "-z", base, head, ok=(0, 1))
    fields = out.split("\0")
    if rc == 0:
        return fields[0].strip(), None
    paths = []
    for f in fields[1:]:
        if not f:
            break
        paths.append(f)
    return fields[0].strip(), sorted(set(paths))


def conflicted_paths(repo: str, base: str, head: str) -> list[str] | None:
    return merge_tree(repo, base, head)[1]


def is_placeholder(src: str | None) -> bool:
    """Exact FU-447 shape: docstring starting with MARK, `from fastapi import APIRouter`,
    `router = APIRouter()`, nothing else. A real router that merely MENTIONS the marker
    in a comment or docstring is not a placeholder."""
    if not src:
        return False
    try:
        mod = ast.parse(src)
    except SyntaxError:
        return False
    b = mod.body
    if len(b) != 3:
        return False
    doc, imp, asg = b
    return (isinstance(doc, ast.Expr) and isinstance(doc.value, ast.Constant)
            and isinstance(doc.value.value, str) and doc.value.value.startswith(MARK)
            and isinstance(imp, ast.ImportFrom) and imp.module == "fastapi" and imp.level == 0
            and [a.name for a in imp.names] == ["APIRouter"]
            and isinstance(asg, ast.Assign) and len(asg.targets) == 1
            and isinstance(asg.targets[0], ast.Name) and asg.targets[0].id == "router"
            and isinstance(asg.value, ast.Call) and isinstance(asg.value.func, ast.Name)
            and asg.value.func.id == "APIRouter" and not asg.value.args and not asg.value.keywords)


def _defines_router(mod: ast.Module) -> bool:
    for n in mod.body:
        targets = n.targets if isinstance(n, ast.Assign) else [n.target] if isinstance(n, ast.AnnAssign) else []
        if any(isinstance(t, ast.Name) and t.id == "router" for t in targets):
            return True
    return False


def unresolved_imports(repo: str, tree: str, d: str, mod: ast.Module) -> list[str]:
    """Package-local imports of the router that the MERGED tree cannot satisfy.

    Walks every Import/ImportFrom (also inside functions/conditionals). level 1 resolves
    against <d>; level >= 2 escapes the service dir and is refused; absolute `services.*`
    imports must exist in the merged tree. Third-party/app imports are out of scope."""
    def mod_ok(path: str) -> bool:
        return _exists(repo, tree, f"{path}.py") or _exists(repo, tree, f"{path}/__init__.py")

    bad = []
    for n in ast.walk(mod):
        if isinstance(n, ast.ImportFrom) and n.level >= 2:
            bad.append("." * n.level + (n.module or ""))
        elif isinstance(n, ast.ImportFrom) and n.level == 1:
            if n.module:
                if not mod_ok(f"{d}/{n.module.replace('.', '/')}"):
                    bad.append("." + n.module)
            else:
                bad += ["." + a.name for a in n.names if not mod_ok(f"{d}/{a.name}")]
        elif isinstance(n, ast.ImportFrom) and (n.module or "").split(".")[0] == "services":
            if not mod_ok(n.module.replace(".", "/")):
                bad.append(n.module)
        elif isinstance(n, ast.Import):
            bad += [a.name for a in n.names
                    if a.name.split(".")[0] == "services" and not mod_ok(a.name.replace(".", "/"))]
    return sorted(set(bad))


def _toml(src: str | None):
    try:
        return tomllib.loads(src or "")
    except tomllib.TOMLDecodeError:
        return None


def classify(repo: str, base: str, head: str) -> Verdict:
    tree, conflicts = merge_tree(repo, base, head)
    if conflicts is None:
        return Verdict("clean_merge")
    dirs = {c.rsplit("/", 1)[0] for c in conflicts}
    names = {c.rsplit("/", 1)[-1] for c in conflicts}
    if len(dirs) != 1 or not names <= RESOLVABLE:
        return Verdict("other_conflict", conflicts=conflicts)
    d = next(iter(dirs))
    parts = d.split("/")
    if len(parts) != 3 or tuple(parts[:2]) != STAGED or not parts[2]:
        return Verdict("other_conflict", d, conflicts)
    if "router.py" not in names:
        return Verdict("no_router_conflict", d, conflicts)
    main_router = _show(repo, base, f"{d}/router.py")
    if not is_placeholder(main_router):
        return Verdict("real_router_on_main", d, conflicts)
    pr_router = _show(repo, head, f"{d}/router.py")
    if not pr_router or not pr_router.strip():
        return Verdict("pr_router_missing", d, conflicts)
    if is_placeholder(pr_router):
        return Verdict("pr_is_placeholder", d, conflicts)
    try:
        mod = ast.parse(pr_router)
    except SyntaxError as e:
        return Verdict("pr_router_unparseable", d, conflicts, [str(e)[:80]])
    if not _defines_router(mod):
        return Verdict("pr_router_no_symbol", d, conflicts)
    if "service.toml" in names:
        m, p = _toml(_show(repo, base, f"{d}/service.toml")), _toml(_show(repo, head, f"{d}/service.toml"))
        if m is None or p is None or m != p:
            return Verdict("manifest_diff", d, conflicts)
    if "__init__.py" in names:
        mi, pi = _show(repo, base, f"{d}/__init__.py"), _show(repo, head, f"{d}/__init__.py")
        if (pi or "").strip() and pi != mi:
            return Verdict("init_diff", d, conflicts)
    missing = unresolved_imports(repo, tree, d, mod)
    if missing:
        return Verdict("missing_sibling", d, conflicts, missing)
    return Verdict(RELANDABLE, d, conflicts)


def reland(repo: str, base: str, head: str, branch: str, v: Verdict, push_remote: str | None) -> str:
    """Merge base into the PR head resolving v.conflicts; optionally push. Returns new head sha.

    The push is lease-guarded on the classified head sha: it fails (never creates or
    rewrites the ref) if the remote branch was deleted or moved since classification."""
    if v.cls != RELANDABLE:
        raise ValueError(f"refusing to reland class {v.cls}")
    _, old = _git(repo, "rev-parse", head)
    old = old.strip()
    _git(repo, "checkout", "-q", "-B", f"reland/{branch}", old)
    rc, _ = _git(repo, "merge", "--no-ff", "--no-edit", base, ok=(0, 1))
    try:
        if rc == 0:
            raise RuntimeError("expected a conflict, merge was clean")
        _, out = _git(repo, "diff", "--name-only", "--diff-filter=U", "-z")
        live = sorted(p for p in out.split("\0") if p)
        if live != sorted(v.conflicts):
            raise RuntimeError(f"live conflicts {live} != classified {v.conflicts}")
        for path in v.conflicts:
            side = "--ours" if path.rsplit("/", 1)[-1] in TAKE_PR_SIDE else "--theirs"
            _git(repo, "checkout", side, "--", path)
            _git(repo, "add", "--", path)
        _git(repo, "commit", "-q", "-m",
             f"reland(FU-2048): take real router over FU-447 placeholder in {v.dir}\n\n"
             "router.py: PR side (real surface). service.toml/__init__.py: main side.")
    except Exception:
        _git(repo, "merge", "--abort", ok=(0, 1, 128))
        raise
    _, sha = _git(repo, "rev-parse", "HEAD")
    if push_remote:
        _git(repo, "push", "-q", f"--force-with-lease=refs/heads/{branch}:{old}", push_remote,
             f"HEAD:refs/heads/{branch}")
    return sha.strip()


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--repo", default=".")
    ap.add_argument("--base", default="origin/main")
    ap.add_argument("--prs", required=True,
                    help="TSV of <number>\\t...\\t<headRefName>; heads fetched as refs/pr/<number>")
    ap.add_argument("--apply", action="store_true", help="merge+push the relandable class")
    ap.add_argument("--limit", type=int, default=0, help="max PRs to apply (0 = all)")
    ap.add_argument("--remote", default="origin")
    a = ap.parse_args(argv)

    with open(a.prs, encoding="utf-8") as fh:
        rows = [l.rstrip("\r\n").split("\t") for l in fh if l.strip()]
    if a.apply:  # classify against the freshest main, not a stale fetch
        _git(a.repo, "fetch", "-q", a.remote, "main")
    counts, out, applied = Counter(), [], 0
    for row in rows:
        n, branch = row[0].strip(), row[-1].strip()
        try:
            v = classify(a.repo, a.base, f"refs/pr/{n}")
        except Exception as e:  # noqa: BLE001 -- census must not die on one PR
            v = Verdict("error", missing=[str(e)[:200]])
        counts[v.cls] += 1
        rec = {"pr": int(n), "class": v.cls, "dir": v.dir, "missing": v.missing}
        if a.apply and v.cls == RELANDABLE and (not a.limit or applied < a.limit):
            try:
                rec["relanded_sha"] = reland(a.repo, a.base, f"refs/pr/{n}", branch, v, a.remote)
                applied += 1
            except Exception as e:  # noqa: BLE001
                rec["reland_error"] = str(e)[:300]
        out.append(rec)
    print(json.dumps({"total": len(rows), "classes": dict(counts), "applied": applied,
                      "prs": out}, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
