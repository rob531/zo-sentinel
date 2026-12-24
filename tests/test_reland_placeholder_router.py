"""Two-pole tests for tools/reland_placeholder_router.py (FU-2048).

Pole A: a real router PR stranded behind the FU-447 placeholder on main is
relanded: the merge commit fast-forwards the PR head, takes the PR router and
main's manifest, and merges cleanly into main afterwards.
Pole B: it must leave alone (1) a real router already on main, (2) a PR router
whose `.logic` sibling exists nowhere, and (3) a conflict outside the staged dir.
"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import reland_placeholder_router as rpr  # noqa: E402

SVC = "services/staged/demo_svc"
PLACEHOLDER = ('"""Placeholder router co-emitted with this service\'s manifest so its\n'
               'declared import_path resolves (FU-447)."""\n'
               "from fastapi import APIRouter\n\nrouter = APIRouter()\n")
REAL = "from fastapi import APIRouter\nfrom .logic import f\n\nrouter = APIRouter(prefix='/api')\n"
REAL_NO_LOGIC = "from fastapi import APIRouter\n\nrouter = APIRouter(prefix='/api/x')\n"
TOML_MAIN = 'name = "demo_svc"\n# Emitted by tools/service_decomposer.py.\n'
TOML_PR = 'name = "demo_svc"\n# Emitted by zo_sentinel/publisher/auto_stage.py.\n'


def g(repo: Path, *a: str) -> str:
    return subprocess.run(["git", "-C", str(repo), *a], check=True, capture_output=True,
                          text=True).stdout.strip()


def write(repo: Path, files: dict[str, str]) -> None:
    for rel, body in files.items():
        p = repo / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(body, encoding="utf-8")


def commit(repo: Path, msg: str) -> None:
    g(repo, "add", "-A")
    g(repo, "commit", "-q", "-m", msg)


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    r = tmp_path / "r"
    r.mkdir()
    g(r, "init", "-q", "-b", "main")
    g(r, "config", "user.email", "t@t")
    g(r, "config", "user.name", "t")
    write(r, {"README.md": "x\n"})
    commit(r, "root")
    return r


def stranded(repo: Path, pr_files: dict[str, str], main_files: dict[str, str]) -> str:
    """Branch the PR off root, then land main_files on main. Returns the PR ref."""
    g(repo, "checkout", "-q", "-b", "pr", "main")
    write(repo, pr_files)
    commit(repo, "build router")
    g(repo, "update-ref", "refs/pr/1", "HEAD")
    g(repo, "checkout", "-q", "main")
    write(repo, main_files)
    commit(repo, "scaffold")
    return "refs/pr/1"


def scaffold(router: str = PLACEHOLDER) -> dict[str, str]:
    return {f"{SVC}/router.py": router, f"{SVC}/service.toml": TOML_MAIN, f"{SVC}/__init__.py": ""}


def test_pole_a_placeholder_conflict_is_relanded(repo: Path) -> None:
    head = stranded(repo, {f"{SVC}/router.py": REAL, f"{SVC}/logic.py": "def f(): ...\n",
                           f"{SVC}/service.toml": TOML_PR, f"{SVC}/__init__.py": ""}, scaffold())
    v = rpr.classify(str(repo), "main", head)
    assert v.cls == rpr.RELANDABLE, v
    assert sorted(v.conflicts) == [f"{SVC}/router.py", f"{SVC}/service.toml"]

    old_head = g(repo, "rev-parse", head)
    sha = rpr.reland(str(repo), "main", head, "pr", v, push_remote=None)
    # fast-forward of the PR head, never a rewrite
    assert g(repo, "merge-base", "--is-ancestor", old_head, sha) == ""
    assert g(repo, "show", f"{sha}:{SVC}/router.py") + "\n" == REAL
    assert g(repo, "show", f"{sha}:{SVC}/service.toml") + "\n" == TOML_MAIN
    # and the relanded branch now merges into main with no conflict
    assert rpr.conflicted_paths(str(repo), "main", sha) is None


def test_pole_a_no_relative_import_needs_no_sibling(repo: Path) -> None:
    head = stranded(repo, {f"{SVC}/router.py": REAL_NO_LOGIC, f"{SVC}/service.toml": TOML_PR},
                    scaffold())
    assert rpr.classify(str(repo), "main", head).cls == rpr.RELANDABLE


def test_pole_b_real_router_on_main_is_left_alone(repo: Path) -> None:
    head = stranded(repo, {f"{SVC}/router.py": REAL_NO_LOGIC, f"{SVC}/service.toml": TOML_PR},
                    scaffold(router="from fastapi import APIRouter\nrouter = APIRouter(prefix='/y')\n"))
    v = rpr.classify(str(repo), "main", head)
    assert v.cls == "real_router_on_main"
    with pytest.raises(ValueError):
        rpr.reland(str(repo), "main", head, "pr", v, push_remote=None)


def test_pole_b_missing_logic_sibling_is_left_alone(repo: Path) -> None:
    # The live majority (154/298 on 2026-12-24): router imports a .logic nobody built.
    head = stranded(repo, {f"{SVC}/router.py": REAL, f"{SVC}/service.toml": TOML_PR}, scaffold())
    v = rpr.classify(str(repo), "main", head)
    assert v.cls == "missing_sibling" and v.missing == [".logic"]


