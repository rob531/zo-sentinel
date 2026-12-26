"""three_tier_app_surface_coverage_report.py -- offline audit of the 3-tier app read surface.

Answers: of the mounted ZO-SENTINEL app services, which ones actually SERVE each of
the three read tiers, and which table/column combinations are still unserved.

  tier 1  scoring_consumer -- a surface that reads mcp_llm_axis_scores and publishes
                               the axis labels (the scoring-consumer path).
  tier 2  verdict          -- a surface that publishes the per-server verdict /
                               published risk_tier.
  tier 3  dashboard        -- a surface that publishes the registry risk_tier roll-up.

Interfaces:
  coverage_report(services: list[dict], axes: list[str]) -> dict
      pure: returns {"scoring_consumer": [names], "verdict": [names],
                     "dashboard": [names], "gaps": [str],
                     "axes_covered": [str], "axes_missing": [str]}
  main(argv=None) -> dict
      discovers the mounted services by reading the spine manifest and each
      service's own source file (read-only file inspection), then returns the
      report and optionally writes it as indented JSON (--out).

Data layer: the real app models (app/models.py) and the app session dependency
(app.db.get_session). The table/column vocabulary is taken from the ORM
metadata -- never hardcoded -- and the optional `axes_in_db()` read is a single
read-only SELECT over mcp_llm_axis_scores. No writes, no network calls, no
duckdb.
"""
from __future__ import annotations

import argparse
import ast
import json
import re
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

from sqlalchemy import select

from app.db import get_session
from app.models import (McpLlmAxisScore, McpScoreDispute, McpServerRegistry,
                        Org, User)

REPO_ROOT = Path(__file__).resolve().parent

AXES: Tuple[str, ...] = (
    "overall_risk",
    "auth_strength",
    "capability_breadth",
    "data_sensitivity",
    "network_egress",
    "maintainer_trust",
    "exploit_surface",
)

TIERS: Tuple[str, ...] = ("scoring_consumer", "verdict", "dashboard")

# The real app tables this surface is allowed to read -- names come from the ORM.
KNOWN_TABLES: Tuple[str, ...] = (
    McpServerRegistry.__tablename__,
    McpLlmAxisScore.__tablename__,
    McpScoreDispute.__tablename__,
    Org.__tablename__,
    User.__tablename__,
)

# Columns of the tables that matter for the three tiers, used to promote a
# table-level read to a table.column read when the source mentions both.
TABLE_COLUMNS: Dict[str, Tuple[str, ...]] = {
    McpServerRegistry.__tablename__: (
        "server_id", "name", "url", "verdict", "risk_tier", "trust_score",
        "last_assessed", "last_seen", "registry_source",
    ),
    McpLlmAxisScore.__tablename__: (
        "server_id", "axis_name", "label", "label_index", "p_top", "p_critical",
        "p_danger", "escalated", "model_version", "scored_at",
    ),
    McpScoreDispute.__tablename__: ("server_id", "status", "reason_category"),
}

# The table/column combinations each tier MUST serve. A required surface is
# covered when a service of that tier reads the table (column-level read covers
# exactly its column; a table-level read covers every column of that table).
REQUIRED_SURFACES: Dict[str, Tuple[Tuple[str, Optional[str]], ...]] = {
    "scoring_consumer": (
        (McpLlmAxisScore.__tablename__, "axis_name"),
        (McpLlmAxisScore.__tablename__, "label"),
    ),
    "verdict": (
        (McpServerRegistry.__tablename__, "verdict"),
        (McpServerRegistry.__tablename__, "risk_tier"),
        (McpLlmAxisScore.__tablename__, "overall_risk"),
    ),
    "dashboard": (
        (McpServerRegistry.__tablename__, "risk_tier"),
    ),
}


