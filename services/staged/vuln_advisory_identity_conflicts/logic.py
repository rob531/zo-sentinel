"""Logic for advisory identity conflict detection."""
from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any, Dict, Iterable, List, Optional

from fastapi import APIRouter, Depends, FastAPI
from pydantic import BaseModel
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.db import get_session
from app.models import VulnAdvisory, VulnLink


router = APIRouter(prefix="/api")


class AdvisoryIdentityConflict(BaseModel):
    package: str
    feeds: List[str]
    advisory_ids: List[int]
    content_hashes: List[str]
    linked_servers: int
    max_match_confidence: Optional[float]


class AdvisoryIdentityConflictsResponse(BaseModel):
    conflicts: List[AdvisoryIdentityConflict]
    conflict_count: int
    scanned_advisories: int


def _json_value(value: Any) -> Any:
    if isinstance(value, str):
        try:
            return json.loads(value)
        except (TypeError, ValueError):
            return value
    return value


def _identity_packages(value: Any) -> List[str]:
    """Extract package names from the several JSON shapes used by identities."""
    value = _json_value(value)
    packages: List[str] = []

    def add(candidate: Any) -> None:
        if isinstance(candidate, str):
            candidate = candidate.strip()
            if candidate and candidate not in packages:
                packages.append(candidate)

    if isinstance(value, dict):
        for key in ("package", "package_name", "name"):
            if key in value:
                add(value[key])
        for key in ("packages", "package_names", "identities"):
            if key in value:
                nested = value[key]
                if isinstance(nested, (list, tuple, set)):
                    for item in nested:
                        add(item)
                else:
                    add(nested)
        if not packages:
            # Some producers use a mapping of package name to identity metadata.
            for key in value:
                if isinstance(key, str) and key.strip():
                    add(key)
    elif isinstance(value, (list, tuple, set)):
        for item in value:
            if isinstance(item, dict):
                for key in ("package", "package_name", "name"):
                    if key in item:
                        add(item[key])
            else:
                add(item)
    else:
        add(value)

    return packages


def _text(value: Any) -> Optional[str]:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _confidence(value: Any) -> Optional[float]:
    if value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _package_groups(advisories: Iterable[VulnAdvisory]) -> Dict[str, List[VulnAdvisory]]:
    grouped: Dict[str, List[VulnAdvisory]] = {}
    for advisory in advisories:
        packages = _identity_packages(advisory.identities)
        if not packages:
            package = _text(advisory.package)
            packages = [package] if package else []
        for package in packages:
            grouped.setdefault(package, []).append(advisory)
    return grouped


def compute_advisory_identity_conflicts(db: Session) -> Dict[str, Any]:
    """Find duplicated package identities across feeds or content hashes."""
    advisories = list(db.execute(select(VulnAdvisory)).scalars().all())
    links = list(db.execute(select(VulnLink)).scalars().all())

    link_servers: Dict[int, set] = {}
    link_confidences: Dict[int, List[float]] = {}
    for link in links:
        advisory_id = int(link.advisory_id)
        server_id = int(link.server_id)
        link_servers.setdefault(advisory_id, set()).add(server_id)
        confidence = _confidence(link.match_confidence)
        if confidence is not None:
            link_confidences.setdefault(advisory_id, []).append(confidence)

    conflicts: List[Dict[str, Any]] = []
    for package, package_advisories in _package_groups(advisories).items():
        feeds = sorted(
            {
                feed
                for advisory in package_advisories
                if (feed := _text(advisory.feed)) is not None
            }
        )
        content_hashes = sorted(
            {
                content_hash
                for advisory in package_advisories
                if (content_hash := _text(advisory.content_hash)) is not None
            }
        )
        if len(feeds) < 2 and len(content_hashes) < 2:
            continue

        advisory_ids = sorted({int(advisory.id) for advisory in package_advisories})
        linked_server_ids = set()
        confidences: List[float] = []
        for advisory_id in advisory_ids:
            linked_server_ids.update(link_servers.get(advisory_id, set()))
            confidences.extend(link_confidences.get(advisory_id, []))

        conflicts.append(
            {
                "package": package,
                "feeds": feeds,
                "advisory_ids": advisory_ids,
                "content_hashes": content_hashes,
                "linked_servers": len(linked_server_ids),
                "max_match_confidence": max(confidences) if confidences else None,
            }
        )

    conflicts.sort(key=lambda conflict: conflict["package"])
    return {
        "conflicts": conflicts,
        "conflict_count": len(conflicts),
        "scanned_advisories": len(advisories),
    }


def get_advisory_identity_conflicts(db: Session) -> Dict[str, Any]:
    """Compatibility wrapper for callers that use a direct data-layer function."""
    return compute_advisory_identity_conflicts(db)


@router.get(
    "/vuln/advisory-identity-conflicts",
    response_model=AdvisoryIdentityConflictsResponse,
)
def advisory_identity_conflicts(
    db: Session = Depends(get_session),
) -> Dict[str, Any]:
    return compute_advisory_identity_conflicts(db)


app = FastAPI(title="Vulnerability Advisory Identity Conflicts")
app.include_router(router)


if __name__ == "__main__":
    from fastapi.testclient import TestClient

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    VulnAdvisory.__table__.create(engine)
    VulnLink.__table__.create(engine)

    def override_get_session():
        session = Session(engine)
        try:
            yield session
        finally:
            session.close()

    app.dependency_overrides[get_session] = override_get_session

    now = datetime.now(timezone.utc)
    with Session(engine) as session:
        session.add_all(
            [
                VulnAdvisory(
                    id=1,
                    feed="feed-a",
                    summary="first advisory",
                    severity="high",
                    ecosystem="npm",
                    package="acme",
                    affected_ranges=[],
                    aliases=[],
                    source_url="https://example.test/1",
                    published_at=now,
                    fetched_at=now,
                    identities=["acme"],
                    content_hash="hash-a",
                ),
                VulnAdvisory(
                    id=2,
                    feed="feed-b",
                    summary="second advisory",
                    severity="high",
                    ecosystem="npm",
                    package="acme",
                    affected_ranges=[],
                    aliases=[],
                    source_url="https://example.test/2",
                    published_at=now,
                    fetched_at=now,
                    identities=["acme"],
                    content_hash="hash-b",
                ),
                VulnAdvisory(
                    id=3,
                    feed="feed-c",
                    summary="unique advisory",
                    severity="low",
                    ecosystem="npm",
                    package="other",
                    affected_ranges=[],
                    aliases=[],
                    source_url="https://example.test/3",
                    published_at=now,
                    fetched_at=now,
                    identities=["other"],
                    content_hash="hash-c",
                ),
                VulnLink(
                    id=1,
                    advisory_id=1,
                    server_id=10,
                    match_basis="package",
                    match_value="acme",
                    match_confidence=0.9,
                    linked_at=now,
                ),
                VulnLink(
                    id=2,
                    advisory_id=2,
                    server_id=11,
                    match_basis="package",
                    match_value="acme",
                    match_confidence=0.8,
                    linked_at=now,
                ),
            ]
        )
        session.commit()

    response = TestClient(app).get("/api/vuln/advisory-identity-conflicts")
    payload = response.json()
    assert response.status_code == 200
    assert payload["conflict_count"] == 1
    assert len(payload["conflicts"][0]["advisory_ids"]) == 2
    print("PASS")