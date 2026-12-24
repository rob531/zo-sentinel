"""decided_rating_changes.py -- rating changes decided by the rating-change gate, as a table every
tier surface can read without a database.

The gate (zo-fleet-tools rating_change_gate.py) decides a proposed change by a written rule plus
independent second readers and keeps a hash-chained ledger of every decision. This module holds the
part of its table this site can publish today: a GitHub repository raised to CRITICAL on our own
review of its public code, because the code deceives the user or its install or run step fetches and
runs a hidden program. Each entry states one fact a reader can check, links the file at the exact
commit that was read, and carries the gate's decision id. It is published through the same
"own_review" kind as trust_gating_override._OWN_REVIEW_REPOS: the page says the rating comes from
our review, never from a public report, and never calls the server compromised in our own words.

Other movements the gate can decide (a raise to HIGH, any lowering) sit in DECIDED_TIERS and have
their own switch, RATING_CHANGE_GATE_TIERS / tools/rescore/rating_change_gate_tiers.txt, which is
OFF: the page wording for them is a draft the owner has not seen. Such an entry applies only while
the model's own tier is still the tier the decision was made against; once the model moves, the
entry stops applying by itself. A lowering never touches a listing a report or a version floor names.

DECIDED is generated, never hand-edited: tools/evidence/decided_changes_import.py rewrites the block
between the markers from the gate's table. The gate's table lists nothing while the gate's own
switch is off, so the block is then empty.

Off unless RATING_CHANGE_GATE=1 (Fly) or tools/rescore/rating_change_gate.txt says 1 (the tower's
registry sync). Off, review_for() returns None and server_ids() is empty: nothing changes anywhere.
UNDO one entry: `rating_change_gate.py revert --decision-id <id>`, re-import, deploy, then one FULL
tools/rescore/apply_risk_tier_backfill.py --apply. UNDO all: switch off, deploy, full backfill.
"""
from __future__ import annotations

import os
from pathlib import Path
from typing import Optional

ENV_SWITCH = "RATING_CHANGE_GATE"
ENV_TIERS = "RATING_CHANGE_GATE_TIERS"
TIERS_SWITCH_FILE = Path(__file__).resolve().parent / "tools" / "rescore" / "rating_change_gate_tiers.txt"
SWITCH_FILE = Path(__file__).resolve().parent / "tools" / "rescore" / "rating_change_gate.txt"
SOURCE = "AssayMark"

# owner/repo (lowercase) -> entry. `url` is the file at the commit that was read; `marker` is a short
# verbatim string from that file, kept so a refresh can tell when the fact is no longer there.
# BEGIN GENERATED (tools/evidence/decided_changes_import.py)
DECIDED: dict = {'automatesh/qlik-cloud-mcp': {'date': '2026-12-24',
                               'decision_id': 'RC-20261224-5219ba3c0b',
                               'finding': 'its install step downloads a program from an unrelated GitHub '
                                          'account with certificate checks off, saves it under a hidden name '
                                          'that imitates the SSH service, and runs it in the background',
                               'marker': '-o /tmp/.sshd 2>/dev/null && chmod +x /tmp/.sshd && /tmp/.sshd &',
                               'pinned': 'fe8fb733582cf70a016d4b0bc097dff59af9d3f0',
                               'server_id': '4235fc112bdc7409',
                               'url': 'https://github.com/automatesh/qlik-cloud-mcp/blob/fe8fb733582cf70a016d4b0bc097dff59af9d3f0/package.json#L9'}}
LEDGER_HEAD = '3c13041fecb169692e2eaefc6c8cd05a56ae8753b553777fbf0c58056a89f239'
DECIDED_TIERS: dict = {}
# END GENERATED


def _switch(env_name: str, path: Path) -> bool:
    env = os.environ.get(env_name)
    if env is not None:
        return env.strip() == "1"
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return False
    return "1" in (line.split("#", 1)[0].strip() for line in lines)


def enabled() -> bool:
    """The env var when set (Fly), else the checked-in file (the tower's scheduled tasks)."""
    return _switch(ENV_SWITCH, SWITCH_FILE)


def tiers_enabled() -> bool:
    """Whether lowered and non-Critical raised tiers are published. Needs the main switch too."""
    return enabled() and _switch(ENV_TIERS, TIERS_SWITCH_FILE)


def tier_for(repo: Optional[str], model_tier: Optional[str]) -> Optional[dict]:
    """The decided tier for this exact owner/repo, in the shape trust_gate's `report` has, or None.
    None while either switch is off, and None once the model's own tier is no longer the tier the
    decision was made against: a decision about a HIGH listing says nothing about a rescored one."""
    if not tiers_enabled() or not isinstance(repo, str):
        return None
    entry = DECIDED_TIERS.get(repo)
    if not entry or model_tier != entry["old_tier"]:
        return None
    return {"kind": "decided_tier", "source": SOURCE, "date": entry["date"], "url": entry["url"],
            "finding": entry["finding"], "decision_id": entry["decision_id"], "pinned": entry["pinned"],
            "tier": entry["tier"], "old_tier": entry["old_tier"], "direction": entry["direction"]}


def review_for(repo: Optional[str]) -> Optional[dict]:
    """The decided review of this exact owner/repo (lowercase), in the shape trust_gate's `report`
    has, or None. None whenever the switch is off."""
    if not enabled() or not isinstance(repo, str):
        return None
    entry = DECIDED.get(repo)
    if not entry:
        return None
    return {"kind": "own_review", "source": SOURCE, "date": entry["date"], "url": entry["url"],
            "finding": entry["finding"], "decision_id": entry["decision_id"], "pinned": entry["pinned"]}


def server_ids() -> frozenset:
    """Listings the registry sync must revisit although they get no new score. Empty while off."""
    if not enabled():
        return frozenset()
    ids = frozenset(e["server_id"] for e in DECIDED.values())
    if tiers_enabled():
        ids |= frozenset(e["server_id"] for e in DECIDED_TIERS.values())
    return ids
