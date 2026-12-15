#!/usr/bin/env python3
"""fire_gate.py -- is it still safe to fire a LATER sha on an EARLIER stage's evidence?

prod-drift-sentinel stages a one-click deploy at a vetted SHA. main keeps moving.
The chairman then wants to know one thing before firing: *would the image built
from today's main differ from the image that was actually verified?*

Until 2026-07-28 that question was answered by a prose rule --
"safe provided compare/<staged>...main is still services/staged-only".
That is a PROXY, and a bad one in both directions:

  * TOO STRICT: tools/, .github/, tests/, docs/ never enter the image. A CI-workflow
    fix landing on main tripped the rule and demanded a full re-verify for a change
    that cannot reach prod. (Observed 2026-07-28T16:51Z: PRs #2180/#2181.)
  * TOO LOOSE IN PRINCIPLE: it says nothing about *why* those paths are safe, so it
    cannot notice when the Dockerfile's COPY list changes underneath it.

This script answers the real question mechanically, and derives the answer FROM THE
DOCKERFILE AT THE STAGED SHA rather than from a hardcoded list, so it cannot go stale
when the COPY list changes.

  exit 0  SAFE   -- no path in the delta can reach the image AND the target sha is
                    not CI-red; fire the later sha.
  exit 1  RESTAGE -- the delta touches the image surface, OR the target sha is CI-RED
                    on the required contexts (sha_green.py); let the sentinel
                    re-verify. A CI-UNKNOWN target never produces this on its own.
  exit 2  ERROR  -- could not establish the answer. Never treat as SAFE.
                    (A probe that cannot evaluate is not a green.)

Usage:
    python tools/fire_gate.py --staged <40-char-sha> [--target main]
                             [--repo rob531/zo-sentinel] [--json]
"""

from __future__ import annotations

import argparse
import base64
import json
import pathlib
import re
import subprocess
import sys

# Paths that change the built artifact or its runtime contract even though they are
# not themselves COPY sources. Kept deliberately short and justified:
#   Dockerfile     -- defines the COPY list itself
#   .dockerignore  -- silently subtracts from every COPY
#   fly.toml       -- release_command (alembic upgrade head), processes, health checks
#   services/active/ -- the promotion surface; app/_spine_generated.py is built from it,
#                     so a change here is intent-drift even before the generated file moves.
#                     This is the FU-102/v64 class (7 modules imported, none COPYed).
ALWAYS_SENSITIVE = ("Dockerfile", ".dockerignore", "fly.toml", "services/active/")

_SHA40 = re.compile(r"[0-9a-f]{40}")
_LOCAL_REMOTE_PREFIXES = ("origin", "upstream")

# Explicitly NOT sensitive: services/staged/ is the builder's scratch surface. Nothing
# there is copied and nothing there is imported until a promotion moves it to active.
EXPLICITLY_INERT = ("services/staged/",)


def _gh(args: list[str]) -> str:
    proc = subprocess.run(
        ["gh", *args], capture_output=True, text=True, encoding="utf-8", errors="replace"
    )
    if proc.returncode != 0:
        raise RuntimeError(f"gh {' '.join(args)} failed rc={proc.returncode}: {proc.stderr.strip()[:400]}")
    return proc.stdout


def fetch_dockerfile(repo: str, sha: str) -> str:
    raw = _gh(["api", f"repos/{repo}/contents/Dockerfile?ref={sha}", "--jq", ".content"])
    b64 = "".join(raw.split())
    if not b64:
        raise RuntimeError(f"empty Dockerfile at {sha}")
    return base64.b64decode(b64).decode("utf-8", "replace")


def copy_sources(dockerfile: str) -> list[str]:
    """Every source operand of every COPY, honouring backslash line continuations.

    `COPY --from=x` stages are ignored for source purposes: their inputs come from a
    previous build stage, not from the git tree, so a repo path cannot change them.
    """
    # splice continuations
    spliced = re.sub(r"\\\s*\n\s*", " ", dockerfile)
    sources: list[str] = []
    for line in spliced.splitlines():
        s = line.strip()
        if not re.match(r"(?i)^copy\b", s):
            continue
        toks = s.split()[1:]
        if any(t.startswith("--from=") for t in toks):
            continue
        toks = [t for t in toks if not t.startswith("--")]
        if len(toks) < 2:
            continue
        sources.extend(toks[:-1])  # last operand is the destination
    return sources


def build_surface(sources: list[str]) -> tuple[set[str], set[str]]:
    """Split COPY sources into exact-file matches and directory prefixes."""
    files: set[str] = set()
    prefixes: set[str] = set()
    for src in sources:
        p = src.lstrip("./").rstrip("/")
        if not p or p == ".":
            prefixes.add("")  # COPY . -- the whole tree is the surface
            continue
        if "." in p.rsplit("/", 1)[-1]:
            files.add(p)  # looks like a file
        else:
            prefixes.add(p + "/")
    return files, prefixes


def classify(path: str, files: set[str], prefixes: set[str]) -> str | None:
    for inert in EXPLICITLY_INERT:
        if path.startswith(inert):
            return None
    if path in files:
        return "COPY (exact file)"
    for pre in sorted(prefixes, key=len, reverse=True):
        if pre == "" or path.startswith(pre):
            return f"COPY (dir {pre or '.'})"
    for sensitive in ALWAYS_SENSITIVE:
        if path == sensitive or path.startswith(sensitive):
            return f"build/runtime contract ({sensitive})"
    return None


