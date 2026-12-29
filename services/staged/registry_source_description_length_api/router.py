"""HTTP surface for registry source description-length statistics."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import McpServerRegistry

from .logic import get_description_length_stats

router = APIRouter(prefix="/api", tags=["registry"])


class LongestDescription(BaseModel):
    server_id: str
    length: int


class RegistrySourceDescriptionLength(BaseModel):
    registry_source: str | None
    server_count: int
    avg_description_length: float
    median_description_length: float
    empty_description_count: int
    longest: list[LongestDescription]


class DescriptionLengthResponse(BaseModel):
    sources: list[RegistrySourceDescriptionLength]
    total_servers: int
    total_sources: int


@router.get(
    "/registry/description-length",
    response_model=DescriptionLengthResponse,
)
def get_registry_description_lengths(
    db: Session = Depends(get_session),
) -> DescriptionLengthResponse:
    return DescriptionLengthResponse(**get_description_length_stats(db))


def _self_test() -> None:
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    test_app = FastAPI()
    test_app.include_router(router)

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    McpServerRegistry.__table__.create(engine)
    test_session = sessionmaker(bind=engine, expire_on_commit=False)

    def override_get_session():
        with test_session() as session:
            yield session

    test_app.dependency_overrides[get_session] = override_get_session

    with test_session() as session:
        session.add_all(
            [
                McpServerRegistry(
                    server_id="alpha-1",
                    name="Alpha One",
                    registry_source="alpha",
                    description="A sufficiently long description",
                ),
                McpServerRegistry(
                    server_id="alpha-2",
                    name="Alpha Two",
                    registry_source="alpha",
                    description=None,
                ),
                McpServerRegistry(
                    server_id="alpha-3",
                    name="Alpha Three",
                    registry_source="alpha",
                    description="",
                ),
                McpServerRegistry(
                    server_id="beta-1",
                    name="Beta One",
                    registry_source="beta",
                    description="Beta description",
                ),
                McpServerRegistry(
                    server_id="beta-2",
                    name="Beta Two",
                    registry_source="beta",
                    description="Another beta description",
                ),
            ]
        )
        session.commit()

    with TestClient(test_app) as client:
        response = client.get("/api/registry/description-length")
        assert response.status_code == 200
        payload = response.json()
        assert payload["total_servers"] == 5
        assert payload["total_sources"] == 2

        alpha = next(
            source
            for source in payload["sources"]
            if source["registry_source"] == "alpha"
        )
        assert alpha["empty_description_count"] == 2
        assert isinstance(alpha["median_description_length"], (int, float))
        assert alpha["avg_description_length"] == round(
            alpha["avg_description_length"], 1
        )
        assert len(alpha["longest"]) <= 3

    engine.dispose()
    print("PASS")


if __name__ == "__main__":
    _self_test()