def test_pole_b_conflict_outside_staged_dir_is_left_alone(repo: Path) -> None:
    head = stranded(repo, {f"{SVC}/router.py": REAL_NO_LOGIC, "app/main.py": "a = 1\n"},
                    {**scaffold(), "app/main.py": "a = 2\n"})
    assert rpr.classify(str(repo), "main", head).cls == "other_conflict"


def test_clean_merge_is_not_touched(repo: Path) -> None:
    head = stranded(repo, {f"{SVC}/router.py": REAL_NO_LOGIC}, {"other.txt": "y\n"})
    assert rpr.classify(str(repo), "main", head).cls == "clean_merge"


# --- Argon referee holes (QA 2026-12-24): each must be refused -------------------------

def _cls(repo: Path, pr_files: dict[str, str], main_files: dict[str, str] | None = None) -> rpr.Verdict:
    head = stranded(repo, pr_files, main_files or scaffold())
    return rpr.classify(str(repo), "main", head)


def test_hole_from_dot_import_bare_sibling(repo: Path) -> None:
    v = _cls(repo, {f"{SVC}/router.py": "from . import logic\nrouter = None\n"})
    assert v.cls == "missing_sibling" and v.missing == [".logic"]


def test_hole_nested_or_conditional_import(repo: Path) -> None:
    src = "router = None\ndef f():\n    from .logic \\\n        import g\n"
    assert _cls(repo, {f"{SVC}/router.py": src}).cls == "missing_sibling"


def test_hole_parent_relative_import_refused(repo: Path) -> None:
    v = _cls(repo, {f"{SVC}/router.py": "from ..other import h\nrouter = None\n"})
    assert v.cls == "missing_sibling" and v.missing == ["..other"]


def test_hole_absolute_self_import_must_exist(repo: Path) -> None:
    src = "from services.staged.demo_svc.logic import f\nrouter = None\n"
    assert _cls(repo, {f"{SVC}/router.py": src}).cls == "missing_sibling"


def test_hole_real_router_mentioning_marker_is_not_placeholder(repo: Path) -> None:
    real_main = ('"""Placeholder router co-emitted -- replaced by the real one."""\n'
                 "from fastapi import APIRouter\nrouter = APIRouter(prefix='/z')\n")
    v = _cls(repo, {f"{SVC}/router.py": REAL_NO_LOGIC}, scaffold(router=real_main))
    assert v.cls == "real_router_on_main"


def test_hole_semantic_manifest_diff_refused(repo: Path) -> None:
    v = _cls(repo, {f"{SVC}/router.py": REAL_NO_LOGIC,
                    f"{SVC}/service.toml": 'name = "demo_svc"\nprefix = "/api/v1"\n'})
    assert v.cls == "manifest_diff"


def test_hole_nonempty_init_diff_refused(repo: Path) -> None:
    v = _cls(repo, {f"{SVC}/router.py": REAL_NO_LOGIC, f"{SVC}/__init__.py": "X = 1\n"},
             {**scaffold(), f"{SVC}/__init__.py": "Y = 2\n"})
    assert v.cls == "init_diff"


def test_hole_unparseable_router_refused(repo: Path) -> None:
    assert _cls(repo, {f"{SVC}/router.py": "import .logic\n"}).cls == "pr_router_unparseable"


def test_hole_router_without_symbol_refused(repo: Path) -> None:
    assert _cls(repo, {f"{SVC}/router.py": "x = 1\n"}).cls == "pr_router_no_symbol"


def test_hole_nested_dir_refused(repo: Path) -> None:
    sub = f"{SVC}/sub"
    head = stranded(repo, {f"{sub}/router.py": REAL_NO_LOGIC},
                    {f"{sub}/router.py": PLACEHOLDER})
    assert rpr.classify(str(repo), "main", head).cls == "other_conflict"


def test_hole_push_never_recreates_deleted_branch(repo: Path, tmp_path: Path) -> None:
    remote = tmp_path / "remote.git"
    subprocess.run(["git", "init", "-q", "--bare", str(remote)], check=True)
    head = stranded(repo, {f"{SVC}/router.py": REAL_NO_LOGIC, f"{SVC}/service.toml": TOML_PR},
                    scaffold())
    g(repo, "remote", "add", "o", str(remote))
    g(repo, "push", "-q", "o", "main")  # PR branch deliberately absent on the remote
    v = rpr.classify(str(repo), "main", head)
    assert v.cls == rpr.RELANDABLE
    with pytest.raises(RuntimeError):
        rpr.reland(str(repo), "main", head, "pr", v, push_remote="o")
    assert subprocess.run(["git", "-C", str(remote), "rev-parse", "--verify", "-q", "refs/heads/pr"],
                          capture_output=True).returncode != 0
    # and a failed attempt leaves no merge in progress
    assert not (repo / ".git" / "MERGE_HEAD").exists()


def test_push_fast_forwards_existing_branch(repo: Path, tmp_path: Path) -> None:
    remote = tmp_path / "remote.git"
    subprocess.run(["git", "init", "-q", "--bare", str(remote)], check=True)
    head = stranded(repo, {f"{SVC}/router.py": REAL_NO_LOGIC, f"{SVC}/service.toml": TOML_PR},
                    scaffold())
    g(repo, "remote", "add", "o", str(remote))
    g(repo, "push", "-q", "o", "main", f"{head}:refs/heads/pr")
    v = rpr.classify(str(repo), "main", head)
    sha = rpr.reland(str(repo), "main", head, "pr", v, push_remote="o")
    assert g(remote, "rev-parse", "refs/heads/pr") == sha
