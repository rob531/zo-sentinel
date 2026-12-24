# deps: sqlalchemy
"""risk_tier_migration_watch_report.py -- watch for stale registry risk tiers.

Finds MCP servers whose stored `mcp_server_registry.risk_tier` disagrees with the
tier implied by their most recent `mcp_llm_axis_scores` rows, so stale tiers can
be re-scored.

  * pure layer    -- tier derivation from the `overall_risk` axis label.
  * data seam     -- build_report(db_session=None) reads the REAL app tables
                     through the REAL app.db session + app.models.

Read-only: no INSERT/UPDATE/DELETE, no network calls, no duckdb, no file inputs.
No import-time side effects: everything runs inside functions.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpLlmAxisScore, McpServerRegistry

try:  # canonical risk-band vocabulary lives in the trust-gating override
    from trust_gating_override import trust_gate as _trust_gate
    _HAS_TRUST_GATE = True
except Exception:  # pragma: no cover - the module is pure stdlib and always present
    _trust_gate = None
    _HAS_TRUST_GATE = False


AXES: tuple[str, ...] = (
    "overall_risk", "auth_strength", "capability_breadth", "data_sensitivity",
    "network_egress", "maintainer_trust", "exploit_surface",
)

TIERS: tuple[str, ...] = (
    "TRUSTED_GENERAL", "TRUSTED_RESEARCH", "ENTERPRISE_CONTROLLED",
    "CAUTION_LIMITED", "HIGH_RISK_ISOLATED", "KNOWN_THREAT", "INSUFFICIENT",
)

# overall_risk label (the trust-gate risk band vocabulary) -> product risk tier.
LABEL_TO_TIER: Dict[str, str] = {
    "LOW": "TRUSTED_GENERAL",
    "MINIMAL": "TRUSTED_GENERAL",
    "NOMINAL": "TRUSTED_GENERAL",
    "SAFE": "TRUSTED_GENERAL",
    "RESEARCH": "TRUSTED_RESEARCH",
    "ENTERPRISE": "ENTERPRISE_CONTROLLED",
    "MEDIUM": "CAUTION_LIMITED",
    "MODERATE": "CAUTION_LIMITED",
    "HIGH": "HIGH_RISK_ISOLATED",
    "DANGER": "HIGH_RISK_ISOLATED",
    "CRITICAL": "KNOWN_THREAT",
    "MALICIOUS": "KNOWN_THREAT",
    "UNKNOWN": "INSUFFICIENT",
    "INFO": "INSUFFICIENT",
}

# fallback when the label is missing: overall_risk label_index -> risk band.
INDEX_TO_BAND: Dict[int, str] = {
    0: "LOW", 1: "MEDIUM", 2: "HIGH", 3: "CRITICAL",
}

OVERALL_RISK = "overall_risk"


# ---------------------------------------------------------------- pure helpers


def _clean(value: Any) -> str:
    return str(value).strip().upper() if value is not None else ""


def _canonical_band(label: Any) -> str:
    """The trust-gate risk band for an overall_risk label ('' when unusable)."""
    text = _clean(label)
    if not text:
        return ""
    if _HAS_TRUST_GATE and _trust_gate is not None:
        try:
            gate = _trust_gate(None, None, {OVERALL_RISK: text})
            band = _clean(gate.get("published_overall_risk"))
            if band:
                return band
        except Exception:
            pass
    return text


def _band_from_p_top(p_top: Any) -> str:
    try:
        value = float(p_top)
    except (TypeError, ValueError):
        return ""
    if value >= 0.8:
        return "HIGH"
    if value >= 0.5:
        return "MEDIUM"
    return "LOW"


def derive_tier(label: Any = None, label_index: Any = None,
                p_top: Any = None) -> str:
    """overall_risk row -> product risk tier.

    Label first (canonicalised through trust_gate when importable), then
    label_index, then p_top. Nothing usable -> INSUFFICIENT.
    """
    band = _canonical_band(label)
    if not band and label_index is not None:
        try:
            band = INDEX_TO_BAND.get(int(label_index), "")
        except (TypeError, ValueError):
            band = ""
    if not band:
        band = _band_from_p_top(p_top)
    tier = LABEL_TO_TIER.get(band)
    if tier:
        return tier
    return "INSUFFICIENT"


def _iso(value: Any) -> Optional[str]:
    if value is None:
        return None
    if isinstance(value, datetime):
        parsed = value if value.tzinfo else value.replace(tzinfo=timezone.utc)
        return parsed.astimezone(timezone.utc).isoformat()
    text = str(value).strip()
    return text or None


def _sort_key(scored_at: Any, row_id: Any) -> tuple:
    stamp = scored_at if isinstance(scored_at, datetime) else None
    if stamp is not None and stamp.tzinfo is None:
        stamp = stamp.replace(tzinfo=timezone.utc)
    try:
        rid = int(row_id)
    except (TypeError, ValueError):
        rid = 0
    return (stamp is not None, stamp or datetime.min.replace(tzinfo=timezone.utc), rid)


# ---------------------------------------------------------------- data seam


def _fetch_registry_rows(session: Session) -> List[Any]:
    return session.execute(
        select(McpServerRegistry.server_id, McpServerRegistry.name,
               McpServerRegistry.risk_tier, McpServerRegistry.last_assessed,
               McpServerRegistry.last_scanned)
    ).all()


def _fetch_axis_rows(session: Session) -> List[Any]:
    return session.execute(
        select(McpLlmAxisScore.id, McpLlmAxisScore.server_id,
               McpLlmAxisScore.axis_name, McpLlmAxisScore.label,
               McpLlmAxisScore.label_index, McpLlmAxisScore.p_top,
               McpLlmAxisScore.scored_at)
        .where(McpLlmAxisScore.axis_name.in_(AXES))
    ).all()


def _latest_overall_risk(axis_rows: List[Any]) -> Dict[str, Dict[str, Any]]:
    """server_id -> the most recent overall_risk row for that server."""
    latest: Dict[str, Dict[str, Any]] = {}
    for row in axis_rows:
        _rid, server_id, axis_name, label, label_index, p_top, scored_at = row
        if axis_name != OVERALL_RISK:
            continue
        key = str(server_id)
        current = latest.get(key)
        if current is None or _sort_key(scored_at, row[0]) > _sort_key(current["scored_at"], current["id"]):
            latest[key] = {
                "id": row[0], "label": label, "label_index": label_index,
                "p_top": p_top, "scored_at": scored_at,
            }
    return latest


def _last_scored_at(axis_rows: List[Any]) -> Dict[str, Any]:
    """server_id -> the newest scored_at across that server's 7 axis rows."""
    newest: Dict[str, Any] = {}
    for row in axis_rows:
        _rid, server_id, _axis, _label, _idx, _p, scored_at = row
        key = str(server_id)
        current = newest.get(key)
        if scored_at is None:
            continue
        if current is None:
            newest[key] = scored_at
            continue
        cur = current if isinstance(current, datetime) else None
        new = scored_at if isinstance(scored_at, datetime) else None
        if new is None:
            continue
        if cur is None:
            newest[key] = scored_at
        elif new.tzinfo is None and cur.tzinfo is not None:
            newest[key] = new.replace(tzinfo=cur.tzinfo)
        elif (cur.tzinfo is None) == (new.tzinfo is None) and new > cur:
            newest[key] = scored_at
    return newest


