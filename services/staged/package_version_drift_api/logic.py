"""logic.py -- data/computation for the package_version_drift_api service.

Provides a read‑only aggregation over McpPackageProvenance records.
The function is pure (no side‑effects) and can be exercised directly by the
contract's self‑test.
"""

from __future__ import annotations

from collections import defaultdict
from datetime import datetime
from typing import Dict, List

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import McpPackageProvenance


def get_package_version_drift(db: Session) -> Dict:
    """
    Aggregate provenance records per (ecosystem, package).

    Returns a mapping compatible with the router's response model:
    {
        "packages_analyzed": int,
        "multi_version_packages": int,
        "packages": [
            {
                "ecosystem": str,
                "package": str,
                "versions": [str],
                "distinct_versions": int,
                "latest_checked_at": str,
            },
            ...
        ],
    }

    Only packages with more than one distinct version are included in the
    ``packages`` list (the “drifting” packages).
    """
    # Pull the minimal columns needed for the aggregation.
    rows = db.execute(
        select(
            McpPackageProvenance.ecosystem,
            McpPackageProvenance.package,
            McpPackageProvenance.package_version,
            McpPackageProvenance.checked_at,
        )
    ).all()

    # Group by (ecosystem, package)
    grouped: Dict[
        tuple[str | None, str | None],
        dict[str, set[str] | datetime],
    ] = defaultdict(lambda: {"versions": set(), "latest": None})  # type: ignore

    for ecosystem, package, version, checked_at in rows:
        key = (ecosystem or "", package or "")
        entry = grouped[key]
        if version is not None:
            entry["versions"].add(str(version))
        if isinstance(checked_at, datetime):
            if entry["latest"] is None or checked_at > entry["latest"]:  # type: ignore
                entry["latest"] = checked_at

    packages_analyzed = len(grouped)
    drifting_packages: List[dict] = []
    multi_version_packages = 0

    for (ecosystem, package), data in grouped.items():
        versions: set[str] = data["versions"]
        distinct = len(versions)
        if distinct > 1:
            multi_version_packages += 1
            latest_dt: datetime | None = data["latest"]  # type: ignore
            drifting_packages.append(
                {
                    "ecosystem": ecosystem,
                    "package": package,
                    "versions": sorted(versions),
                    "distinct_versions": distinct,
                    "latest_checked_at": latest_dt.isoformat()
                    if latest_dt
                    else "",
                }
            )

    return {
        "packages_analyzed": packages_analyzed,
        "multi_version_packages": multi_version_packages,
        "packages": drifting_packages,
    }