# GitHub caps compare responses at 300 files. Past that the `files` array is SILENTLY
# TRUNCATED -- the response still looks well-formed and still returns 200. A surface
# audit computed from a truncated file list would return SAFE while never having seen
# the path that mattered, and its exit code is indistinguishable from a real SAFE. So
# a truncated API answer is never a verdict. (2026-07-29, FU-160.)
#
# THAT GUARD FIRED FOR REAL on 2026-08-01T10:52Z: staged ae71dafd vs main 0905b4d4 was
# 325 files, of which the API showed 300. The cap truncates in SORTED order, so the 25
# it hid were the alphabetic tail -- `threat_intel_ingestor.py`, `tools/*`, `zo_sentinel/*`.
#
# Read the outcome carefully, because it is the opposite of the intuitive one. Audited
# uncapped, all 325 are OFF the COPY surface and the verdict is SAFE -- the SAME verdict
# the truncated list would have produced. So the guard did not save a wrong answer this
# time. It is still right, and this is the whole point: the truncated read would have
# been correct BY LUCK, and nothing in its output distinguishes lucky from sound. The
# hidden 25 sit in the alphabetic tail, which is exactly where a new root-level module
# would land -- `threat_intel_ingestor.py` LOOKS copyable and simply is not in this
# Dockerfile's 45-file COPY list. Next time the tail could hold one that is.
#
# But erroring is a RESTRICTION, and the question is answerable: `git diff --name-only
# A...B` in a local clone has no cap and uses the same three-dot merge-base semantics
# as the compare API. So the cap is now a SOURCE SWITCH, not a dead end (R7, prefer
# RECOVERY over RESTRICTION):
#
#     API answers  -> use it        (files_source="github-compare")
#     API capped   -> use local git (files_source="local-git")
#     both fail    -> ERROR exit 2  (unchanged; a probe that cannot evaluate is not a green)
#
# The ERROR path is deliberately KEPT REACHABLE -- when no local clone holds both
# objects there is still no answer, and inventing one is the failure this guards.
# Every verdict now NAMES which source answered, in both output modes, so a future
# widening of the fallback can never be mistaken for a silencing (FU-218's lesson:
# an audit must say which store answered).
COMPARE_FILES_CAP = 300


def resolve_head(repo: str, target: str) -> str:
    """Resolve --target to a concrete 40-char sha BEFORE comparing against it.

    Resolving first, then comparing against the resolved sha, closes two defects:

      * STALE REPORTED HEAD. The previous implementation read the head off the LAST
        COMMIT OF PAGE ONE of the paginated compare. Compare pages commits 100 at a
        time, so any delta over 100 commits reported the 100th commit as "the target
        head". Measured 2026-07-29T04:4xZ on a 124-commit delta: page 1 ended at
        c1d9917e (01:20Z) while main was actually 77fd0b1b (02:38Z). The VERDICT was
        unaffected -- the files union across pages is complete -- but every artifact
        recording "target main @ <sha>" recorded a commit that was not the head, and
        that sha is the evidence a human reads before firing prod.
      * TOCTOU. Naming and judging the same sha means the verdict still refers to a
        real tree even if main advances mid-run.
    """
    attempts = [target]
    if not _SHA40.fullmatch(target) and "/" in target:
        remote, _, branch = target.partition("/")
        if branch and remote in _LOCAL_REMOTE_PREFIXES:
            attempts.append(branch)

    last: Exception | None = None
    for attempt in attempts:
        try:
            sha = _gh(["api", f"repos/{repo}/commits/{attempt}", "--jq", ".sha"]).strip()
        except Exception as exc:  # noqa: BLE001 -- retried below, re-raised if last
            last = exc
            continue
        if re.fullmatch(r"[0-9a-f]{40}", sha):
            if attempt != target:
                print(
                    f"note     : --target {target!r} is a LOCAL remote-tracking ref; "
                    f"GitHub knows the branch as {attempt!r}. Resolved against {attempt!r}.",
                    file=sys.stderr,
                )
            return sha
        last = RuntimeError(
            f"could not resolve --target {attempt!r} to a sha (got {sha!r})"
        )

    raise last if last else RuntimeError(f"could not resolve --target {target!r}")


def _git(repo_path: str, args: list[str]) -> str:
    proc = subprocess.run(
        ["git", "-C", repo_path, *args],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
    )
    if proc.returncode != 0:
        raise RuntimeError(
            f"git -C {repo_path} {' '.join(args)} failed rc={proc.returncode}: "
            f"{proc.stderr.strip()[:400]}"
        )
    return proc.stdout


def _default_repo_path() -> str:
    """The clone this script itself lives in -- tools/fire_gate.py -> repo root."""
    return str(pathlib.Path(__file__).resolve().parent.parent)


def changed_files_git(repo_path: str, staged: str, target_sha: str) -> tuple[list[str], int]:
    """Uncapped file list from a local clone.

    `git diff --name-only A...B` is THREE-DOT (diff against the merge base), which is
    the same semantics GitHub's `compare/A...B` uses -- so this is a drop-in answer to
    the same question, not a different one. Two-dot would silently answer a different
    question whenever the branches had diverged.

    Both objects must already be present. This deliberately does NOT fetch: a gate that
    mutates the tree it is reading is how a shared worktree gets re-pointed underneath a
    sibling lane. If an object is missing, that is an ERROR for the caller to resolve.
    """
    for sha in (staged, target_sha):
        _git(repo_path, ["cat-file", "-e", f"{sha}^{{commit}}"])
    out = _git(repo_path, ["diff", "--name-only", f"{staged}...{target_sha}"])
    uniq = sorted({ln.strip() for ln in out.splitlines() if ln.strip()})
    n = _git(repo_path, ["rev-list", "--count", f"{staged}..{target_sha}"]).strip()
    return uniq, int(n or 0)


def changed_files(
    repo: str, staged: str, target_sha: str, repo_path: str | None = None
) -> tuple[list[str], int, str]:
    """Returns (files, commit_count, source). `source` is part of the verdict."""
    out = _gh(["api", f"repos/{repo}/compare/{staged}...{target_sha}", "--paginate"])
    # --paginate concatenates JSON documents; merge the file lists across ALL of them.
    decoder, idx, files, total = json.JSONDecoder(), 0, [], 0
    while idx < len(out):
        while idx < len(out) and out[idx].isspace():
            idx += 1
        if idx >= len(out):
            break
        doc, idx = decoder.raw_decode(out, idx)
        total = doc.get("total_commits", total) or total
        files.extend(f["filename"] for f in doc.get("files") or [])
    uniq = sorted(set(files))
    if len(uniq) < COMPARE_FILES_CAP:
        return uniq, total, "github-compare"

    # Capped -> the API cannot answer. Measured 2026-08-01: paging the compare endpoint
    # does NOT lift this. per_page=100 returned 300 files on page 1 and a degenerate
    # 1-file array on pages 2..6, for a distinct total of exactly 300 against a true
    # 325. So pagination is not the fix; a local clone is.
    capped_msg = (
        f"compare returned {len(uniq)} files, at or over the GitHub cap of "
        f"{COMPARE_FILES_CAP} -- the API file list is truncated"
    )
    path = repo_path or _default_repo_path()
    try:
        g_files, g_total = changed_files_git(path, staged, target_sha)
    except Exception as exc:  # noqa: BLE001
        raise RuntimeError(
            f"{capped_msg}, and the local fallback at {path} could not answer either "
            f"({exc}). The image surface cannot be audited. Re-stage at a newer sha "
            f"rather than firing."
        ) from exc
    if len(g_files) < len(uniq):
        # A fallback that sees LESS than the truncated API answer is not a fallback.
        raise RuntimeError(
            f"{capped_msg}, and the local clone at {path} returned only "
            f"{len(g_files)} files -- fewer than the truncated API list. Refusing to "
            f"audit on the smaller of two incomplete answers."
        )
    return g_files, g_total or total, f"local-git ({path})"