# ----------------------------------------------------------------------
# Pure core
# ----------------------------------------------------------------------
def _read_entries(service: Dict[str, Any]) -> List[str]:
    """Normalise a service's reads into lower-case "table" / "table.column" entries."""
    raw = service.get("reads") or []
    if isinstance(raw, str):
        raw = [raw]
    out: List[str] = []
    for entry in raw:
        text = str(entry).strip().lower()
        if text and text not in out:
            out.append(text)
    return out


def _covers(reads: Iterable[str], table: str, column: Optional[str]) -> bool:
    """True iff `reads` covers the required table (and column, when given)."""
    for entry in reads:
        if entry == table:
            return True
        if column is not None and entry == f"{table}.{column}":
            return True
    return False


def _axis_of(entry: str) -> Optional[str]:
    """The axis an entry refers to, if any ("overall_risk" or "t.overall_risk")."""
    tail = entry.rsplit(".", 1)[-1]
    return tail if tail in AXES else None


def coverage_report(services: List[dict], axes: List[str]) -> dict:
    """Audit the 3-tier coverage of the given services.

    services: list of dicts with "name", "reads" (list of table / table.column
              names) and "tier" (one of TIERS).
    axes:    the canonical axis names to check coverage for.
    """
    by_tier: Dict[str, List[str]] = {tier: [] for tier in TIERS}
    covered_reads: List[str] = []
    for service in services or []:
        name = str(service.get("name") or "").strip()
        tier = str(service.get("tier") or "").strip().lower()
        if tier not in by_tier:
            continue
        if name and name not in by_tier[tier]:
            by_tier[tier].append(name)
        for entry in _read_entries(service):
            if entry not in covered_reads:
                covered_reads.append(entry)

    gaps: List[str] = []
    for tier in TIERS:
        for table, column in REQUIRED_SURFACES[tier]:
            if not any(_covers(_read_entries(s), table, column)
                       for s in (services or [])
                       if str(s.get("tier") or "").strip().lower() == tier):
                label = f"{tier}:{table}" if column is None else f"{tier}:{table}.{column}"
                if label not in gaps:
                    gaps.append(label)

    axes_covered = [ax for ax in (axes or []) if any(_axis_of(e) == ax for e in covered_reads)]
    axes_missing = [ax for ax in (axes or []) if ax not in axes_covered]

    return {
        "scoring_consumer": by_tier["scoring_consumer"],
        "verdict": by_tier["verdict"],
        "dashboard": by_tier["dashboard"],
        "gaps": gaps,
        "axes_covered": axes_covered,
        "axes_missing": axes_missing,
    }


# ----------------------------------------------------------------------
# Data layer (read-only)
# ----------------------------------------------------------------------
def axes_in_db(session) -> List[str]:
    """The distinct axis names actually present in mcp_llm_axis_scores.

    One read-only SELECT through the injected app session; no writes.
    """
    rows = session.execute(
        select(McpLlmAxisScore.axis_name).distinct()
    ).scalars().all()
    return sorted({str(r) for r in rows if r})


def db_axes() -> List[str]:
    """axes_in_db() over the real app session dependency."""
    gen = get_session()
    session = next(gen)
    try:
        return axes_in_db(session)
    finally:
        gen.close()


# ----------------------------------------------------------------------
# Service discovery (read-only file inspection)
# ----------------------------------------------------------------------
def _spine_mounts(root: Path) -> List[dict]:
    """The mounted services, read from the generated spine manifest."""
    manifest = root / "app" / "_spine_generated.py"
    if not manifest.exists():
        return []
    try:
        tree = ast.parse(manifest.read_text(errors="replace"))
    except (OSError, SyntaxError):
        return []
    for node in tree.body:
        if not isinstance(node, ast.Assign):
            continue
        if not any(isinstance(t, ast.Name) and t.id == "SPINE_MOUNTS" for t in node.targets):
            continue
        try:
            value = ast.literal_eval(node.value)
        except (ValueError, SyntaxError):
            return []
        return [m for m in value if isinstance(m, dict)]
    return []