def build_report(db_session: Optional[Session] = None) -> Dict[str, Any]:
    """Report servers whose stored risk_tier disagrees with their scored tier.

    Returns {generated_at, checked_servers, mismatches, mismatch_count}.
    """
    if db_session is not None:
        report = _build_report(db_session)
    else:
        gen = get_session()
        session = next(gen)
        try:
            report = _build_report(session)
        finally:
            gen.close()
    return report


def _build_report(session: Session) -> Dict[str, Any]:
    registry_rows = _fetch_registry_rows(session)
    axis_rows = _fetch_axis_rows(session)
    overall = _latest_overall_risk(axis_rows)
    scored = _last_scored_at(axis_rows)

    mismatches: List[Dict[str, Any]] = []
    checked = 0

    for server_id, name, risk_tier, last_assessed, _last_scanned in registry_rows:
        registry_tier = _clean(risk_tier)
        if not registry_tier:
            continue                      # nothing stored to disagree with
        row = overall.get(str(server_id))
        if row is None:
            continue                      # never scored -> not comparable
        derived = derive_tier(row["label"], row["label_index"], row["p_top"])
        checked += 1
        if derived == registry_tier:
            continue
        label_text = str(row["label"]).strip() if row["label"] else ""
        mismatches.append({
            "server_id": str(server_id),
            "name": name,
            "registry_tier": registry_tier,
            "derived_tier": derived,
            "last_assessed": _iso(last_assessed),
            "last_scored_at": _iso(scored.get(str(server_id)) or row["scored_at"]),
            "reason": (
                f"registry risk_tier {registry_tier} disagrees with tier {derived} "
                f"derived from the latest {OVERALL_RISK} axis label "
                f"'{label_text}' -- stale tier, re-score needed"
            ),
        })

    mismatches.sort(key=lambda m: m["server_id"])
    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "checked_servers": checked,
        "mismatches": mismatches,
        "mismatch_count": len(mismatches),
    }


