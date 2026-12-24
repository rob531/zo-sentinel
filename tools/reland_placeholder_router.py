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
import json
import re
import subprocess
import sys
from collections import Counter
from dataclasses import dataclass, field

MARK = "Placeholder router co-emitted"
STAGED = "services/staged/"
RESOLVABLE = {"router.py", "service.toml", "__init__.py"}
TAKE_PR_SIDE = {"router.py"}
REL_IMPORT = re.compile(r"^\s*from\s+\.([A-Za-z_][\w.]*)?\s+import", re.M)

RELANDABLE = "relandable"


@dataclass
class Verdict:
    cls: str
    dir: str = ""
    conflicts: list[str] = field(default_factory=list)
    missing: list[str] = field(default_factory=list)


def _git(repo: str, *args: str, ok: tuple[int, ...] = (0,)) -> tuple[int, str]:
    p = subprocess.run(["git", "-C", repo, *args], capture_output=True, text=True,
                       encoding="utf-8", errors="replace")
    if p.returncode not in ok:
        raise RuntimeError(f"git {' '.join(args)} rc={p.returncode}: {p.stderr.strip()[:300]}")
    return p.returncode, p.stdout


def _show(repo: str, ref: str, path: str) -> str | None:
    rc, out = _git(repo, "show", f"{ref}:{path}", ok=(0, 128))
    return out if rc == 0 else None


def _names(repo: str, ref: str, d: str) -> set[str]:
    rc, out = _git(repo, "ls-tree", "--name-only", ref, d + "/", ok=(0, 128))
    return {x.rsplit("/", 1)[-1] for x in out.split()} if rc == 0 else set()


def conflicted_paths(repo: str, base: str, head: str) -> list[str] | None:
    """Paths git cannot merge. None = merges cleanly. Uses merge-tree (no worktree touch)."""
    rc, out = _git(repo, "merge-tree", "--write-tree", "--name-only", base, head, ok=(0, 1))
    if rc == 0:
        return None
    paths = []
    for line in out.splitlines()[1:]:
        if not line.strip():
            break
        paths.append(line.strip())
    return paths


def classify(repo: str, base: str, head: str) -> Verdict:
    conflicts = conflicted_paths(repo, base, head)
    if conflicts is None:
        return Verdict("clean_merge")
    dirs = {c.rsplit("/", 1)[0] for c in conflicts}
    names = {c.rsplit("/", 1)[-1] for c in conflicts}
    if (len(dirs) != 1 or not all(c.startswith(STAGED) for c in conflicts)
            or not names <= RESOLVABLE):
        return Verdict("other_conflict", conflicts=conflicts)
    d = next(iter(dirs))
    if "router.py" not in names:
        return Verdict("no_router_conflict", d, conflicts)
    if MARK not in (_show(repo, base, f"{d}/router.py") or ""):
        return Verdict("real_router_on_main", d, conflicts)
    pr_router = _show(repo, head, f"{d}/router.py") or ""
    if MARK in pr_router:
        return Verdict("pr_is_placeholder", d, conflicts)
    have = _names(repo, base, d) | _names(repo, head, d)
    missing = sorted({m.split(".")[0] for m in REL_IMPORT.findall(pr_router)
                      if m and f"{m.split('.')[0]}.py" not in have and m.split(".")[0] not in have})
    if missing:
        return Verdict("missing_sibling", d, conflicts, missing)
    return Verdict(RELANDABLE, d, conflicts)


def reland(repo: str, base: str, head: str, branch: str, v: Verdict, push_remote: str | None) -> str:
    """Merge base into branch resolving v.conflicts; optionally push. Returns new head sha."""
    if v.cls != RELANDABLE:
        raise ValueError(f"refusing to reland class {v.cls}")
    _git(repo, "checkout", "-q", "-B", f"reland/{branch}", head)
    rc, _ = _git(repo, "merge", "--no-ff", "--no-edit", base, ok=(0, 1))
    if rc == 0:
        raise RuntimeError("expected a conflict, merge was clean")
    _, out = _git(repo, "diff", "--name-only", "--diff-filter=U")
    if sorted(out.split()) != sorted(v.conflicts):
        _git(repo, "merge", "--abort")
        raise RuntimeError(f"live conflicts {out.split()} != classified {v.conflicts}")
    for path in v.conflicts:
        side = "--ours" if path.rsplit("/", 1)[-1] in TAKE_PR_SIDE else "--theirs"
        _git(repo, "checkout", side, "--", path)
        _git(repo, "add", "--", path)
    _git(repo, "commit", "-q", "-m",
         f"reland(FU-2048): take real router over FU-447 placeholder in {v.dir}\n\n"
         "router.py: PR side (real surface). service.toml/__init__.py: main side.")
    _, sha = _git(repo, "rev-parse", "HEAD")
    if push_remote:
        _git(repo, "push", "-q", push_remote, f"HEAD:refs/heads/{branch}")
    return sha.strip()


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--repo", default=".")
    ap.add_argument("--base", default="origin/main")
    ap.add_argument("--prs", required=True,
                    help="TSV of <number>\\t<headRefName>; heads must be fetched as refs/pr/<number>")
    ap.add_argument("--apply", action="store_true", help="merge+push the relandable class")
    ap.add_argument("--limit", type=int, default=0, help="max PRs to apply (0 = all)")
    ap.add_argument("--remote", default="origin")
    a = ap.parse_args(argv)

    rows = [l.rstrip("\n").split("\t") for l in open(a.prs, encoding="utf-8") if l.strip()]
    counts, out, applied = Counter(), [], 0
    for row in rows:
        n, branch = row[0], row[-1]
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
