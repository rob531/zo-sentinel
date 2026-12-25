"""Public marketing/media assets -- /static/media/<file>.

Chairman-built 2026-07-17: hosts the 200K-campaign robot ad (MP4/GIF/still)
so social posts can use an on-brand mcprisky.io URL instead of file uploads.
Public by design -- same visibility tier as the landing page; nothing keyed,
nothing data-bearing, so THE LINE (freshness gating) does not apply.

Allowlist-only: serves exactly what ships in app/static/media with a fixed
extension->content-type map. No directory listing, no traversal surface.
"""
import pathlib

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse

router = APIRouter()


def _shipped(directory: pathlib.Path, filename: str, suffixes) -> pathlib.Path:
    """Return the shipped file named exactly ``filename`` or raise 404.

    A true allowlist: the untrusted name is only ever compared against the
    names that ship in ``directory``; it never reaches a filesystem call. A
    stat() on the raw name raised OSError(ENAMETOOLONG) for names over 255
    bytes, which escaped as an unauthenticated 500 (r11-160).
    """
    try:
        names = {p.name: p for p in directory.iterdir() if p.is_file()}
    except OSError:
        names = {}
    path = names.get(filename)
    if path is None or path.suffix.lower() not in suffixes:
        raise HTTPException(status_code=404)
    return path


_MEDIA = pathlib.Path(__file__).resolve().parents[1] / "static" / "media"
_TYPES = {".mp4": "video/mp4", ".gif": "image/gif", ".png": "image/png"}


@router.get("/static/media/{filename}")
def media_asset(filename: str):
    path = _shipped(_MEDIA, filename, _TYPES)
    return FileResponse(
        path,
        media_type=_TYPES[path.suffix.lower()],
        headers={"Cache-Control": "public, max-age=86400"},
    )

# AssayMark brand assets (2026-12-05 rebrand): logo mark, unassayed mark, lockup,
# favicon. Same allowlist discipline: only .svg files that ship in
# app/static/brand, served as image/svg+xml, no listing, no traversal.
_BRAND = pathlib.Path(__file__).resolve().parents[1] / "static" / "brand"


def _brand_svg(filename: str) -> FileResponse:
    path = _shipped(_BRAND, filename, (".svg",))
    return FileResponse(
        path,
        media_type="image/svg+xml",
        headers={"Cache-Control": "public, max-age=86400"},
    )


@router.get("/static/brand/{filename}")
def brand_asset(filename: str):
    return _brand_svg(filename)


@router.get("/favicon.svg")
def favicon_svg():
    return _brand_svg("favicon.svg")
