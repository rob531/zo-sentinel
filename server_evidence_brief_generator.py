# deps: fastapi, sqlalchemy
"""server_evidence_brief_generator.py -- human-readable evidence brief for one server.

Turns one server's stored LLM axis scores (mcp_llm_axis_scores, read through the
real app session) into a markdown evidence brief, plus a compact per-axis summary.

The rendering functions (generate_brief / axis_summary) are PURE: they take the
already-read rows, never touch the database or the network, and never raise on an
unknown axis name. The loaders (load_axis_rows / load_registry_row /
build_server_brief) are the data seam and use the real app data layer
(app.db.get_session + app.models) -- no inline engine, no local models.
"""
from __future__ import annotations

from typing import Any, Iterable, Mapping, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpLlmAxisScore, McpServerRegistry
from trust_gating_override import trust_gate

__all__ = [
    "DISCLAIMER",
    "AXIS_ORDER",
    "axis_summary",
    "generate_brief",
    "load_axis_rows",
    "load_registry_row",
    "build_server_brief",
]

# Exact brand disclaimer wording (kept word for word across the report surfaces).
DISCLAIMER = ("risk labels are 'automated heuristic estimations', "
              "'not statements of fact', not a security audit or advice.")

AXIS_ORDER = (
    "overall_risk", "auth_strength", "capability_breadth", "data_sensitivity",
    "network_egress", "maintainer_trust", "exploit_surface",
)


# --------------------------------------------------------------------------- #
# Pure rendering
# --------------------------------------------------------------------------- #
def _as_float(value: Any) -> float:
    try:
        if value is None:
            return 0.0
        return float(value)
    except (TypeError, ValueError):
        return 0.0


def _truthy(value: Any) -> bool:
    if isinstance(value, str):
        return value.strip().lower() in ("1", "true", "yes", "y", "t")
    return bool(value)


def _row_dict(row: Any) -> dict:
    """Accept a dict row (the documented input) or any mapping-ish object."""
    if isinstance(row, Mapping):
        return dict(row)
    if row is None:
        return {}
    if hasattr(row, "_mapping"):
        return dict(row._mapping)
    return {k: getattr(row, k, None) for k in (
        "axis_name", "label", "label_index", "probs", "p_top", "p_critical",
        "p_danger", "escalated", "escalated_to", "scored_at",
        "decision_rule_version", "model_version")}


def _ordered(rows: list[dict]) -> list[dict]:
    """Canonical 7 axes first (known order), then any unknown axis, then the rest."""
    known = [r for r in rows if r.get("axis_name") in AXIS_ORDER]
    unknown = [r for r in rows if r.get("axis_name") not in AXIS_ORDER]
    known.sort(key=lambda r: AXIS_ORDER.index(r.get("axis_name")))
    return known + unknown


def axis_summary(axis_rows: Iterable[Any]) -> dict:
    """{axis_name: {'p_top': float, 'p_critical': float, 'escalated': bool}}.

    Unknown axis names are kept, not dropped, and never raise.
    """
    out: dict = {}
    for raw in (axis_rows or []):
        row = _row_dict(raw)
        name = row.get("axis_name")
        if not name:
            continue
        out[str(name)] = {
            "p_top": _as_float(row.get("p_top")),
            "p_critical": _as_float(row.get("p_critical")),
            "escalated": _truthy(row.get("escalated")),
        }
    return out


def _fmt_p(value: Any) -> str:
    return f"{round(_as_float(value), 3):.3f}"


def _fmt_meta(value: Any) -> str:
    if value is None:
        return ""
    if hasattr(value, "isoformat"):
        try:
            return value.isoformat()
        except Exception:
            return str(value)
    return str(value)


