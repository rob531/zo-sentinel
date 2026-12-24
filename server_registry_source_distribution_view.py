from fastapi import APIRouter, Depends
from sqlalchemy import func
from sqlalchemy.orm import Session
from app.db import get_session
from app.models import McpServerRegistry
from app.read_surface_guard import arm_statement_timeout, timeout_as_503
from pydantic import BaseModel
from typing import Dict

router = APIRouter()

class SourceDistribution(BaseModel):
    distribution: Dict[str, int]

@router.get("/registry/source-distribution", response_model=SourceDistribution)
def get_source_distribution(db: Session = Depends(get_session)):
    arm_statement_timeout(db)
    try:
        rows = db.query(McpServerRegistry.registry_source, func.count()).group_by(
            McpServerRegistry.registry_source).all()
    except Exception as exc:
        raise timeout_as_503(exc)
    distribution: Dict[str, int] = {}
    for source, count in rows:
        key = source or "unknown"
        distribution[key] = distribution.get(key, 0) + count
    return {"distribution": distribution}

if __name__ == "__main__":
    from fastapi.testclient import TestClient
    from app.db import Base, engine
    from app.models import McpServerRegistry
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    # Override the session for testing
    test_engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(test_engine)
    TestSession = sessionmaker(bind=test_engine)
    test_session = TestSession()

    # Seed test data
    test_data = [
        McpServerRegistry(server_id="s1", registry_source="source1"),
        McpServerRegistry(server_id="s2", registry_source="source2"),
        McpServerRegistry(server_id="s3", registry_source="source1"),
        McpServerRegistry(server_id="s4", registry_source="source3"),
    ]
    test_session.add_all(test_data)
    test_session.commit()

    # Override the dependency
    from app import dependency_overrides
    dependency_overrides[get_session] = lambda: test_session

    # Create and test the app
    from fastapi import FastAPI
    app = FastAPI()
    app.include_router(router)

    client = TestClient(app)
    response = client.get("/registry/source-distribution")
    assert response.status_code == 200
    assert response.json()["distribution"] == {"source1": 2, "source2": 1, "source3": 1}
    print("PASS")