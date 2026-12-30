from __future__ import annotations

"""Identity-family API contract and standalone acceptance self-test."""

from collections import Counter, defaultdict
from typing import Any

from fastapi import APIRouter, Depends, FastAPI, Query
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import ServerIdentity


class IdentityClassCount(BaseModel):
    servers: int
    families: int


class IdentityFamily(BaseModel):
    canonical_server_id: str
    member_count: int
    identity_classes: list[str]
    rule: str | None
    members: list[str]


class IdentityFamiliesResponse(BaseModel):
    total_servers: int
    class_counts: dict[str, IdentityClassCount]
    families: list[IdentityFamily]
    truncated: bool


def _as_text(value: Any) -> str | None:
    if value is None:
        return None
    return str(value)


def build_identity_family_report(
    session: Session,
    *,
    limit: int = 50,
    identity_class: str | None = None,
) -> IdentityFamiliesResponse:
    effective_limit = max(1, min(500, limit))

    statement = select(ServerIdentity)
    if identity_class:
        statement = statement.where(ServerIdentity.identity_class == identity_class)

    rows = session.execute(statement).scalars().all()

    servers_by_class: dict[str, set[str]] = defaultdict(set)
    families_by_class: dict[str, set[str]] = defaultdict(set)
    family_members: dict[str, set[str]] = defaultdict(set)
    family_classes: dict[str, set[str]] = defaultdict(set)
    family_rules: dict[str, Counter[str]] = defaultdict(Counter)
    all_servers: set[str] = set()

    for row in rows:
        server_id = _as_text(row.server_id)
        canonical_server_id = _as_text(row.canonical_server_id)
        row_class = _as_text(row.identity_class)
        rule = _as_text(row.rule)

        if not server_id or not canonical_server_id:
            continue

        all_servers.add(server_id)
        family_members[canonical_server_id].add(server_id)

        if row_class:
            servers_by_class[row_class].add(server_id)
            families_by_class[row_class].add(canonical_server_id)
            family_classes[canonical_server_id].add(row_class)

        if rule:
            family_rules[canonical_server_id][rule] += 1

    class_counts = {
        observed_class: IdentityClassCount(
            servers=len(servers_by_class[observed_class]),
            families=len(families_by_class[observed_class]),
        )
        for observed_class in sorted(servers_by_class)
    }

    families: list[IdentityFamily] = []
    for canonical_server_id in family_members:
        rules = family_rules.get(canonical_server_id)
        rule = None
        if rules:
            rule = sorted(rules.items(), key=lambda item: (-item[1], item[0]))[0][0]

        members = sorted(family_members[canonical_server_id])
        families.append(
            IdentityFamily(
                canonical_server_id=canonical_server_id,
                member_count=len(members),
                identity_classes=sorted(family_classes[canonical_server_id]),
                rule=rule,
                members=members[:20],
            )
        )

    families.sort(
        key=lambda family: (
            -family.member_count,
            family.canonical_server_id,
        )
    )

    return IdentityFamiliesResponse(
        total_servers=len(all_servers),
        class_counts=class_counts,
        families=families[:effective_limit],
        truncated=len(families) > effective_limit,
    )


router = APIRouter(prefix="/api/identity")


@router.get("/families", response_model=IdentityFamiliesResponse)
def get_identity_families(
    limit: int = Query(default=50),
    identity_class: str | None = Query(default=None, alias="class"),
    session: Session = Depends(get_session),
) -> IdentityFamiliesResponse:
    return build_identity_family_report(
        session,
        limit=limit,
        identity_class=identity_class or None,
    )


app = FastAPI()
app.include_router(router)


def _run_self_test() -> None:
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine, text
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    test_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    TestSession = sessionmaker(bind=test_engine, autoflush=False, autocommit=False)

    table_name = ServerIdentity.__tablename__
    quoted_table_name = table_name.replace('"', '""')

    with test_engine.begin() as connection:
        connection.execute(
            text(
                f'''
                CREATE TABLE "{quoted_table_name}" (
                    server_id TEXT PRIMARY KEY,
                    base_key TEXT NOT NULL,
                    identity_key TEXT NOT NULL,
                    identity_class TEXT NOT NULL,
                    canonical_server_id TEXT NOT NULL,
                    rule TEXT,
                    set_at TIMESTAMP,
                    updated_at TIMESTAMP
                )
                '''
            )
        )

        seed_rows = [
            {
                "server_id": "server-1",
                "base_key": "base-1",
                "identity_key": "identity-1",
                "identity_class": "exact",
                "canonical_server_id": "family-a",
                "rule": "exact-match",
                "set_at": "2024-01-01T00:00:00",
                "updated_at": "2024-01-01T00:00:00",
            },
            {
                "server_id": "server-2",
                "base_key": "base-2",
                "identity_key": "identity-1",
                "identity_class": "exact",
                "canonical_server_id": "family-a",
                "rule": "exact-match",
                "set_at": "2024-01-01T00:00:00",
                "updated_at": "2024-01-01T00:00:00",
            },
            {
                "server_id": "server-3",
                "base_key": "base-3",
                "identity_key": "identity-1",
                "identity_class": "exact",
                "canonical_server_id": "family-a",
                "rule": "exact-match",
                "set_at": "2024-01-01T00:00:00",
                "updated_at": "2024-01-01T00:00:00",
            },
            {
                "server_id": "server-4",
                "base_key": "base-4",
                "identity_key": "identity-4",
                "identity_class": "alias",
                "canonical_server_id": "family-b",
                "rule": "alias-match",
                "set_at": "2024-01-01T00:00:00",
                "updated_at": "2024-01-01T00:00:00",
            },
            {
                "server_id": "server-5",
                "base_key": "base-5",
                "identity_key": "identity-5",
                "identity_class": "fuzzy",
                "canonical_server_id": "family-c",
                "rule": "fuzzy-match",
                "set_at": "2024-01-01T00:00:00",
                "updated_at": "2024-01-01T00:00:00",
            },
        ]

        for row in seed_rows:
            connection.execute(
                text(
                    f'''
                    INSERT INTO "{quoted_table_name}" (
                        server_id,
                        base_key,
                        identity_key,
                        identity_class,
                        canonical_server_id,
                        rule,
                        set_at,
                        updated_at
                    ) VALUES (
                        :server_id,
                        :base_key,
                        :identity_key,
                        :identity_class,
                        :canonical_server_id,
                        :rule,
                        :set_at,
                        :updated_at
                    )
                    '''
                ),
                row,
            )

    def override_get_session():
        with TestSession() as session:
            yield session

    test_app = FastAPI()
    test_app.dependency_overrides[get_session] = override_get_session
    test_app.include_router(router)

    try:
        with TestClient(test_app) as client:
            response = client.get("/api/identity/families")
            assert response.status_code == 200, response.text

            payload = response.json()
            assert payload["total_servers"] == 5, payload
            assert payload["families"], payload
            assert payload["families"][0]["member_count"] == 3, payload
            assert payload["families"][0]["canonical_server_id"] == "family-a", payload
            assert payload["class_counts"]["exact"]["families"] == 1, payload
            assert payload["class_counts"]["exact"]["servers"] == 3, payload
    finally:
        test_engine.dispose()

    print("PASS")


if __name__ == "__main__":
    _run_self_test()