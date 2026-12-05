"""Retired-brand rule -- the ONE definition (AssayMark rebrand, 2026-12-05).

The product was renamed MCPRisky -> AssayMark. A builder that learned from the
old pages will keep emitting "MCPRisky" titles and the MCP<span>Risky</span>
wordmark. This rule refuses such user-facing files at two seams, like hollow.py:

  1. publisher (retired_brand_scan) -- BEFORE the PR is opened: the build is
     refused + evicted and the directive is parked (a loud, honest failure, as
     for hollow builds) instead of opening a PR that CI will fail. Generators
     already carry the rules (Layer-1 "Brand" section), so a reseed rebuilds clean.
  2. tests/test_brand_assaymark.py -- BEFORE the merge, on every PR.

Only user-facing surfaces are scanned (HTML pages and inline-HTML strings in
.js/.py view modules). Hostnames (mcprisky.io / mcprisky.app) are live origins
until the domain cutover and never match. Stdlib only; imports nothing from app
(import-boundary constraint 2).
"""
from __future__ import annotations

import re
from typing import Optional

BRAND = "AssayMark"
# Former name used as COPY. Deliberately does not match the lowercase hostnames.
RETIRED = re.compile(r"MCP\s?Risky|MCPrisky|McpRisky|MCP<span>Risky</span>")
SURFACE_SUFFIXES = (".html", ".htm", ".js", ".jsx", ".tsx")


def is_user_surface(rel: str) -> bool:
    r = rel.replace("\\", "/").lower()
    if r.startswith(("docs/", "tests/", "directives", "chairman/", "archive/")):
        return False
    return r.endswith(SURFACE_SUFFIXES) or r.endswith("_view.py")


def retired_brand_scan(rel: str, content: str) -> Optional[str]:
    """Return a refusal reason if a user-facing file uses the retired brand."""
    if not is_user_surface(rel) or not content:
        return None
    m = RETIRED.search(content)
    if not m:
        return None
    return (f"user-facing copy uses the retired brand {m.group(0)!r}; the product "
            f"is {BRAND} (app/brand/brand.json copy rules)")
