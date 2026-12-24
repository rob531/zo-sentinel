"""What public advisories say about each release of a package a listing links to, read from a file.

The file (app/version_ratings.json) is written by tools/evidence/version_ratings_refresh.py from the
public OSV export and the npm and PyPI registries, and ships in the image. Nothing here reaches the
network or a database. A release that no advisory names reads "no_report", which is not a finding
that it is safe. Off unless VERSION_RATINGS=1.
"""
from __future__ import annotations

import copy
import json
import re
from functools import lru_cache
from pathlib import Path
from typing import Optional

from .compromised_versions import package_key

DATA = Path(__file__).with_name("version_ratings.json")
SCHEMA = "version_ratings/1"
REGISTRIES = {"npm": "npm", "pypi": "PyPI"}
_DAY = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_KEY = re.compile(r"^(npm|pypi):[a-z0-9@/._~-]{1,214}$")


def _rules():
    import version_ratings  # root module: pure rules, shared with the refresh tool

    return version_ratings


def _day(value) -> bool:
    return isinstance(value, str) and bool(_DAY.match(value))


@lru_cache(maxsize=1)
def load() -> dict:
    """{"checked": "YYYY-MM-DD", "packages": {key: record}}; empty when the file is absent or malformed.

    The file is checked here, once: its schema, the date of the run, and every record through the
    shape check. A record that fails, or whose own `checked` is not a date, is left out, so nothing
    read from the result needs checking again. Each record carries `checked`: its own when it has
    one, else the file's (files written before records were dated)."""
    try:
        d = json.loads(DATA.read_text(encoding="utf-8"))
        if d["schema"] != SCHEMA or not isinstance(d["packages"], dict) or not _day(d["checked"]):
            return {"checked": "", "packages": {}}
        sound = _rules().sound
        packages = {}
        for key, record in d["packages"].items():
            if not (isinstance(key, str) and _KEY.match(key) and isinstance(record, dict)):
                continue
            if "checked" in record and not _day(record["checked"]):
                continue
            if sound(record):
                packages[key] = {**record, "checked": record.get("checked", d["checked"])}
        return {"checked": d["checked"], "packages": packages}
    except (OSError, ValueError, KeyError, TypeError):
        return {"checked": "", "packages": {}}


def reset() -> None:
    """Forget the file read, so the next call reads it again (tests, and a file swapped in place)."""
    load.cache_clear()


def for_url(url: Optional[str]) -> Optional[dict]:
    """The record for a listing that links to exactly that package's registry page, else None.

    None when switched off, when the link is anything but a package page, or when no sound record
    is held. Adds registry, package and ecosystem; `checked` is the day that package was last
    read. The caller gets its own copy of the one record."""
    if not _rules().enabled():
        return None
    key = package_key(url)
    if not key:
        return None
    record = load()["packages"].get(key)
    if record is None:
        return None
    ecosystem, name = key.split(":", 1)
    return {**copy.deepcopy(record), "registry": REGISTRIES[ecosystem], "package": name, "ecosystem": ecosystem}