# --------------------------------------------------------------------------- CI
# THE TARGET SHA'S CI VERDICT. Until 2026-08-05 this question was asked in PROSE
# only: ops/host/deploy_prod.ps1 `.PARAMETER Sha` says "Must be a CI-green
# origin/main commit", and nothing anywhere executed that sentence. `sha_green.py`
# was written for precisely this question after the 2026-07-30T19:2xZ incident in
# which the ad-hoc greenness query was pointed at /commits/<sha>/status -- a
# surface on which all 7 required contexts read ABSENT, with nothing erroring --
# and then it sat at 20,406 bytes with ZERO callers until the improvement loop's
# dark-tool census selected it (cycle-0006). A precondition that lives only in a
# docstring is exactly the failure this apparatus exists to remove.
#
# This is NOT a new gate. It is the EXISTING precondition, moved out of a sentence
# and into the code that computes the fire decision. And it is deliberately
# ASYMMETRIC, because a symmetric one would be a gate that can stall the pipe:
#
#   sha_green RED (rc=1)     -> RESTAGE. Firing a CI-red sha was never permitted,
#                               by any reading, so this forecloses nothing that was
#                               previously allowed.
#   sha_green UNKNOWN (rc=2) -> VERDICT UNCHANGED, reported loudly. Unknown is not
#                               red (R6). An instrument that cannot answer must not
#                               convert into a blocker (R7) -- that is how gates
#                               that "can only go red" get built, and this repo has
#                               paid for several.
#   sha_green unavailable    -> identical to UNKNOWN. Never a block, never a silent
#                               pass, and it always says which of the two it was.
#
# --no-ci exists so the delta question stays answerable when GitHub is unreachable:
# recovery over restriction. It prints that it was used; a skip is never a pass.


def target_ci(repo: str, sha: str, branch: str = "main") -> dict:
    """Ask sha_green whether `sha` is green on the REQUIRED contexts.

    Never raises: an exception here would turn an advisory signal into an outage of
    the delta check, which is the opposite of the point.
    """
    try:
        here = str(pathlib.Path(__file__).resolve().parent)
        if here not in sys.path:
            sys.path.insert(0, here)
        from sha_green import judge, resolve_required
        resolve_required(repo, branch)
        res = judge(repo, sha)
        return {"verdict": res["verdict"], "rc": res["rc"],
                "detail": str(res.get("detail", ""))[:400], "source": "sha_green.judge"}
    except Exception as exc:  # noqa: BLE001
        return {"verdict": "UNKNOWN", "rc": 2,
                "detail": f"sha_green could not be consulted: {exc}",
                "source": "unavailable"}


def apply_ci(verdict: str, ci: dict) -> tuple[str, bool]:
    """Fold the CI verdict into the delta verdict. Pure, so it is testable without
    a network, and so the asymmetry above is one readable expression rather than a
    condition scattered through main()."""
    if verdict == "SAFE" and ci.get("rc") == 1:
        return "RESTAGE", True
    return verdict, False



# ------------------------------------------------------------------ OWNERSHIP
# WHO RUNS THE MIGRATION, not what shape it is. `migration_content_class` grades the
# SQL SHAPE and prints ADVISORY ONLY on its own output; it has no idea which role
# executes the statement. Those are two different questions:
#
#     content class  = is this change SAFE?      (shape)
#     owner  probe   = is this change PERMITTED? (grantee)
#
# fly.toml overrides DATABASE_URL with $OWNER_DATABASE_URL for the release command
# (role `mcplookup`, since FU-235 option (D) / #2775). A migration targeting a table
# that role does not own makes `release_command = "alembic upgrade head"` abort with
# `must be owner of table ...` -- the v61/v67 failure mode, on a candidate every
# other gate calls green. Nothing in the 8 verification gates, in this file, or in
# accept_gate asked that question before 2026-09-15.
#
# `migration_owner_probe.py` was built 2026-09-14 to answer it and then sat at
# 19,293 bytes with ZERO callers: `rule_echo --blast migration_owner_probe` returned
# the tool's own file and one task prompt. That is the SAME situation `sha_green.py`
# was in above -- 20,406 bytes, zero callers, selected by a dark-tool census -- one
# tool later. A precondition reachable only from a paragraph is not a precondition,
# and this lane has now written that sentence about itself twice.
#
# ASYMMETRIC, for the same reasons spelled out for CI above:
#
#   owner RED (rc=1)      -> RESTAGE. Firing a migration the release role cannot run
#                            was never permitted -- the release command aborts and
#                            takes the deploy with it -- so this forecloses nothing
#                            that previously worked.
#   owner UNKNOWN (rc=2)  -> VERDICT UNCHANGED, reported loudly. Unknown is not red
#                            (R6). An instrument that cannot reach the DB must not
#                            convert into a blocker (R7).
#   probe unavailable     -> identical to UNKNOWN. Never a block, never a silent
#                            pass, and it always says which of the two it was.
#   no migration in delta -> NOT ENGAGED, and said so explicitly. A Class A delta has
#                            no input to this question, so the verdict path is
#                            byte-identical to before this block existed. A skip is
#                            never a pass (R3).
#
# --no-owner-probe exists so the delta question stays answerable when the DB or Fly
# is unreachable: recovery over restriction. It prints that it was used.

# The probe is tower-local (`_tools\` is not a git repo), so it is resolved by path
# and invoked as a subprocess rather than imported. Absent -> UNKNOWN, never a pass.
OWNER_PROBE_PATHS = (
    pathlib.Path(r"D:\zo\Zocomputer Agents\_tools\migration_owner_probe.py"),
    pathlib.Path(__file__).resolve().parent / "migration_owner_probe.py",
)


