"""Parsed-hostname matching (replaces substring host checks).

``host_is(url, "github.com")`` is True for github.com and any subdomain
(www.github.com) but False for look-alikes such as evil-github.com,
github.com.evil.io or https://evil.io/github.com.  Schemeless values such as
"github.com/owner/name" are accepted.
"""
from typing import Optional
from urllib.parse import urlparse


def hostname_of(value: Optional[str]) -> str:
    if not value or not isinstance(value, str):
        return ""
    v = value.strip()
    if "//" not in v:
        v = "//" + v
    try:
        return (urlparse(v).hostname or "").lower()
    except ValueError:
        return ""


def host_is(value: Optional[str], *domains: str) -> bool:
    host = hostname_of(value)
    if not host:
        return False
    for d in domains:
        d = d.lower().lstrip(".")
        if host == d or host.endswith("." + d):
            return True
    return False
