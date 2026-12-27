"""HTTP surface for package provenance version-prefix analytics."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.db import get_session

from .logic import package_version_prefixes

router = APIRouter(prefix="/api/provenance", tags=["provenance"])


class PrefixSampleResponse(BaseModel):
    prefix: str
    count: int
    samples: list[str]


class PackageVersionPrefixResponse(BaseModel):
    prefixes: list[PrefixSampleResponse]
    total: int
    ecosystems: list[str]


@router.get(
    "/package-version-prefix",
    response_model=PackageVersionPrefixResponse,
)
def get_package_version_prefixes(
    db: Session = Depends(get_session),
) -> PackageVersionPrefixResponse:
    result = package_version_prefixes(db)
    return PackageVersionPrefixResponse(
        prefixes=[
            PrefixSampleResponse(
                prefix=item["prefix"],
                count=item["count"],
                samples=item["samples"],
            )
            for item in result["prefixes"]
        ],
        total=result["total"],
        ecosystems=result["ecosystems"],
    )