def migration_paths_in_delta(changed: list[str]) -> list[str]:
    """Which delta paths are migration revisions. Engagement condition for the probe."""
    out = []
    for p in changed:
        q = p.replace("\\", "/")
        if q.startswith("migrations/versions/") and q.endswith(".py"):
            out.append(p)
    return out


def resolve_owner_probe() -> pathlib.Path | None:
    for cand in OWNER_PROBE_PATHS:
        try:
            if cand.is_file():
                return cand
        except OSError:
            continue
    return None


def migration_owner(repo_path: str, prod_sha: str, cand_sha: str,
                    changed: list[str]) -> dict:
    """Ask migration_owner_probe whether the RELEASE ROLE may run the delta's migrations.

    Never raises: an exception here would turn an advisory signal into an outage of
    the delta check, which is the opposite of the point.
    """
    migs = migration_paths_in_delta(changed)
    if not migs:
        return {"verdict": "NOT-ENGAGED", "rc": None, "source": "no-migration-in-delta",
                "detail": "no migrations/versions/*.py in the delta, so the release "
                          "role has nothing new to execute", "migrations": []}
    probe = resolve_owner_probe()
    if probe is None:
        return {"verdict": "UNKNOWN", "rc": 2, "source": "unavailable",
                "detail": "migration_owner_probe.py not found at any known path",
                "migrations": migs}
    try:
        proc = subprocess.run(
            [sys.executable, str(probe), "--repo", repo_path,
             "--prod-sha", prod_sha, "--candidate-sha", cand_sha, "--json"],
            capture_output=True, text=True, timeout=180,
        )
        rc = proc.returncode
        verdict = {0: "GREEN", 1: "RED", 2: "UNKNOWN"}.get(rc, "UNKNOWN")
        tail = ((proc.stdout or "") + (proc.stderr or "")).strip()
        return {"verdict": verdict, "rc": rc if rc in (0, 1, 2) else 2,
                "source": str(probe), "detail": tail[-600:], "migrations": migs}
    except Exception as exc:  # noqa: BLE001
        return {"verdict": "UNKNOWN", "rc": 2, "source": "unavailable",
                "detail": f"migration_owner_probe could not be consulted: {exc}",
                "migrations": migs}


def apply_owner(verdict: str, owner: dict) -> tuple[str, bool]:
    """Fold the ownership verdict into the delta verdict. Pure, so it is testable
    without a database, and so the asymmetry above is one readable expression."""
    if verdict == "SAFE" and owner.get("rc") == 1:
        return "RESTAGE", True
    return verdict, False



# ------------------------------------------------------------------ BOOT PROOF
# HAS THIS IMAGE-REACHING CODE EVER BEEN PROVEN TO BUILD AND BOOT, not just to
# parse. Nothing in the 8 verification gates builds an image: `dockerfile-copy-list`
# is twelve pytest text assertions over COPY tokens, and `smoke-ladder` Tier 4
# imports app.main without ever RUNNING its lifespan. The only thing in this repo
# that runs `docker build` is deploy-compat.yml, `cron: 0 8 * * 1` -- weekly.
#
# v97 (2026-09-22) is the measured cost. Its Dockerfile blob was BYTE-IDENTICAL to
# the last build, so the blob comparison this file's callers were told to make said
# nothing; the image could not boot (`ModuleNotFoundError: attestation_refresher`
# raised INSIDE the lifespan), the release was rolled back four minutes later, and
# prod sat 82 commits behind for another day.
#
# `boot_proof.py` was built 2026-09-23T11:35Z to answer this and recorded its own
# gap in the same breath: "NO CALLER ON THE FIRE PATH ... reachable (unblock) and
# named (staged file, ledger FU-522), which is strictly better than a dark tower
# script." Strictly better is not wired. At 19:57Z the same day it returned
# UNATTESTED rc=1 on a candidate that was 8/8 PASS, 0 skipped, and CI-GREEN on all
# 8 required contexts -- caught only because a human-read paragraph said to run it.
# That is the third time this lane has written that a precondition reachable only
# from a paragraph is not a precondition. This is the fix, in the same host and the
# same shape as the OWNERSHIP fold above.
#
# ASYMMETRIC, on the same reasoning as CI and OWNERSHIP:
#
#   boot UNATTESTED (rc=1) -> RESTAGE. This is a DEFINITE reading, not an absence of
#                             one: the probe positively established that no
#                             successful deploy-compat run covers this surface. The
#                             remediation is $0 and ~50s (`gh workflow run
#                             deploy-compat.yml`), so this is recovery, not
#                             restriction (R7) -- it names a cure rather than a wall.
#   boot UNKNOWN (rc=2)    -> VERDICT UNCHANGED, reported loudly. No gh, no runs in
#                             the window, no Dockerfile. Unknown is not red (R6).
#   probe unavailable      -> identical to UNKNOWN. Never a block, never a silent
#                             pass, and it always says which of the two it was.
#
# There is no NOT-ENGAGED branch: EVERY fire builds an image, so unlike the
# ownership question this one always has an input. --no-boot-proof exists for an
# unreachable GitHub and always prints that it was used (a skip is not a pass, R3).

BOOT_PROOF_PATHS = (
    pathlib.Path(r"D:\zo\Zocomputer Agents\_tools\boot_proof.py"),
    pathlib.Path(__file__).resolve().parent / "boot_proof.py",
)


def resolve_boot_proof() -> "pathlib.Path | None":
    for cand in BOOT_PROOF_PATHS:
        try:
            if cand.is_file():
                return cand
        except OSError:
            continue
    return None


def boot_proof(repo_path: str, cand_sha: str) -> dict:
    """Ask boot_proof whether cand_sha's image-reaching surface has been BUILT AND BOOTED.

    Never raises, for the same reason migration_owner does not: an exception here
    would turn an advisory signal into an outage of the delta check.
    """
    probe = resolve_boot_proof()
    if probe is None:
        return {"verdict": "UNKNOWN", "rc": 2, "source": "unavailable",
                "detail": "boot_proof.py not found at any known path"}
    try:
        proc = subprocess.run(
            [sys.executable, str(probe), "--candidate", cand_sha,
             "--worktree", repo_path],
            capture_output=True, text=True, timeout=240,
        )
        rc = proc.returncode
        verdict = {0: "PROVEN", 1: "UNATTESTED", 2: "UNKNOWN"}.get(rc, "UNKNOWN")
        tail = ((proc.stdout or "") + (proc.stderr or "")).strip()
        return {"verdict": verdict, "rc": rc if rc in (0, 1, 2) else 2,
                "source": str(probe), "detail": tail[-900:]}
    except Exception as exc:  # noqa: BLE001
        return {"verdict": "UNKNOWN", "rc": 2, "source": "unavailable",
                "detail": f"boot_proof could not be consulted: {exc}"}


