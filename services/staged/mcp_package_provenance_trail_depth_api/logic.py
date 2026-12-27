from collections import defaultdict
from typing import Any, Dict, Iterable, List

from fastapi import Depends, FastAPI
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpPackageProvenance


_BUCKETS = ("0", "1", "2-3", "4+")


def _bucket_for_trail(trail: Any) -> str:
    length = len(trail) if isinstance(trail, (list, tuple)) else 0
    if length == 0:
        return "0"
    if length == 1:
        return "1"
    if length <= 3:
        return "2-3"
    return "4+"


def _trail_depth_rollup(rows: Iterable[McpPackageProvenance]) -> Dict[str, Any]:
    grouped: Dict[str, Dict[str, Any]] = defaultdict(
        lambda: {
            "buckets": {bucket: 0 for bucket in _BUCKETS},
            "attestation_present": 0,
            "attestation_absent": 0,
        }
    )

    for row in rows:
        ecosystem = row.ecosystem or "unknown"
        bucket = _bucket_for_trail(row.trail)
        grouped[ecosystem]["buckets"][bucket] += 1

        if row.attestation is not None:
            grouped[ecosystem]["attestation_present"] += 1
        else:
            grouped[ecosystem]["attestation_absent"] += 1

    ecosystems = []
    for ecosystem in sorted(grouped):
        values = grouped[ecosystem]
        bucket_counts = [
            {"bucket": bucket, "count": values["buckets"][bucket]}
            for bucket in _BUCKETS
        ]
        ecosystems.append(
            {
                "ecosystem": ecosystem,
                "buckets": bucket_counts,
                "attestation_present": values["attestation_present"],
                "attestation_absent": values["attestation_absent"],
                "total": sum(item["count"] for item in bucket_counts),
            }
        )

    return {"ecosystems": ecosystems}


def get_trail_depth_data(session: Session) -> Dict[str, Any]:
    rows = session.execute(select(McpPackageProvenance)).scalars().all()
    return _trail_depth_rollup(rows)


def get_trail_depth_rollup(session: Session) -> Dict[str, Any]:
    return get_trail_depth_data(session)


def get_trail_depth(session: Session = Depends(get_session)) -> Dict[str, Any]:
    return get_trail_depth_data(session)


def get_mcp_package_provenance_trail_depth(
    session: Session = Depends(get_session),
) -> Dict[str, Any]:
    return get_trail_depth_data(session)


def _self_test() -> None:
    from datetime import datetime, timezone

    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    McpPackageProvenance.__table__.create(bind=engine)

    now = datetime.now(timezone.utc)
    seeded_rows = [
        McpPackageProvenance(
            server_id="server-1",
            ecosystem="npm",
            package="package-a",
            package_version="1.0.0",
            attestation=True,
            trail=[],
            checked_at=now,
        ),
        McpPackageProvenance(
            server_id="server-1",
            ecosystem="npm",
            package="package-b",
            package_version="1.0.0",
            attestation=None,
            trail=["entry-1"],
            checked_at=now,
        ),
        McpPackageProvenance(
            server_id="server-2",
            ecosystem="npm",
            package="package-c",
            package_version="2.0.0",
            attestation=True,
            trail=["entry-1", "entry-2"],
            checked_at=now,
        ),
        McpPackageProvenance(
            server_id="server-2",
            ecosystem="npm",
            package="package-d",
            package_version="3.0.0",
            attestation=False,
            trail=["entry-1", "entry-2", "entry-3", "entry-4"],
            checked_at=now,
        ),
    ]

    with SessionLocal() as session:
        session.add_all(seeded_rows)
        session.commit()

    test_app = FastAPI()

    @test_app.get("/api/mcp/package-provenance/trail-depth")
    def trail_depth(session: Session = Depends(get_session)):
        return get_trail_depth_data(session)

    def override_get_session():
        with SessionLocal() as session:
            yield session

    test_app.dependency_overrides[get_session] = override_get_session

    with TestClient(test_app) as client:
        response = client.get("/api/mcp/package-provenance/trail-depth")
        assert response.status_code == 200, response.text
        payload = response.json()
        ecosystem = payload["ecosystems"][0]
        bucket_counts = {
            item["bucket"]: item["count"] for item in ecosystem["buckets"]
        }
        assert bucket_counts["2-3"] == 1, payload
        assert ecosystem["total"] == 4, payload

    print("PASS")


if __name__ == "__main__":
    _self_test()