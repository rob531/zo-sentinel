# deps: sqlalchemy
"""axis_tier_agreement_report.py -- registry risk-tier vs LLM overall_risk agreement audit.

Compares the stored registry risk tier (mcp_server_registry.risk_tier) with the
LLM overall_risk axis label (mcp_llm_axis_scores, axis_name='overall_risk') for
every server, and reports how often the two agree.

Two layers:
  * pure layer -- build_axis_tier_agreement_report(rows) / render_axis_tier_agreement_report(report)
    take rows supplied by the caller and touch nothing else (no network, no writes).
  * data seam -- load_agreement_rows(db) reads the REAL app tables through the REAL
    session dependency (app.db.get_session) and app.models.McpServerRegistry /
    McpLlmAxisScore, returning rows in the shape the report functions expect.

Read-only. No import-time side effects.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Sequence

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpLlmAxisScore, McpServerRegistry

MAX_EXAMPLES = 20

# Registry tiers that carry no comparable judgement.
UNTIERED = ("UNASSESSED", "UNKNOWN", "NONE", "NULL", "")

# Legacy verdict-tier vocabulary -> comparable risk band.
TIER_ALIASES = {
    "TRUSTED_GENERAL": "LOW",
    "TRUSTED_RESEARCH": "LOW",
    "ENTERPRISE_CONTROLLED": "MEDIUM",
    "CAUTION_LIMITED": "HIGH",
    "HIGH_RISK_ISOLATED": "HIGH",
    "KNOWN_THREAT": "CRITICAL",
    "INSUFFICIENT": "UNKNOWN",
}


def _norm(value: Any) -> Optional[str]:
    if value is None:
        return None
    text = str(value).strip().upper()
    return text or None


def _tier_band(value: Any) -> Optional[str]:
    """Normalise a registry risk tier to a comparable band (None when untiered)."""
    raw = _norm(value)
    if raw is None:
        return None
    band = TIER_ALIASES.get(raw, raw)
    if band in UNTIERED:
        return None
    return band


def _label(value: Any) -> Optional[str]:
    raw = _norm(value)
    if raw is None:
        return None
    return TIER_ALIASES.get(raw, raw)


def build_axis_tier_agreement_report(rows: Sequence[Dict[str, Any]]) -> Dict[str, Any]:
    """Audit registry tier vs overall_risk label agreement over `rows`.

    Each row is a dict with keys: server_id, risk_tier, overall_label,
    label_index, scored_at. Rows are never mutated.
    """
    rows = list(rows or [])

    servers_scored = 0
    agreement = 0
    disagreement = 0
    unlabelled_servers = 0
    crosstab: Dict[str, Dict[str, int]] = {}
    examples: List[Dict[str, Any]] = []

    for row in rows:
        server_id = str(row.get("server_id") or "")
        label = _label(row.get("overall_label"))
        if label is None:
            unlabelled_servers += 1
            continue

        servers_scored += 1
        band = _tier_band(row.get("risk_tier"))
        tier_key = band or "UNASSESSED"

        cells = crosstab.setdefault(tier_key, {})
        cells[label] = cells.get(label, 0) + 1

        if band is not None and band == label:
            agreement += 1
        else:
            disagreement += 1
            if len(examples) < MAX_EXAMPLES:
                examples.append({
                    "server_id": server_id,
                    "risk_tier": row.get("risk_tier"),
                    "overall_label": row.get("overall_label"),
                })

    rate = (agreement / servers_scored) if servers_scored else 0.0

    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "servers_scored": servers_scored,
        "agreement": agreement,
        "disagreement": disagreement,
        "agreement_rate": round(rate, 4),
        "unlabelled_servers": unlabelled_servers,
        "crosstab": {tier: dict(sorted(cells.items())) for tier, cells in sorted(crosstab.items())},
        "examples": examples,
    }


def render_axis_tier_agreement_report(report: Dict[str, Any]) -> str:
    """Render the report dict as plain text."""
    rep = report or {}
    lines = ["AXIS / RISK-TIER AGREEMENT REPORT", "=" * 30]
    lines.append(f"GENERATED_AT: {rep.get('generated_at', '')}")
    lines.append(f"SERVERS_SCORED: {rep.get('servers_scored', 0)}")
    lines.append(f"AGREEMENT: {rep.get('agreement', 0)}")
    lines.append(f"AGREEMENT_RATE: {rep.get('agreement_rate', 0.0)}")
    lines.append(f"UNLABELLED_SERVERS: {rep.get('unlabelled_servers', 0)}")

    lines.append("CROSSTAB (registry tier -> overall_risk label)")
    crosstab = rep.get("crosstab") or {}
    if not crosstab:
        lines.append("  (none)")
    for tier, cells in crosstab.items():
        rendered = ", ".join(f"{label}={count}" for label, count in cells.items())
        lines.append(f"  {tier}: {rendered or '(none)'}")

    examples = rep.get("examples") or []
    lines.append(f"DISAGREEMENT_EXAMPLES: {len(examples)}")
    for ex in examples:
        lines.append(
            "  server_id={0} risk_tier={1} overall_label={2}".format(
                ex.get("server_id"), ex.get("risk_tier"), ex.get("overall_label"))
        )

    lines.append(f"DISAGREEMENTS: {rep.get('disagreement', 0)}")
    return "\n".join(lines)


def load_agreement_rows(db: Session, limit: Optional[int] = None) -> List[Dict[str, Any]]:
    """Read the REAL registry + overall_risk axis rows (read-only SELECTs)."""
    latest: Dict[str, Dict[str, Any]] = {}
    stmt = (
        select(
            McpLlmAxisScore.server_id,
            McpLlmAxisScore.label,
            McpLlmAxisScore.label_index,
            McpLlmAxisScore.scored_at,
        )
        .where(McpLlmAxisScore.axis_name == "overall_risk")
        .order_by(McpLlmAxisScore.server_id, McpLlmAxisScore.scored_at.desc())
    )
    for server_id, label, label_index, scored_at in db.execute(stmt).all():
        key = str(server_id or "")
        if key in latest:
            continue  # newest scored_at per server (ordered above)
        latest[key] = {
            "overall_label": label,
            "label_index": label_index,
            "scored_at": scored_at.isoformat() if hasattr(scored_at, "isoformat") else scored_at,
        }

    reg_stmt = select(McpServerRegistry.server_id, McpServerRegistry.risk_tier)
    if limit is not None:
        reg_stmt = reg_stmt.limit(int(limit))

    rows: List[Dict[str, Any]] = []
    for server_id, risk_tier in db.execute(reg_stmt).all():
        key = str(server_id or "")
        axis = latest.get(key, {})
        rows.append({
            "server_id": key,
            "risk_tier": risk_tier,
            "overall_label": axis.get("overall_label"),
            "label_index": axis.get("label_index"),
            "scored_at": axis.get("scored_at"),
        })
    return rows


def run(db_session: Optional[Session] = None, limit: Optional[int] = None) -> Dict[str, Any]:
    """Build the report from the real tables, print it and return the dict."""
    if db_session is not None:
        report = build_axis_tier_agreement_report(load_agreement_rows(db_session, limit))
        print(render_axis_tier_agreement_report(report))
        return report

    provider = get_session()
    session = next(provider)
    try:
        report = build_axis_tier_agreement_report(load_agreement_rows(session, limit))
    finally:
        try:
            provider.close()
        except Exception:
            pass
    print(render_axis_tier_agreement_report(report))
    return report


def _synthetic_rows() -> List[Dict[str, Any]]:
    """4 rows: 3 agreeing (one via case normalisation), 1 disagreeing."""
    return [
        {"server_id": "srv_a", "risk_tier": "HIGH", "overall_label": "HIGH",
         "label_index": 2, "scored_at": "2026-01-01T00:00:00+00:00"},
        {"server_id": "srv_b", "risk_tier": "MEDIUM", "overall_label": "MEDIUM",
         "label_index": 1, "scored_at": "2026-01-01T00:00:01+00:00"},
        {"server_id": "srv_c", "risk_tier": "low", "overall_label": "LOW",
         "label_index": 0, "scored_at": "2026-01-01T00:00:02+00:00"},
        {"server_id": "srv_d", "risk_tier": "HIGH", "overall_label": "MEDIUM",
         "label_index": 1, "scored_at": "2026-01-01T00:00:03+00:00"},
    ]


def _self_test() -> int:
    # --- 1. pure layer over the synthetic rows ------------------------------
    rows = _synthetic_rows()
    report = build_axis_tier_agreement_report(rows)
    assert report["servers_scored"] == 4, report
    assert report["agreement"] == 3, report
    assert report["disagreement"] == 1, report
    assert 0.7 <= report["agreement_rate"] <= 0.8, report
    assert report["unlabelled_servers"] == 0, report
    assert report["crosstab"]["HIGH"] == {"HIGH": 1, "MEDIUM": 1}, report
    assert report["crosstab"]["MEDIUM"] == {"MEDIUM": 1}, report
    assert report["crosstab"]["LOW"] == {"LOW": 1}, report
    assert len(report["examples"]) == 1, report
    assert report["examples"][0]["server_id"] == "srv_d", report
    assert report["generated_at"], report

    text = render_axis_tier_agreement_report(report)
    assert isinstance(text, str) and text, "render must return a non-empty string"
    assert "DISAGREEMENTS: 1" in text, text
    assert "AXIS / RISK-TIER AGREEMENT REPORT" in text, text
    assert "CROSSTAB" in text, text

    # --- 2. edge cases ------------------------------------------------------
    empty = build_axis_tier_agreement_report([])
    assert empty["servers_scored"] == 0 and empty["agreement"] == 0, empty
    assert empty["disagreement"] == 0 and empty["agreement_rate"] == 0.0, empty
    assert empty["unlabelled_servers"] == 0 and empty["crosstab"] == {}, empty
    assert "DISAGREEMENTS: 0" in render_axis_tier_agreement_report(empty), empty

    unlabelled = build_axis_tier_agreement_report([
        {"server_id": "srv_x", "risk_tier": "HIGH", "overall_label": None,
         "label_index": None, "scored_at": None},
    ])
    assert unlabelled["unlabelled_servers"] == 1, unlabelled
    assert unlabelled["servers_scored"] == 0, unlabelled
    assert unlabelled["agreement"] == 0 and unlabelled["disagreement"] == 0, unlabelled

    # --- 3. real app models over an in-memory SQLite session ----------------
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool
    from app.models import Base

    eng = create_engine("sqlite://", connect_args={"check_same_thread": False},
                        poolclass=StaticPool)
    Base.metadata.create_all(eng)
    TS = sessionmaker(bind=eng, autoflush=False, autocommit=False)
    session = TS()
    try:
        # only the REQUIRED constructor kwargs -- defaulted columns stay defaulted
        session.add(McpServerRegistry(server_id="srv1", name="Alpha MCP",
                                      url="https://github.com/example/alpha",
                                      registry_source="github", risk_tier="HIGH"))
        session.add(McpServerRegistry(server_id="srv2", name="Beta MCP",
                                      url="https://github.com/example/beta",
                                      registry_source="github", risk_tier="MEDIUM"))
        session.add(McpServerRegistry(server_id="srv3", name="Gamma MCP",
                                      url="https://github.com/example/gamma",
                                      registry_source="github", risk_tier="HIGH"))
        session.add(McpServerRegistry(server_id="srv4", name="Delta MCP",
                                      url="https://github.com/example/delta",
                                      registry_source="github", risk_tier="MEDIUM"))
        session.add(McpServerRegistry(server_id="srv5", name="Unscored MCP",
                                      url="https://github.com/example/epsilon",
                                      registry_source="github", risk_tier="LOW"))
        session.add(McpLlmAxisScore(id=1, server_id="srv1", axis_name="overall_risk",
                                    label="HIGH", model_version="v3.0_40974559"))
        session.add(McpLlmAxisScore(id=2, server_id="srv2", axis_name="overall_risk",
                                    label="MEDIUM", model_version="v3.0_40974559"))
        session.add(McpLlmAxisScore(id=3, server_id="srv3", axis_name="overall_risk",
                                    label="LOW", model_version="v3.0_40974559"))
        session.add(McpLlmAxisScore(id=4, server_id="srv4", axis_name="overall_risk",
                                    label="HIGH", model_version="v3.0_40974559"))
        session.commit()

        live = build_axis_tier_agreement_report(load_agreement_rows(session))
        assert live["servers_scored"] == 4, live
        assert live["agreement"] == 2, live
        assert live["disagreement"] == 2, live
        assert live["unlabelled_servers"] == 1, live
        assert live["crosstab"]["HIGH"] == {"HIGH": 1, "LOW": 1}, live
        assert live["crosstab"]["MEDIUM"] == {"HIGH": 1, "MEDIUM": 1}, live
        assert "DISAGREEMENTS: 2" in render_axis_tier_agreement_report(live), live
    finally:
        session.close()

    print("PASS")
    return 0


def main(argv: Optional[List[str]] = None) -> int:
    import argparse

    ap = argparse.ArgumentParser(description="Registry tier vs overall_risk agreement report")
    ap.add_argument("--self-test", action="store_true", help="run the built-in self-test")
    ap.add_argument("--live", action="store_true", help="report on the real app tables")
    ap.add_argument("--limit", type=int, default=None, help="registry row limit for the live report")
    args = ap.parse_args(argv)

    if args.live:
        run(limit=args.limit)
        return 0
    return _self_test()


if __name__ == "__main__":
    raise SystemExit(main())
