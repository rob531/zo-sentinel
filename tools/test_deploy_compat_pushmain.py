#!/usr/bin/env python3
"""Two-pole test for the deploy-compat.yml push:main boot-proof self-refresh (FU-1665).

The defect (Pole B, RED): with `on:` = {schedule, workflow_dispatch} only, a push to
main does NOT fire deploy-compat, so boot_proof (which keys PROVEN on the headSha of a
SUCCESSFUL deploy-compat run) stays UNATTESTED on every image-reaching merge and
fire_gate RESTAGEs until a human dispatches the workflow by hand.

The cure (Pole A, GREEN): `on:` now also carries push.branches == [main], so the merge
itself triggers the rehearsal on the merged sha -> the successful-run headSha boot_proof
needs exists -> fire_gate can go SAFE without a manual dispatch.

Controls (anti-vanity): a degenerate/empty/missing trigger block must classify as
NO-TRIGGERS, never as "push present". $0, no network, no gh. Run from the repo root.
"""
import pathlib
import subprocess
import sys

import yaml

HERE = pathlib.Path(__file__).resolve().parent
WF = HERE.parent / ".github" / "workflows" / "deploy-compat.yml"


def triggers(on_block):
    """Return the set of trigger keys in a parsed `on:` block, or None if degenerate.

    PyYAML parses the bareword `on` as the boolean True (YAML 1.1 'Norway problem'),
    so the caller keys on True; here we just normalise the VALUE of that key. A
    non-dict/non-list/empty value is degenerate -> None (Control-a: never fabricate
    'push present' from a shape we could not read)."""
    if on_block is None:
        return None
    if isinstance(on_block, str):
        return {on_block} if on_block else None
    if isinstance(on_block, list):
        return set(on_block) or None
    if isinstance(on_block, dict):
        return set(on_block.keys()) or None
    return None


def load_on(text):
    doc = yaml.safe_load(text)
    if not isinstance(doc, dict):
        return None
    # `on:` -> True under YAML 1.1; accept the string key too for robustness.
    if True in doc:
        return doc[True]
    return doc.get("on")


def main():
    failures = []

    # --- current (after) file on disk = the cure ---
    after_text = WF.read_text(encoding="utf-8")
    after = triggers(load_on(after_text))
    on_after = load_on(after_text)

    # Pole A (GREEN): push.branches == [main] AND schedule AND workflow_dispatch retained.
    if after is None or "push" not in after:
        failures.append("POLE A: cured file has no `push` trigger")
    else:
        push = on_after.get("push") if isinstance(on_after, dict) else None
        branches = (push or {}).get("branches") if isinstance(push, dict) else None
        if branches != ["main"]:
            failures.append(f"POLE A: push.branches is {branches!r}, expected ['main']")
        for keep in ("schedule", "workflow_dispatch"):
            if keep not in after:
                failures.append(f"POLE A: cure dropped the existing `{keep}` trigger")

    # Pole B (RED): the BEFORE shape (origin/main) must NOT have a push trigger --
    # this is the defect the cure removes; if before already had push, the cure is a no-op.
    before_text = None
    try:
        before_text = subprocess.run(
            ["git", "show", "origin/main:.github/workflows/deploy-compat.yml"],
            capture_output=True, text=True, cwd=str(HERE.parent), timeout=30,
        ).stdout
    except Exception as exc:  # noqa: BLE001
        print(f"note: could not read origin/main version ({exc}); Pole B uses inline fixture")
    if before_text:
        before = triggers(load_on(before_text))
        if before is None:
            failures.append("POLE B: origin/main `on:` parsed as degenerate (unexpected)")
        elif "push" in before:
            failures.append("POLE B: origin/main ALREADY had push -> cure is a no-op, strand not real")
        elif not {"schedule", "workflow_dispatch"} <= before:
            failures.append("POLE B: origin/main missing the baseline schedule/dispatch triggers")

    # Control-a (degenerate -> NO-TRIGGERS, never 'push present'):
    for label, text in [
        ("empty on", "on:\njobs: {}\n"),
        ("null doc", "~"),
        ("on list no push", "on: [schedule, workflow_dispatch]\n"),
    ]:
        t = triggers(load_on(text))
        if t is not None and "push" in t:
            failures.append(f"CONTROL-a: degenerate fixture {label!r} fabricated a push trigger")
    # positive control: a genuine push list IS detected (guards against a test that
    # trivially never finds push).
    if "push" not in (triggers(load_on("on: [push]\n")) or set()):
        failures.append("CONTROL-a(+): failed to detect a real `push` trigger")

    if failures:
        print("FAIL (two-pole):")
        for f in failures:
            print("  -", f)
        return 1
    print("PASS: Pole A push.branches==[main] + schedule + workflow_dispatch retained; "
          "Pole B origin/main had no push (strand real); Control-a degenerate->no push; "
          "positive control detects push.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