def generate_brief(server_id: str,
                   axis_rows: list[dict],
                   registry_row: Optional[dict] = None) -> str:
    """Render the markdown evidence brief for one server. Pure: no DB, no network."""
    reg = dict(registry_row or {})
    rows = _ordered([_row_dict(r) for r in (axis_rows or [])])

    name = reg.get("name") or server_id
    lines: list[str] = []
    lines.append(f"# Evidence brief: {name} ({server_id})")
    lines.append("")

    if not rows:
        lines.append(f"No evidence is available for {server_id}: no stored axis scores.")
        lines.append("")
        lines.append(f"Caveat: {DISCLAIMER}.")
        return "\n".join(lines)

    meta_bits = []
    if reg.get("registry_source"):
        meta_bits.append(f"source {reg['registry_source']}")
    if reg.get("trust_score") is not None:
        meta_bits.append(f"trust_score {reg['trust_score']}")
    if reg.get("risk_tier"):
        meta_bits.append(f"registry tier {reg['risk_tier']}")
    if reg.get("published_risk_tier"):
        meta_bits.append(f"published tier {reg['published_risk_tier']}")
    if meta_bits:
        lines.append(" | ".join(meta_bits))

    versions = [str(r.get("model_version")) for r in rows if r.get("model_version")]
    if versions:
        lines.append(f"Model version: {versions[0]}")
    stamps = [r.get("scored_at") for r in rows if r.get("scored_at")]
    if stamps:
        lines.append(f"Scored at: {_fmt_meta(stamps[0])}")
    rule_versions = [str(r.get("decision_rule_version")) for r in rows
                     if r.get("decision_rule_version")]
    if rule_versions:
        lines.append(f"Decision rule version: {rule_versions[0]}")

    lines.append("")
    lines.append("## Axis evidence")
    for row in rows:
        axis = str(row.get("axis_name") or "unknown")
        label = row.get("label")
        label_txt = str(label) if label not in (None, "") else "UNKNOWN"
        escalated = _truthy(row.get("escalated"))
        bullet = f"- {axis}: {label_txt} (p_top {_fmt_p(row.get('p_top'))}, escalated: {'yes' if escalated else 'no'}"
        if escalated and row.get("escalated_to"):
            bullet += f" -> {row['escalated_to']}"
        bullet += ")"
        lines.append(bullet)

    lines.append("")
    lines.append("## Caveat")
    lines.append(f"Caveat: {DISCLAIMER}.")
    return "\n".join(lines)


# --------------------------------------------------------------------------- #
# Data seam -- the real app session / models
# --------------------------------------------------------------------------- #
def load_axis_rows(db: Session, server_id: str,
                   model_version: Optional[str] = None) -> list[dict]:
    """Stored axis-score rows for one server as plain dicts."""
    stmt = select(McpLlmAxisScore).where(McpLlmAxisScore.server_id == server_id)
    if model_version:
        stmt = stmt.where(McpLlmAxisScore.model_version == model_version)
    rows = db.execute(stmt).scalars().all()
    out = []
    for r in rows:
        out.append({
            "axis_name": r.axis_name,
            "label": r.label,
            "label_index": r.label_index,
            "probs": r.probs,
            "p_top": r.p_top,
            "p_critical": r.p_critical,
            "p_danger": r.p_danger,
            "escalated": bool(r.escalated) if r.escalated is not None else False,
            "escalated_to": r.escalated_to,
            "scored_at": r.scored_at,
            "decision_rule_version": r.decision_rule_version,
            "model_version": r.model_version,
        })
    return out


def load_registry_row(db: Session, server_id: str) -> Optional[dict]:
    """Registry metadata for one server as a plain dict (None when unknown)."""
    reg = db.get(McpServerRegistry, server_id)
    if reg is None:
        return None
    return {
        "server_id": reg.server_id,
        "name": reg.name,
        "registry_source": reg.registry_source,
        "trust_score": reg.trust_score,
        "risk_tier": reg.risk_tier,
        "url": reg.url,
    }


def build_server_brief(db: Session, server_id: str) -> str:
    """Read the stored rows for one server and render its evidence brief.

    The published tier in the brief is trust-gated, so an official publisher is
    never shown as a false HIGH/CRITICAL.
    """
    reg = load_registry_row(db, server_id) or {"server_id": server_id}
    rows = load_axis_rows(db, server_id)
    labels = {r["axis_name"]: r["label"] for r in rows if r.get("label")}
    gate = trust_gate(reg.get("url"), reg.get("name"), labels, reg.get("registry_source"))
    published = gate.get("published_overall_risk") or labels.get("overall_risk")
    if published:
        reg["published_risk_tier"] = published
    return generate_brief(server_id, rows, reg)


