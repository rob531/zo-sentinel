"""logic.py -- the service's data/computation layer (one concern, one file).

Reads handshake readings and registry metadata through the real application
session, then performs version grouping in Python.
"""
from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, Iterable, List, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpHandshakeReading, McpServerRegistry


def _as_datetime(value: Any) -> Optional[datetime]:
    """Return a datetime when the ORM value can be compared as one."""
    if value is None:
        return None
    if isinstance(value, datetime):
        return value
    if hasattr(value, "year") and hasattr(value, "hour"):
        return datetime(
            value.year,
            value.month,
            value.day,
            value.hour,
            value.minute,
            value.second,
            getattr(value, "microsecond", 0),
        )
    return None


def get_server_version_drift(db: Session) -> Dict[str, Any]:
    """Build the server-version drift report from the real application tables."""
    reading_rows = db.execute(
        select(
            McpHandshakeReading.server_id,
            McpHandshakeReading.server_name,
            McpHandshakeReading.server_version,
            McpHandshakeReading.observed_at,
        )
    ).all()

    registry_rows = db.execute(
        select(McpServerRegistry.server_id, McpServerRegistry.name)
    ).all()

    registry_names: Dict[Any, Optional[str]] = {
        server_id: name for server_id, name in registry_rows
    }
    handshake_names: Dict[Any, Optional[str]] = {}
    versions_by_server: Dict[Any, Dict[str, List[Any]]] = {}

    for server_id, server_name, server_version, observed_at in reading_rows:
        if server_id not in handshake_names:
            handshake_names[server_id] = server_name

        if server_version is None:
            continue

        version_key = str(server_version)
        observations = versions_by_server.setdefault(server_id, {}).setdefault(
            version_key, []
        )
        observations.append((server_version, observed_at))

    all_server_ids = set(registry_names) | set(handshake_names)
    drifted_servers: List[Dict[str, Any]] = []

    for server_id in sorted(all_server_ids, key=lambda value: str(value)):
        version_observations = versions_by_server.get(server_id, {})
        if len(version_observations) <= 1:
            continue

        versions: List[Dict[str, Any]] = []
        all_times: List[datetime] = []

        for version_key in sorted(version_observations):
            observations = version_observations[version_key]
            observed_times = [
                timestamp
                for timestamp in (
                    _as_datetime(observed_at)
                    for _, observed_at in observations
                )
                if timestamp is not None
            ]
            all_times.extend(observed_times)
            versions.append(
                {
                    "server_version": observations[0][0],
                    "last_seen": max(observed_times) if observed_times else None,
                    "observations": len(observations),
                }
            )

        if all_times:
            version_span_days = (
                max(all_times) - min(all_times)
            ).total_seconds() / 86400.0
        else:
            version_span_days = 0.0

        if server_id in registry_names:
            registry_name = registry_names[server_id]
        else:
            registry_name = handshake_names.get(server_id)

        drifted_servers.append(
            {
                "server_id": server_id,
                "registry_name": registry_name,
                "versions": versions,
                "distinct_versions": len(versions),
                "drift_detected": True,
                "version_span_days": version_span_days,
            }
        )

    servers_with_versions = sum(
        1 for server_id in all_server_ids if versions_by_server.get(server_id)
    )
    servers_with_drift = len(drifted_servers)
    unversioned_servers = sum(
        1 for server_id in all_server_ids if not versions_by_server.get(server_id)
    )
    drift_rate = (
        servers_with_drift / servers_with_versions
        if servers_with_versions
        else 0.0
    )

    return {
        "servers": drifted_servers,
        "drifted_servers": drifted_servers,
        "summary": {
            "servers_with_versions": servers_with_versions,
            "servers_with_drift": servers_with_drift,
            "drift_rate": drift_rate,
            "unversioned_servers": unversioned_servers,
        },
    }


# Compatibility names for thin routers that use a conventional service name.
compute_server_version_drift = get_server_version_drift
build_server_version_drift_report = get_server_version_drift


if __name__ == "__main__":
    from datetime import date

    from fastapi import Depends, FastAPI
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    test_engine = create_engine("sqlite:///:memory:")
    McpServerRegistry.__table__.create(test_engine)
    McpHandshakeReading.__table__.create(test_engine)
    TestSession = sessionmaker(bind=test_engine)

    test_app = FastAPI()

    @test_app.get("/api/handshake/server-version-drift")
    def server_version_drift_endpoint(db: Session = Depends(get_session)):
        return get_server_version_drift(db)

    test_db = TestSession()
    try:
        test_db.add_all(
            [
                McpServerRegistry(server_id="server-drift", name="Drift Server"),
                McpServerRegistry(server_id="server-stable", name="Stable Server"),
                McpServerRegistry(server_id="server-unversioned", name="Unknown Server"),
            ]
        )
        test_db.flush()
        test_db.add_all(
            [
                McpHandshakeReading(
                    server_id="server-drift",
                    server_name="Drift Server",
                    server_version="1.0.0",
                    observed_at=datetime(2025, 1, 1),
                    read_date=date(2025, 1, 1),
                ),
                McpHandshakeReading(
                    server_id="server-drift",
                    server_name="Drift Server",
                    server_version="2.0.0",
                    observed_at=datetime(2025, 1, 2),
                    read_date=date(2025, 1, 2),
                ),
                McpHandshakeReading(
                    server_id="server-stable",
                    server_name="Stable Server",
                    server_version="1.0.0",
                    observed_at=datetime(2025, 1, 1),
                    read_date=date(2025, 1, 1),
                ),
                McpHandshakeReading(
                    server_id="server-unversioned",
                    server_name="Unknown Server",
                    server_version=None,
                    observed_at=datetime(2025, 1, 1),
                    read_date=date(2025, 1, 1),
                ),
            ]
        )
        test_db.commit()

        def override_session():
            yield test_db

        test_app.dependency_overrides[get_session] = override_session
        result = get_server_version_drift(test_db)
        assert result["summary"]["servers_with_drift"] == 1
        assert result["summary"]["unversioned_servers"] == 1
        assert result["drifted_servers"][0]["distinct_versions"] == 2
    finally:
        test_db.close()
        test_engine.dispose()

    print("PASS")