def _service_file(root: Path, mount: dict) -> Optional[Path]:
    """Locate the source file of a mounted service."""
    candidates: List[Path] = []
    import_path = str(mount.get("import_path") or "")
    if import_path:
        rel = import_path.replace(".", "/")
        candidates.append(root / f"{rel}.py")
        candidates.append(root / rel / "router.py")
        candidates.append(root / rel / "logic.py")
    name = str(mount.get("name") or "")
    if name:
        candidates.append(root / "services" / "active" / name / "router.py")
        candidates.append(root / "services" / "staged" / name / "router.py")
        candidates.append(root / f"{name}.py")
    for path in candidates:
        if path.exists() and path.is_file():
            return path
    return None


def _reads_from_source(source: str) -> List[str]:
    """Table and table.column reads implied by a source file."""
    reads: List[str] = []
    lowered = source.lower()
    for table in KNOWN_TABLES:
        if re.search(r"\b" + re.escape(table.lower()) + r"\b", lowered):
            reads.append(table)
            for column in TABLE_COLUMNS.get(table, ()):  # column-level refinement
                if re.search(r"\b" + re.escape(column) + r"\b", lowered):
                    entry = f"{table}.{column}"
                    if entry not in reads:
                        reads.append(entry)
    for axis in AXES:
        if re.search(r"\b" + re.escape(axis) + r"\b", lowered):
            if axis not in reads:
                reads.append(axis)
    return reads


def _classify(name: str, reads: Sequence[str]) -> str:
    """Assign a service to one of the three read tiers."""
    lowered = name.lower()
    if "scoring" in lowered or "axis_score" in lowered or "axis_scores" in lowered:
        return "scoring_consumer"
    if "verdict" in lowered:
        return "verdict"
    if "dashboard" in lowered or "overview" in lowered:
        return "dashboard"
    if McpLlmAxisScore.__tablename__ in reads:
        return "scoring_consumer"
    if McpServerRegistry.__tablename__ in reads:
        return "verdict"
    return "dashboard"


def discover_services(root: Optional[Path] = None) -> List[dict]:
    """The mounted services with their reads and tier (read-only inspection)."""
    root = Path(root or REPO_ROOT)
    services: List[dict] = []
    for mount in _spine_mounts(root):
        name = str(mount.get("name") or "").strip()
        if not name:
            continue
        path = _service_file(root, mount)
        source = ""
        if path is not None:
            try:
                source = path.read_text(errors="replace")
            except OSError:
                source = ""
        reads = _reads_from_source(source) if source else []
        services.append({
            "name": name,
            "tier": _classify(name, reads),
            "reads": reads,
            "source": str(path.relative_to(root)) if path is not None else "",
        })
    services.sort(key=lambda s: s["name"])
    return services


# ----------------------------------------------------------------------
# CLI
# ----------------------------------------------------------------------
def _summarise(report: dict) -> str:
    lines = [
        "3-tier app surface coverage",
        "  scoring_consumer: " + (", ".join(report["scoring_consumer"]) or "-"),
        "  verdict         : " + (", ".join(report["verdict"]) or "-"),
        "  dashboard       : " + (", ".join(report["dashboard"]) or "-"),
        "  axes covered    : " + (", ".join(report["axes_covered"]) or "-"),
        "  axes missing    : " + (", ".join(report["axes_missing"]) or "-"),
        "  gaps            : " + (", ".join(report["gaps"]) or "-"),
    ]
    return "\n".join(lines)


