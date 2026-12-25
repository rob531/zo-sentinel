"""HTTP surface for cadence job detail key profiles."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import cadence_job_detail_key_profile

router = APIRouter(prefix="/api/cadence", tags=["cadence"])


class DetailKeyCount(BaseModel):
    key: str
    count: int


class JobDetailKeyProfile(BaseModel):
    job: str
    rows: int
    keys: list[DetailKeyCount]


class DetailKeyProfileResponse(BaseModel):
    jobs: list[JobDetailKeyProfile]
    total_rows: int


@router.get("/detail-keys", response_model=DetailKeyProfileResponse)
def get_detail_keys(db: Session = Depends(get_session)) -> DetailKeyProfileResponse:
    profile = cadence_job_detail_key_profile(db)
    jobs = sorted(profile["jobs"], key=lambda item: item["job"])
    return DetailKeyProfileResponse(jobs=jobs, total_rows=profile["total_rows"])