def apply_boot(verdict: str, boot: dict) -> "tuple[str, bool]":
    """Fold the boot verdict into the delta verdict. Pure, so it is testable without
    GitHub, and so the asymmetry above is one readable expression."""
    if verdict == "SAFE" and boot.get("rc") == 1:
        return "RESTAGE", True
    return verdict, False



# ------------------------------------------------------- CLASS (A/B) + CLASS-B AUTHORITY
# IS THIS A CLASS-B DEPLOY, and if so, is the `prod_deploy_class_b` clause ACTUALLY
# CLEARED. Until this fold existed the clause was INERT at the fire path -- prose-only
# since 2026-09-01 (authority.json's own `the_remaining_wiring` note lines 267-268 +
# THE_HONEST_CAVEAT line 312: "the clause has NEVER been run through the mechanism").
# deploy_prod.ps1 fires on `prod_deploy_fire`, which is delegated and granted, so
# authority.py `may()` short-circuits ALLOWED before the class_b clause is ever
# dispatched; nothing on the fire path computed the migration class or consulted
# `may('prod_deploy_class_b')`. That is the FU-182 / FU-973 "permission no code reads"
# defect -- the exact shape of the OWNERSHIP, BOOT and CI gaps this file already closed,
# one clause later.
#
# CLASS is MECHANICAL and is the SKILL's own rule (step 6): the `migrations` tree OBJECT
# at the running/baseline sha vs the candidate.
#     identical -> Class A. `alembic upgrade head` is a no-op, the moat schema/data is
#                  untouched, rollback is a pure image swap. This gate has NO input ->
#                  NOT-ENGAGED, and the verdict path is byte-identical to before this
#                  block existed (a skip is never a pass, R3).
#     differ    -> Class B. fly.toml `release_command = "alembic upgrade head"` applies
#                  a migration against the moat; there is no true Fly rollback. This is
#                  the ATTENDED IRREVERSIBLE EDGE, and authority.json routes it
#                  ESCALATE-ONLY / PEER-CLEARABLE.
#
# The class tree sha is read AUTHORITATIVELY from the GitHub trees API, NOT from the
# shallow lane clone: local `rev-parse <sha>:migrations` on a shallow graft can return a
# WRONG-BUT-PLAUSIBLE object, not merely an empty one (FU-666, measured 2026-10-30). An
# unreachable API is UNKNOWN, never "Class A".
#
# DELIBERATELY STRICTER THAN THE R6 "UNKNOWN IS NOT RED" CONVENTION the three folds above
# use -- and the asymmetry is the opposite one on purpose:
#
#   Class B + authority ALLOWED (rc=0) -> VERDICT UNCHANGED. The clause cleared through
#                               the mechanism (peer-ref cited); proceed on the other folds.
#   Class B + authority BLOCKED (rc=1) -> RESTAGE. Firing a Class-B deploy without the
#                               cleared clause was NEVER permitted by authority.json, so
#                               this forecloses nothing that previously worked.
#   Class B + authority UNKNOWN (rc=2 / unavailable) -> RESTAGE, reported loudly. This is
#                               the deliberate deviation: for the three folds above the
#                               PRIOR behaviour on UNKNOWN was "proceed", so UNKNOWN-is-
#                               not-red preserved it; here the PRIOR behaviour was NO GATE
#                               AT ALL (fail-open on the irreversible edge). A Class-B
#                               fire requires a POSITIVE clearance -- absence of one is
#                               not a licence. authority.py is tower-local and normally
#                               present; its absence is a reason to re-stage, not to fire
#                               a migration blind. --no-class-gate exists for the genuine
#                               GitHub-trees-unreachable recovery case and always prints
#                               that it was used (a skip is never a pass).
#   Class A (any authority)    -> NOT-ENGAGED. No migration applies; nothing to clear.
#
# authority.py is tower-local (`_tools\` is not a git repo), resolved by path and invoked
# as a subprocess rather than imported. Absent -> UNKNOWN -> (for Class B) RESTAGE.
AUTHORITY_PATHS = (
    pathlib.Path(r"D:\zo\Zocomputer Agents\_tools\authority.py"),
    pathlib.Path(__file__).resolve().parent / "authority.py",
)
DECOUPLE_PLANNER_PATHS = (
    pathlib.Path(r"D:\zo\Zocomputer Agents\_tools\decoupled_release_plan.py"),
    pathlib.Path(__file__).resolve().parent / "decoupled_release_plan.py",
)


def migration_tree_sha(repo: str, sha: str) -> str | None:
    """The `migrations` subtree OBJECT sha at `sha`, read from the GitHub trees API.

    Authoritative (not the shallow lane clone): FU-666 measured a shallow graft return
    a wrong-but-plausible object for `rev-parse <sha>:migrations`. Returns None only when
    the tree has no top-level `migrations` entry; raises on an unreachable API so the
    caller can map it to UNKNOWN rather than silently to "no migrations".
    """
    raw = _gh(["api", f"repos/{repo}/git/trees/{sha}", "--jq",
               '.tree[]|select(.path=="migrations").sha'])
    s = raw.strip()
    return s or None


def migration_class(repo: str, baseline: str, head: str) -> dict:
    """Class A (migrations tree identical) vs Class B (differ), read authoritatively.

    Never raises: an exception becomes UNKNOWN, exactly as the other probes do."""
    try:
        base_tree = migration_tree_sha(repo, baseline)
        head_tree = migration_tree_sha(repo, head)
    except Exception as exc:  # noqa: BLE001
        return {"klass": "UNKNOWN", "source": "unavailable",
                "detail": f"migrations tree could not be read from the GitHub API: {exc}",
                "baseline_tree": None, "head_tree": None}
    klass = "A" if base_tree == head_tree else "B"
    return {"klass": klass, "source": "github-trees",
            "detail": f"migrations tree {base_tree} @baseline vs {head_tree} @head",
            "baseline_tree": base_tree, "head_tree": head_tree}