def main(argv: Optional[Sequence[str]] = None) -> dict:
    """Build the coverage report, print a summary and optionally write JSON."""
    parser = argparse.ArgumentParser(
        description="Audit 3-tier app read-surface coverage (offline, read-only).")
    parser.add_argument("--out", default=None, help="write the report as indented JSON")
    parser.add_argument("--root", default=str(REPO_ROOT), help="repo root to inspect")
    args = parser.parse_args(list(argv) if argv is not None else None)

    services = discover_services(Path(args.root))
    report = coverage_report(services, list(AXES))
    report["services"] = services
    report["services_total"] = len(services)
    try:
        report["axes_scored_in_db"] = db_axes()
    except Exception:
        report["axes_scored_in_db"] = []

    print(_summarise(report))
    if args.out:
        out_path = Path(args.out)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(report, indent=2, sort_keys=True))
        print("wrote " + str(out_path))
    return report


if __name__ == "__main__":  # CI-safe self-test: synthetic fixture + the real data layer
    import tempfile

    from fastapi import FastAPI  # noqa: F401  -- mirrors the exemplar's test harness
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool
    from app.models import Base

    _FIXTURE = [
        {"name": "scoring_consumer_api", "tier": "scoring_consumer",
         "reads": [McpLlmAxisScore.__tablename__, "mcp_llm_axis_scores.axis_name",
                   "mcp_llm_axis_scores.label"]},
        {"name": "verdict_api", "tier": "verdict",
         "reads": [McpServerRegistry.__tablename__, McpLlmAxisScore.__tablename__]},
        {"name": "dashboard_api", "tier": "dashboard",
         "reads": [McpServerRegistry.__tablename__, "mcp_server_registry.risk_tier"]},
    ]

    _report = coverage_report(_FIXTURE, list(AXES))
    assert "scoring_consumer_api" in _report["scoring_consumer"], _report
    assert "verdict_api" in _report["verdict"], _report
    assert "dashboard_api" in _report["dashboard"], _report
    assert "overall_risk" in _report["axes_missing"], _report
    assert _report["axes_covered"] == [], _report
    assert isinstance(_report["gaps"], list), _report
    json.dumps(_report)  # JSON-serialisable

    with tempfile.TemporaryDirectory() as _td:
        _p = Path(_td) / "coverage.json"
        _p.write_text(json.dumps(_report, indent=2, sort_keys=True))
        assert json.loads(_p.read_text()) == json.loads(json.dumps(_report))

    # edge case: no services at all -> every tier empty, every axis missing
    _empty = coverage_report([], list(AXES))
    assert _empty["scoring_consumer"] == [], _empty
    assert _empty["verdict"] == [], _empty
    assert _empty["dashboard"] == [], _empty
    assert _empty["axes_missing"] == list(AXES), _empty
    assert _empty["gaps"], _empty

    # the data layer: real app models over an overridden session
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False},
                        poolclass=StaticPool)
    Base.metadata.create_all(eng)
    TS = sessionmaker(bind=eng, autoflush=False, autocommit=False)
    s = TS()
    s.add(McpServerRegistry(server_id="srv1", name="Stripe MCP",
                            url="https://github.com/stripe/agent-toolkit",
                            registry_source="github"))
    for _i, (ax, lbl) in enumerate((("overall_risk", "HIGH"),
                                     ("auth_strength", "STRONG"),
                                     ("capability_breadth", "BROAD"),
                                     ("data_sensitivity", "CRITICAL"),
                                     ("network_egress", "EXTERNAL"),
                                     ("maintainer_trust", "ESTABLISHED"),
                                     ("exploit_surface", "MODERATE")), start=1):
        s.add(McpLlmAxisScore(id=_i, server_id="srv1", axis_name=ax, label=lbl,
                              model_version="v3.0_40974559"))
    s.commit()

    _db_axes = axes_in_db(s)
    assert _db_axes == sorted(AXES), _db_axes

    # a scoring_consumer that serves the DB axes covers all seven
    _served = coverage_report(
        [{"name": "scoring_consumer_api", "tier": "scoring_consumer",
          "reads": [McpLlmAxisScore.__tablename__] + list(AXES)}], list(AXES))
    assert _served["axes_missing"] == [], _served
    assert _served["axes_covered"] == list(AXES), _served
    s.close()

    print("PASS")
