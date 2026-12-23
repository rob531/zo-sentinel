"""logic.py -- the service's data/computation layer (one concern, one file).

The computation reads the authoritative application registry through the
application's SQLAlchemy session and returns a JSON-compatible mapping.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from typing import Dict

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpServerRegistry


def compute_registry_source_scan_coverage(db_session: Session) -> Dict[str, object]:
    """Compute scan and risk-tier coverage for each registry source."""
    rows = db_session.execute(
        select(
            McpServerRegistry.server_id,
            McpServerRegistry.registry_source,
            McpServerRegistry.risk_tier,
            McpServerRegistry.scan_count,
            McpServerRegistry.last_scanned,
        )
    ).all()

    now = datetime.now(timezone.utc)
    cutoff = now - timedelta(days=30)
    groups: Dict[str, Dict[str, object]] = {}

    for server_id, registry_source, risk_tier, scan_count, last_scanned in rows:
        source = registry_source
        if source is None or not str(source).strip():
            source = "unknown"
        else:
            source = str(source)

        if source not in groups:
            groups[source] = {
                "registry_source": source,
                "servers": 0,
                "scanned": 0,
                "never_scanned": 0,
                "tiered": 0,
                "untiered": 0,
                "scan_count_sum": 0,
                "stale_scan_over_30d": 0,
            }

        group = groups[source]
        group["servers"] = int(group["servers"]) + 1

        count = int(scan_count or 0)
        group["scan_count_sum"] = int(group["scan_count_sum"]) + count
        if count > 0:
            group["scanned"] = int(group["scanned"]) + 1
        else:
            group["never_scanned"] = int(group["never_scanned"]) + 1

        if risk_tier is not None and str(risk_tier) != "":
            group["tiered"] = int(group["tiered"]) + 1
        else:
            group["untiered"] = int(group["untiered"]) + 1

        if last_scanned is None:
            stale = True
        else:
            scanned_at = last_scanned
            if isinstance(scanned_at, date) and not isinstance(scanned_at, datetime):
                scanned_at = datetime.combine(scanned_at, datetime.min.time())
            if isinstance(scanned_at, datetime):
                if scanned_at.tzinfo is None:
                    scanned_at = scanned_at.replace(tzinfo=timezone.utc)
                else:
                    scanned_at = scanned_at.astimezone(timezone.utc)
                stale = scanned_at < cutoff
            else:
                stale = True

        if stale:
            group["stale_scan_over_30d"] = int(group["stale_scan_over_30d"]) + 1

    sources = []
    for group in groups.values():
        servers = int(group["servers"])
        scanned = int(group["scanned"])
        sources.append(
            {
                "registry_source": group["registry_source"],
                "servers": servers,
                "scanned": scanned,
                "never_scanned": int(group["never_scanned"]),
                "scanned_pct": round((scanned / servers) * 100, 2) if servers else 0.0,
                "tiered": int(group["tiered"]),
                "untiered": int(group["untiered"]),
                "avg_scan_count": round(
                    int(group["scan_count_sum"]) / servers, 2
                )
                if servers
                else 0.0,
                "stale_scan_over_30d": int(group["stale_scan_over_30d"]),
            }
        )

    sources.sort(key=lambda item: (-item["servers"], item["registry_source"]))
    return {"total_servers": len(rows), "sources": sources}


def _self_test() -> None:
    from fastapi import Depends, FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpServerRegistry.__table__.create(bind=engine)
    testing_session = sessionmaker(bind=engine)()

    recent = datetime.now(timezone.utc)
    testing_session.add_all(
        [
            McpServerRegistry(
                server_id="selftest-1",
                registry_source="registry-a",
                risk_tier="high",
                scan_count=2,
                last_scanned=recent,
            ),
            McpServerRegistry(
                server_id="selftest-2",
                registry_source="registry-a",
                scan_count=0,
                last_scanned=recent,
            ),
            McpServerRegistry(
                server_id="selftest-3",
                registry_source="registry-b",
                risk_tier="low",
                scan_count=1,
                last_scanned=recent - timedelta(days=31),
            ),
            McpServerRegistry(
                server_id="selftest-4",
                registry_source=None,
                scan_count=0,
                last_scanned=recent,
            ),
            McpServerRegistry(
                server_id="selftest-5",
                registry_source=None,
                risk_tier="medium",
                scan_count=3,
                last_scanned=recent,
            ),
        ]
    )
    testing_session.commit()

    def override_get_session():
        yield testing_session

    that_app = FastAPI()
    that_app.dependency_overrides[get_session] = override_get_session

    @that_app.get("/api/registry/source-scan-coverage")
    def source_scan_coverage(db_session: Session = Depends(get_session)):
        return compute_registry_source_scan_coverage(db_session)

    with TestClient(that_app) as client:
        response = client.get("/api/registry/source-scan-coverage")
        assert response.status_code == 200
        payload = response.json()
        assert payload["total_servers"] == 5
        assert any(item["registry_source"] == "unknown" for item in payload["sources"])
        assert sum(item["never_scanned"] for item in payload["sources"]) >= 1
        assert sum(item["stale_scan_over_30d"] for item in payload["sources"]) == 1

    print("PASS")


if __name__ == "__main__":
    _self_test()