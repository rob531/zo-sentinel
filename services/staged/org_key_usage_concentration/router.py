"""HTTP surface for organization API-key usage concentration."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import org_key_usage_concentration

router = APIRouter(prefix="/api", tags=["org_key_usage_concentration"])


class TopOrgResponse(BaseModel):
    org_id: str
    name: str
    key_count: int
    oldest_key_days: float | None
    newest_key_days: float | None


class OrgKeyUsageConcentrationResponse(BaseModel):
    total_orgs: int
    total_keys: int
    orgs_with_no_keys: int
    top_orgs: list[TopOrgResponse]
    concentration_share: float


@router.get(
    "/orgs/key-concentration",
    response_model=OrgKeyUsageConcentrationResponse,
)
def get_org_key_usage_concentration(
    db: Session = Depends(get_session),
) -> OrgKeyUsageConcentrationResponse:
    return OrgKeyUsageConcentrationResponse(
        **org_key_usage_concentration(db)
    )


def _self_test() -> None:
    from datetime import datetime, timedelta, timezone

    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    from app.models import ApiKey, Org

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    testing_session = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    Org.__table__.create(bind=engine)
    ApiKey.__table__.create(bind=engine)

    now = datetime.now(timezone.utc)
    with testing_session() as db:
        db.add_all(
            [
                Org(id="org-1", name="Alpha", created_at=now - timedelta(days=10)),
                Org(id="org-2", name="Beta", created_at=now - timedelta(days=8)),
                Org(id="org-3", name="Gamma", created_at=now - timedelta(days=6)),
                ApiKey(
                    id="key-1",
                    org_id="org-1",
                    key_hash="hash-1",
                    label="one",
                    created_at=now - timedelta(days=5),
                ),
                ApiKey(
                    id="key-2",
                    org_id="org-1",
                    key_hash="hash-2",
                    label="two",
                    created_at=now - timedelta(days=2),
                ),
                ApiKey(
                    id="key-3",
                    org_id="org-2",
                    key_hash="hash-3",
                    label="three",
                    created_at=now - timedelta(days=1),
                ),
            ]
        )
        db.commit()

    def override_get_session():
        with testing_session() as db:
            yield db

    that_app = FastAPI()
    that_app.include_router(router)
    that_app.dependency_overrides[get_session] = override_get_session

    with TestClient(that_app) as client:
        response = client.get("/api/orgs/key-concentration")
        assert response.status_code == 200, response.text
        payload = response.json()
        assert payload["total_keys"] == 3
        assert payload["orgs_with_no_keys"] == 1
        assert payload["top_orgs"][0]["key_count"] == 2
        assert 0.5 <= payload["concentration_share"] <= 0.7
        assert "key_hash" not in response.text

    print("PASS")


if __name__ == "__main__":
    _self_test()