if __name__ == "__main__":  # CI-safe self-test: real imports, SQLite in-memory fixture
    from fastapi import Depends, FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.models import Base

    eng = create_engine("sqlite://", connect_args={"check_same_thread": False},
                        poolclass=StaticPool)
    Base.metadata.create_all(eng)
    TS = sessionmaker(bind=eng, autoflush=False, autocommit=False)

    s = TS()
    try:
        # stale tier: registry says TRUSTED_GENERAL, latest overall_risk says HIGH
        s.add(McpServerRegistry(server_id="srv_stale", name="Stale Tier MCP",
                                url="https://github.com/some-org/stale",
                                registry_source="github", risk_tier="TRUSTED_GENERAL"))
        # fresh tier: registry agrees with the scored tier
        s.add(McpServerRegistry(server_id="srv_fresh", name="Fresh Tier MCP",
                                url="https://github.com/some-org/fresh",
                                registry_source="github", risk_tier="CAUTION_LIMITED"))
        # unscored server: no axis rows -> not comparable
        s.add(McpServerRegistry(server_id="srv_unscored", name="Unscored MCP",
                                url="https://github.com/some-org/unscored",
                                registry_source="github", risk_tier="TRUSTED_GENERAL"))

        rows = {
            "srv_stale": "HIGH",
            "srv_fresh": "MEDIUM",
        }
        _i = 0
        for sid, overall_label in rows.items():
            for ax, lbl in ((OVERALL_RISK, overall_label),
                            ("auth_strength", "STRONG"),
                            ("capability_breadth", "BROAD"),
                            ("data_sensitivity", "MODERATE"),
                            ("network_egress", "EXTERNAL"),
                            ("maintainer_trust", "UNKNOWN"),
                            ("exploit_surface", "MODERATE")):
                _i += 1
                s.add(McpLlmAxisScore(id=_i, server_id=sid, axis_name=ax, label=lbl,
                                      model_version="v3.0_40974559"))
        s.commit()

        report = build_report(s)
        assert report["mismatch_count"] == 1, report
        assert report["checked_servers"] == 2, report
        assert report["generated_at"].endswith("+00:00"), report
        entry = report["mismatches"][0]
        assert entry["server_id"] == "srv_stale", report
        assert entry["registry_tier"] == "TRUSTED_GENERAL", report
        assert entry["derived_tier"] == "HIGH_RISK_ISOLATED", report
        assert entry["name"] == "Stale Tier MCP", report
        assert entry["reason"], report

        # pure-layer edge cases
        assert derive_tier("HIGH") == "HIGH_RISK_ISOLATED"
        assert derive_tier("CRITICAL") == "KNOWN_THREAT"
        assert derive_tier("LOW") == "TRUSTED_GENERAL"
        assert derive_tier(None, None, None) == "INSUFFICIENT"
        assert derive_tier("", 2, None) == "HIGH_RISK_ISOLATED"
        assert derive_tier(None, None, 0.9) == "HIGH_RISK_ISOLATED"

        # empty registry -> empty report, no crash (own engine: StaticPool would
        # otherwise hand back the seeded connection)
        empty_eng = create_engine("sqlite://", connect_args={"check_same_thread": False},
                                  poolclass=StaticPool)
        Base.metadata.create_all(empty_eng)
        empty = sessionmaker(bind=empty_eng, autoflush=False, autocommit=False)()
        try:
            blank = build_report(empty)
            assert blank["mismatch_count"] == 0 and blank["checked_servers"] == 0, blank
        finally:
            empty.close()
            empty_eng.dispose()
    finally:
        s.close()

    # the same data through a LOCAL FastAPI app with the session dependency overridden
    app = FastAPI()

    @app.get("/risk-tier-migration-watch")
    def _watch(db: Session = Depends(get_session)):
        return build_report(db)

    # the seeded fixture above is already committed on the shared StaticPool
    # connection, so the overridden dependency sees the same rows
    def _override_session():
        d = TS()
        try:
            yield d
        finally:
            d.close()

    app.dependency_overrides[get_session] = _override_session
    client = TestClient(app)
    resp = client.get("/risk-tier-migration-watch")
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["mismatch_count"] == 1, body
    assert body["mismatches"][0]["derived_tier"] == "HIGH_RISK_ISOLATED", body

    print("PASS")