def resolve_authority() -> "pathlib.Path | None":
    for cand in AUTHORITY_PATHS:
        try:
            if cand.is_file():
                return cand
        except OSError:
            continue
    return None


def class_b_authority(peer_ref: str | None) -> dict:
    """Ask authority.py whether `prod_deploy_class_b` is ALLOWED (optionally citing a
    peer-ref). Never raises: an exception becomes UNKNOWN."""
    tool = resolve_authority()
    if tool is None:
        return {"verdict": "UNKNOWN", "rc": 2, "source": "unavailable",
                "detail": "authority.py not found at any known path"}
    argv = [sys.executable, str(tool), "--may", "prod_deploy_class_b"]
    if peer_ref:
        argv += ["--peer-ref", peer_ref]
    try:
        proc = subprocess.run(argv, capture_output=True, text=True, timeout=120)
        rc = proc.returncode
        verdict = {0: "ALLOWED", 1: "BLOCKED", 2: "UNKNOWN"}.get(rc, "UNKNOWN")
        tail = ((proc.stdout or "") + (proc.stderr or "")).strip()
        return {"verdict": verdict, "rc": rc if rc in (0, 1, 2) else 2,
                "source": str(tool), "detail": tail[-600:]}
    except Exception as exc:  # noqa: BLE001
        return {"verdict": "UNKNOWN", "rc": 2, "source": "unavailable",
                "detail": f"authority.py could not be consulted: {exc}"}


def resolve_decouple_planner() -> "pathlib.Path | None":
    for cand in DECOUPLE_PLANNER_PATHS:
        try:
            if cand.is_file():
                return cand
        except OSError:
            continue
    return None


def eval_decouple_plan(repo_path: str, prod_sha: str, target_sha: str) -> dict:
    """Ask decoupled_release_plan whether migrations/ may be safely pinned to prod_sha.
    Fail-closed on error or missing tool."""
    tool = resolve_decouple_planner()
    if tool is None:
        return {
            "overall_migration_content_class": "UNKNOWN",
            "class_a_decouple": {"eligible": False, "blockers": ["PLANNER_UNAVAILABLE"]},
            "error": "decoupled_release_plan.py not found",
        }
    try:
        proc = subprocess.run(
            [sys.executable, str(tool), "--repo", repo_path,
             "--prod-sha", prod_sha, "--target-sha", target_sha, "--json"],
            capture_output=True, text=True, timeout=180,
        )
        if proc.returncode != 0:
            return {
                "overall_migration_content_class": "UNKNOWN",
                "class_a_decouple": {"eligible": False, "blockers": [f"PLANNER_RC_{proc.returncode}"]},
                "error": (proc.stderr or proc.stdout or "")[-400:],
            }
        return json.loads(proc.stdout)
    except Exception as exc:  # noqa: BLE001
        return {
            "overall_migration_content_class": "UNKNOWN",
            "class_a_decouple": {"eligible": False, "blockers": ["PLANNER_EXCEPTION"]},
            "error": str(exc),
        }


def apply_decouple(
    verdict: str,
    mclass: dict,
    plan: dict,
    *,
    requested: bool,
) -> "tuple[str, bool, bool, str]":
    """Pure decision helper for `--decouple-class-a`. Fail-closed!
    Returns (verdict, decoupled_to_class_a, restaged_by_decouple, detail)."""
    if not requested or mclass.get("klass") != "B":
        return verdict, False, False, "not-engaged"
    ca = plan.get("class_a_decouple") if isinstance(plan, dict) else None
    eligible = isinstance(ca, dict) and ca.get("eligible") is True
    if not eligible or (isinstance(plan, dict) and plan.get("error")):
        blockers = (ca or {}).get("blockers") if isinstance(ca, dict) else ["INVALID_PLAN"]
        return "RESTAGE", False, True, f"REFUSED Class-A decouple (fail-closed): {blockers}"
    return verdict, True, False, "ELIGIBLE: migrations/ safe to pin to prod_sha; alembic upgrade head is a no-op"