if __name__ == "__main__":  # CI-safe self-test: real imports, SQLite via dependency override
    from fastapi import Depends, FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool
    from app.models import Base

    def _row(axis, label, p_top=0.5, p_critical=0.1, escalated=False,
             escalated_to=None, model_version="v3.0_40974559"):
        return {"axis_name": axis, "label": label, "label_index": 1,
                "probs": {"HIGH": p_top}, "p_top": p_top, "p_critical": p_critical,
                "p_danger": 0.05, "escalated": escalated, "escalated_to": escalated_to,
                "scored_at": "2026-12-20T10:00:00+00:00",
                "decision_rule_version": "v3", "model_version": model_version}

    seven = [
        _row("overall_risk", "HIGH", 0.912),
        _row("auth_strength", "STRONG", 0.844),
        _row("capability_breadth", "BROAD", 0.771),
        _row("data_sensitivity", "CRITICAL", 0.663),
        _row("network_egress", "EXTERNAL", 0.559),
        _row("maintainer_trust", "ESTABLISHED", 0.812),
        _row("exploit_surface", "MODERATE", 0.401),
    ]
    escalated_rows = list(seven) + [
        _row("data_sensitivity", "CRITICAL", 0.98, 0.91, True, "CRITICAL"),
    ]
    unknown_axis = list(seven) + [_row("quantum_flux", "WEIRD", 0.5)]

    # --- pure function checks -------------------------------------------- #
    brief = generate_brief("srv1", seven, {"name": "Stripe MCP", "registry_source": "github"})
    assert brief, "brief must not be empty"
    assert "automated heuristic estimations" in brief, brief
    assert "not statements of fact" in brief, brief
    assert "not a security audit or advice" in brief, brief
    bullets = [ln for ln in brief.splitlines() if ln.startswith("- ")]
    assert len(bullets) == 7, bullets
    assert "overall_risk" in bullets[0] and "0.912" in bullets[0], bullets[0]

    summary = axis_summary(seven)
    assert len(summary) == 7, summary
    assert summary["overall_risk"]["p_top"] == 0.912, summary
    assert summary["overall_risk"]["p_critical"] == 0.1, summary
    assert summary["overall_risk"]["escalated"] is False, summary

    esc = generate_brief("srv2", escalated_rows, {"name": "Escalated MCP"})
    assert "escalated: yes" in esc, esc
    assert "escalated_to" not in esc, esc
    assert "-> CRITICAL" in esc, esc
    assert axis_summary(escalated_rows)["data_sensitivity"]["escalated"] is True

    empty = generate_brief("srv3", [], None)
    assert "No evidence is available" in empty, empty

    unk = generate_brief("srv4", unknown_axis, None)
    assert "quantum_flux" in unk, unk
    assert len([ln for ln in unk.splitlines() if ln.startswith("- ")]) == 8

    # --- real data layer check (app.db session + app.models) ------------- #
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False},
                        poolclass=StaticPool)
    Base.metadata.create_all(eng)
    TS = sessionmaker(bind=eng, autoflush=False, autocommit=False)
    s = TS()
    s.add(McpServerRegistry(server_id="srv1", name="Stripe MCP",
                            url="https://github.com/stripe/agent-toolkit",
                            registry_source="github"))
    for _i, (ax, lbl) in enumerate((("overall_risk", "HIGH"), ("auth_strength", "STRONG"),
                    ("capability_breadth", "BROAD"), ("data_sensitivity", "CRITICAL"),
                    ("network_egress", "EXTERNAL"), ("maintainer_trust", "ESTABLISHED"),
                    ("exploit_surface", "MODERATE")), start=1):
        s.add(McpLlmAxisScore(id=_i, server_id="srv1", axis_name=ax, label=lbl,
                              model_version="v3.0_40974559"))
    s.commit(); s.close()

    app = FastAPI()

    def _override_session():
        d = TS()
        try:
            yield d
        finally:
            d.close()

    app.dependency_overrides[get_session] = _override_session

    @app.get("/brief/{server_id}")
    def _brief(server_id: str, db=__import__("fastapi").Depends(get_session)):
        return {"brief": build_server_brief(db, server_id)}

    c = TestClient(app)
    r = c.get("/brief/srv1")
    assert r.status_code == 200, r.text
    body = r.json()["brief"]
    assert "automated heuristic estimations" in body, body
    assert len([ln for ln in body.splitlines() if ln.startswith("- ")]) == 7, body
    assert "published tier MEDIUM" in body, body   # Stripe = verified publisher -> capped

    print("PASS")
