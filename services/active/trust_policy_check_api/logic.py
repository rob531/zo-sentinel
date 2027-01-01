"""Judge a list of servers against a customer's own trust policy. Stateless, read-only.

Track trust_policy_check_route. The tier a server is judged on is the SERVED tier: the one
/api/compare and /api/verdict/{id} publish (alias answered by its canonical, held-back pool
withheld, trust gate applied, thin evidence UNRATED). Nothing here scores a server, writes a
rating, or stores the policy.
"""
from __future__ import annotations

from typing import Dict, List, Optional

from sqlalchemy.orm import Session

from served_tier import TIERS, UNASSESSED

MAX_IDS = 50
NON_TIER = ("unrated", "unassessed", "withheld", "not_found")


def _rank(tier: str) -> int:
    return TIERS.index(tier)


def served_state(db: Session, requested: List[str]) -> List[dict]:
    """One served-state record per requested id: status + tier + trust flags (no policy yet)."""
    from sqlalchemy import select
    from app import rating_view as _rating
    from app.models import McpLlmAxisScore, McpServerRegistry
    from rating_evidence import UNRATED
    from trust_gating_override import trust_gate
    from verdict_breakdown_api import _answering_id, _latest_model_version, _withheld_ids

    answering = [(_answering_id(db, s) if db.get(McpServerRegistry, s) is not None else s)
                 for s in requested]
    withheld = _withheld_ids(db, sorted(set(answering)))   # a failed pool read withholds all
    out: List[dict] = []
    for asked, sid in zip(requested, answering):
        rec = {"server_id": sid, "requested_server_id": (asked if asked != sid else None),
               "status": "not_found", "tier": None, "trusted": False, "masquerade_flag": False}
        reg = db.get(McpServerRegistry, sid)
        mv = _latest_model_version(db, sid)
        if mv is None:
            if reg is not None:
                rec.update(status="unassessed", tier=UNASSESSED.upper())
        elif sid in withheld:
            rec.update(status="withheld")
        else:
            rows = db.execute(select(McpLlmAxisScore).where(
                McpLlmAxisScore.server_id == sid,
                McpLlmAxisScore.model_version == mv)).scalars().all()
            labels = {r.axis_name: r.label for r in rows if r.label}
            gate = trust_gate(reg.url if reg else None, reg.name if reg else None, labels, getattr(reg, "registry_source", None))
            shown, _ev = _rating.published(
                db, reg, labels, gate.get("published_overall_risk") or labels.get("overall_risk"))
            shown_u = str(shown).upper() if shown else ""
            if shown == UNRATED:
                rec["status"] = "unrated"
            elif shown_u in TIERS:
                rec.update(status="scored", tier=shown_u)
            else:
                rec.update(status="unassessed")
            rec.update(trusted=bool(gate.get("trusted")),
                       masquerade_flag=bool(gate.get("masquerade_flag")))
        out.append(rec)
    return out


def judge_one(policy: Dict, rec: dict) -> dict:
    """Apply the policy to one served-state record. Returns the record + verdict + deciding rule."""
    status = rec["status"]
    verdict, rule, why = "pass", "ok", "within policy"
    if status in NON_TIER:
        if policy.get(status, "reject") == "reject":
            verdict, rule = "fail", status
            why = {"unrated": "no rating published (evidence too thin) and the policy rejects unrated",
                   "unassessed": "not assessed yet and the policy rejects unassessed",
                   "withheld": "rating withheld (under recalibration) and the policy rejects withheld",
                   "not_found": "server id not found and the policy rejects unknown servers"}[status]
        else:
            rule, why = status, f"{status} allowed by the policy"
    else:
        cap = policy.get("max_tier")
        if cap and _rank(rec["tier"]) > _rank(cap):
            verdict, rule, why = "fail", "max_tier", f"served tier {rec['tier']} is above the policy cap {cap}"
        elif policy.get("reject_masquerade") and rec["masquerade_flag"]:
            verdict, rule, why = "fail", "reject_masquerade", "possible brand impersonation flagged"
        elif policy.get("require_trusted") and not rec["trusted"]:
            verdict, rule, why = "fail", "require_trusted", "server is not trust-gate trusted"
    return {**rec, "verdict": verdict, "rule": rule, "reason": why}


def check(db: Session, policy: Dict, server_ids: List[str]) -> dict:
    results = [judge_one(policy, r) for r in served_state(db, server_ids)]
    failed = sum(1 for r in results if r["verdict"] == "fail")
    return {"policy": policy, "overall": "fail" if failed else "pass",
            "summary": {"total": len(results), "pass": len(results) - failed, "fail": failed},
            "results": results, "stored": False}
