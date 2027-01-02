"""HTTP surface for the advisory severity/ecosystem cross-tab."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import VulnAdvisory

from .logic import severity_ecosystem_cross

router = APIRouter(
    prefix="/api",
    tags=["advisory-severity-ecosystem-cross"],
)


class SeverityEcosystemCell(BaseModel):
    severity: str
    ecosystem: str
    count: int


class SeverityEcosystemCrossResponse(BaseModel):
    severities: list[str]
    ecosystems: list[str]
    cells: list[SeverityEcosystemCell]
    totals_by_severity: dict[str, int]
    generated_from_rowcount: int


@router.get(
    "/advisories/severity-ecosystem-cross",
    response_model=SeverityEcosystemCrossResponse,
)
def get_severity_ecosystem_cross(
    db: Session = Depends(get_session),
) -> SeverityEcosystemCrossResponse:
    result = severity_ecosystem_cross(db)
    return SeverityEcosystemCrossResponse(**result)