def apply_class(verdict: str, mclass: dict, auth: dict) -> "tuple[str, bool]":
    """Fold the class + class-B authority into the delta verdict. Pure, so it is testable
    without a network, and so the stricter asymmetry above is one readable expression.

    Class A, or the class itself UNKNOWN -> no change (an unknowable class is not a
    positive Class-B finding, and re-staging on it would stall the pipe on every API
    hiccup). Only a POSITIVE Class-B reading without a POSITIVE authority ALLOWED forces
    a RESTAGE."""
    if mclass.get("klass") != "B":
        return verdict, False
    if verdict != "SAFE":
        return verdict, False
    if auth.get("rc") == 0:  # ALLOWED
        return verdict, False
    return "RESTAGE", True  # Class B, not positively cleared (BLOCKED or UNKNOWN)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--staged", required=True, help="the vetted/staged SHA (40 chars)")
    ap.add_argument("--target", default="main")
    ap.add_argument("--repo", default="rob531/zo-sentinel")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--no-ci", action="store_true", dest="no_ci",
                    help="skip the target sha's CI verdict (sha_green). The\n"
                         "delta question stays answerable when GitHub is\n"
                         "unreachable; the output always says the check was skipped.")
    ap.add_argument("--no-boot-proof", action="store_true", dest="no_boot",
                    help="skip the BOOT PROOF probe. The delta question stays\n"
                         "answerable when GitHub is unreachable; the output\n"
                         "always says the check was skipped.")
    ap.add_argument("--no-owner-probe", action="store_true", dest="no_owner",
                    help="skip the migration OWNERSHIP probe. The delta question\n"
                         "stays answerable when the prod DB is unreachable; the\n"
                         "output always says the check was skipped.")
    ap.add_argument("--peer-ref", default=None, dest="peer_ref",
                    help="peer-decision slug cited to authority.py for the\n"
                         "prod_deploy_class_b clause on a Class-B target.")
    ap.add_argument("--decouple-class-a", action="store_true", dest="decouple_class_a",
                    help="when Class B is held only by an uncoupled migration, consult\n"
                         "decoupled_release_plan.py; if eligible=true, allow Class-A deploy\n"
                         "with migrations/ pinned to --staged (fail-closed on coupling/error).")
    ap.add_argument("--no-class-gate", action="store_true", dest="no_class",
                    help="skip the CLASS-B AUTHORITY gate. The delta question stays\n"
                         "answerable when the GitHub trees API is unreachable; the\n"
                         "output always says the check was skipped. A Class-B fire\n"
                         "skipped here is UNPROVEN, never cleared.")
    ap.add_argument(
        "--repo-path", default=None, dest="repo_path",
        help="local clone used ONLY when the compare API caps out; "
             "defaults to the clone this script lives in",
    )
    a = ap.parse_args()

    try:
        dockerfile = fetch_dockerfile(a.repo, a.staged)
        srcs = copy_sources(dockerfile)
        if not srcs:
            raise RuntimeError("parsed ZERO COPY sources -- refusing to call anything safe")
        files, prefixes = build_surface(srcs)
        head = resolve_head(a.repo, a.target)
        changed, ncommits, src = changed_files(a.repo, a.staged, head, a.repo_path)
    except Exception as exc:  # noqa: BLE001
        print(f"FIRE-GATE ERROR: {exc}", file=sys.stderr)
        print("verdict=ERROR -- do NOT read this as SAFE; re-run or let the sentinel re-verify.")
        return 2

    if a.no_class:
        mclass = {"klass": "SKIPPED", "source": "skipped",
                  "detail": "--no-class-gate: the migration class was NOT computed",
                  "baseline_tree": None, "head_tree": None}
    else:
        mclass = migration_class(a.repo, a.staged, head)

    decouple_plan = {}
    decouple_detail = "not-engaged"
    decoupled_to_class_a = False
    restaged_by_decouple = False
    if a.decouple_class_a and mclass.get("klass") == "B":
        decouple_plan = eval_decouple_plan(a.repo_path or _default_repo_path(), a.staged, head)
        _, decoupled_to_class_a, restaged_by_decouple, decouple_detail = apply_decouple(
            "SAFE", mclass, decouple_plan, requested=True
        )

    effective_changed = (
        [p for p in changed if not p.replace("\\", "/").startswith("migrations/")]
        if decoupled_to_class_a else changed
    )
    hits = [(p, why) for p in effective_changed if (why := classify(p, files, prefixes))]
    verdict = "RESTAGE" if (hits or restaged_by_decouple) else "SAFE"

    if a.no_ci:
        ci = {"verdict": "SKIPPED", "rc": None, "source": "skipped",
              "detail": "--no-ci: the target sha's CI state was NOT consulted"}
    else:
        ci = target_ci(a.repo, head, a.target if not _SHA40.fullmatch(a.target)
                       else "main")
    verdict, ci_forced = apply_ci(verdict, ci)

    if decoupled_to_class_a:
        owner = {"verdict": "NOT-ENGAGED", "rc": None, "source": "decoupled-class-A",
                 "detail": "Class-A decouple pins migrations/ to --staged; no migration runs",
                 "migrations": []}
    elif a.no_owner:
        owner = {"verdict": "SKIPPED", "rc": None, "source": "skipped",
                 "detail": "--no-owner-probe: migration ownership was NOT consulted",
                 "migrations": migration_paths_in_delta(changed)}
    else:
        owner_repo_path = a.repo_path or _default_repo_path()
        owner = migration_owner(owner_repo_path, a.staged, head, changed)
    verdict, owner_forced = apply_owner(verdict, owner)

    if a.no_boot:
        boot = {"verdict": "SKIPPED", "rc": None, "source": "skipped",
                "detail": "--no-boot-proof: the candidate's boot proof was NOT consulted"}
    else:
        boot = boot_proof(a.repo_path or _default_repo_path(), head)
    verdict, boot_forced = apply_boot(verdict, boot)

    if a.no_class:
        auth = {"verdict": "SKIPPED", "rc": None, "source": "skipped",
                "detail": "--no-class-gate: prod_deploy_class_b was NOT consulted"}
    elif decoupled_to_class_a:
        auth = {"verdict": "DECOUPLED-TO-CLASS-A", "rc": 0, "source": "decoupled-class-A",
                "detail": decouple_detail}
    else:
        auth = (class_b_authority(a.peer_ref) if mclass.get("klass") == "B"
                else {"verdict": "NOT-ENGAGED", "rc": None, "source": "class-A",
                      "detail": "Class A: migrations tree identical, no clause to clear"})
    verdict, class_forced = apply_class(verdict, mclass, auth)

    if a.json:
        print(json.dumps({
            "verdict": verdict, "staged": a.staged, "target": a.target,
            "target_head": head, "commits_in_delta": ncommits,
            "files_in_delta": len(changed), "files_source": src,
            "image_surface_hits": [{"path": p, "why": w} for p, w in hits],
            "copy_files": sorted(files), "copy_prefixes": sorted(prefixes),
            "target_ci": ci, "restaged_by_ci": ci_forced,
            "migration_owner": owner, "restaged_by_owner": owner_forced,
            "boot_proof": boot, "restaged_by_boot": boot_forced,
            "migration_class": mclass, "class_b_authority": auth,
            "restaged_by_class": class_forced,
            "decouple_class_a": {"requested": a.decouple_class_a,
                                 "decoupled": decoupled_to_class_a,
                                 "restaged_by_decouple": restaged_by_decouple,
                                 "detail": decouple_detail,
                                 "plan_summary": decouple_plan.get("class_a_decouple")},
        }, indent=2))
    else:
        print(f"staged   : {a.staged}")
        print(f"target   : {a.target} @ {head}")
        print(f"delta    : {ncommits} commits, {len(changed)} files")
        print(f"filesrc  : {src}")
        print(f"surface  : {len(files)} COPYed files + {len(prefixes)} COPYed dirs "
              f"+ {len(ALWAYS_SENSITIVE)} contract paths")
        print(f"target CI: {ci['verdict']} (rc={ci['rc']}) via {ci['source']}")
        if ci["verdict"] not in ("GREEN", "SKIPPED"):
            print(f"           {ci['detail'][:200]}")
        if ci["verdict"] == "UNKNOWN":
            print("           UNKNOWN IS NOT RED and it is not green: the CI state\n"
                  "           could not be established, so it has NOT changed the\n"
                  "           verdict below. Establish it before firing.")
        print(f"mig owner: {owner['verdict']}"
              + (f" (rc={owner['rc']})" if owner['rc'] is not None else "")
              + f" via {owner['source']}")
        if owner["verdict"] not in ("GREEN", "NOT-ENGAGED"):
            print(f"           {owner['detail'][:200]}")
        if owner["verdict"] == "UNKNOWN":
            print("           UNKNOWN IS NOT RED and it is not green: whether the\n"
                  "           release role may run this delta's migrations could not\n"
                  "           be established, so it has NOT changed the verdict\n"
                  "           below. Establish it before firing -- a release_command\n"
                  "           that aborts takes the whole deploy with it.")
        print(f"bootproof: {boot['verdict']}"
              + (f" (rc={boot['rc']})" if boot['rc'] is not None else "")
              + f" via {boot['source']}")
        if boot["verdict"] == "UNKNOWN":
            print("           UNKNOWN IS NOT RED and it is not green: whether this\n"
                  "           candidate's image-reaching code has ever been built and\n"
                  "           booted could not be established, so it has NOT changed\n"
                  "           the verdict below. Establish it before firing.")
        if mclass["klass"] == "B":
            _authrc = f" (rc={auth['rc']})" if auth.get("rc") is not None else ""
            _classline = f" -> class_b authority {auth['verdict']}{_authrc}"
        else:
            _classline = ""
        print(f"class    : {mclass['klass']}{_classline} via {mclass['source']}")
        if mclass["klass"] == "B" and auth["verdict"] == "UNKNOWN":
            print("           CLASS B with an UNKNOWN authority reading. Unlike CI/\n"
                  "           owner/boot, this does NOT leave the verdict unchanged: a\n"
                  "           Class-B fire requires a POSITIVE prod_deploy_class_b\n"
                  "           clearance, so an unreadable one RE-STAGES rather than\n"
                  "           firing a migration on the irreversible edge blind.")
        if a.staged == head:
            print("note     : staged == target head, so the delta is empty BY\n"
                  "           CONSTRUCTION and a SAFE below is tautological -- the\n"
                  "           CI line above is the only real signal in this run.")
        if hits:
            print(f"\nVERDICT: RESTAGE -- {len(hits)} path(s) in the delta reach the image:")
            for p, w in hits:
                print(f"  - {p}   [{w}]")
            print("\nThe staged evidence does NOT cover these. Let the next prod-drift-sentinel")
            print("run re-verify, or fire the ORIGINAL staged sha, which is still vetted.")
        elif owner_forced:
            print("\nVERDICT: RESTAGE -- the delta is image-inert and CI-green, but a\n"
                  "MIGRATION IN IT TARGETS A TABLE THE RELEASE ROLE DOES NOT OWN.\n"
                  "fly.toml runs `alembic upgrade head` as release_command under\n"
                  "$OWNER_DATABASE_URL; it will abort with `must be owner of table`\n"
                  "and fail the release (the v61/v67 class). Fire the ORIGINAL staged\n"
                  "sha, which is still vetted, or fix the grant first. Detail:")
            print("  " + owner["detail"][:400].replace("\n", "\n  "))
        elif boot_forced:
            print("\nVERDICT: RESTAGE -- the delta is image-inert, CI-green and\n"
                  "ownership-clear, but THIS CANDIDATE'S IMAGE-REACHING CODE HAS\n"
                  "NEVER BEEN BUILT AND BOOTED. No successful deploy-compat run\n"
                  "covers this surface. A Dockerfile-blob comparison will NOT catch\n"
                  "this: v97's Dockerfile was byte-identical to the last build and\n"
                  "the image still could not boot. The cure is $0 and ~50s, ONE call\n"
                  "(dispatches, asserts headSha == candidate, greps R3 markers AND a\n"
                  "negative control, then re-reads boot_proof):\n"
                  "  python \"D:\\zo\\Zocomputer Agents\\_tools\\boot_proof_cure.py\" --sha <candidate>\n"
                  "Off the tower, or if that tool is absent, by hand:\n"
                  "  gh workflow run deploy-compat.yml --repo rob531/zo-sentinel --ref main\n"
                  "Then prove it RAN (R3), not skipped: grep the log for `exporting to\n"
                  "image`, the in-image `Running upgrade`, and `DEPLOY SMOKE PASS`.\n"
                  "Detail:")
            print("  " + boot["detail"][-500:].replace("\n", "\n  "))
        elif ci_forced:
            print("\nVERDICT: RESTAGE -- the delta is image-inert, but the TARGET SHA\n"
                  "IS CI-RED on the required contexts. A byte-equivalent image built\n"
                  "from a red sha is still a red sha; deploy_prod.ps1 has always\n"
                  "required a CI-green commit. Fire the ORIGINAL staged sha, which is\n"
                  "still vetted, or wait for main to go green.")
        elif class_forced:
            print("\nVERDICT: RESTAGE -- the delta is image-inert, CI-green,\n"
                  "ownership-clear and boot-proven, but this is a CLASS-B DEPLOY\n"
                  "(the `migrations` tree OBJECT differs between the running sha and\n"
                  "the target) and the `prod_deploy_class_b` clause is NOT POSITIVELY\n"
                  "CLEARED. fly.toml runs `alembic upgrade head` as release_command\n"
                  "against the moat and there is no true Fly rollback -- this is the\n"
                  "attended irreversible edge, routed ESCALATE-ONLY / PEER-CLEARABLE.\n"
                  "Clear it, then re-run citing the peer-ref:\n"
                  "  peer_review.py --propose --clause prod_deploy_class_b ...  (adversary != filer)\n"
                  "  fire_gate.py --staged <baseline> --target <main> --peer-ref <slug>\n"
                  "Until then, fire only a Class-A prefix (walk the cut point) or HOLD.\n"
                  "Detail:")
            print("  " + str(auth.get("detail", ""))[:400].replace("\n", "\n  "))
        else:
            print("\nVERDICT: SAFE -- nothing in the delta can reach the image.")
            print(f"Firing {a.target} builds a byte-equivalent image to the staged one.")
            if ci["verdict"] == "GREEN":
                print("The target sha is also CI-GREEN on the required contexts.")
            # FU-1842: name who can actually ship this. Informational only --
            # it never changes the verdict or the exit code.
            print(_fire_owner_line())
    return 1 if verdict == "RESTAGE" else 0


def _fire_owner_line() -> str:
    try:
        from fly_fire_owner import owner_line
        return owner_line()
    except Exception as exc:  # noqa: BLE001
        return f"fire owner: UNKNOWN ({exc.__class__.__name__})"


if __name__ == "__main__":
    sys.exit(main())
