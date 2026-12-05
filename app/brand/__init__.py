"""AssayMark brand: the single source of truth for product name and copy rules.

Pure data + stdlib only. Code outside `app/` (the directive generators, the
builder, anything under `zo_sentinel/`) must NOT import this module -- they read
`brand.json` by path via `brand_path()`-equivalent logic, so the build pipeline
never depends on the deployed FastAPI package (import-boundary constraint 2).
"""
from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

BRAND_JSON = Path(__file__).with_name("brand.json")


@lru_cache(maxsize=1)
def brand() -> dict:
    return json.loads(BRAND_JSON.read_text(encoding="utf-8"))


def name() -> str:
    return brand()["name"]
