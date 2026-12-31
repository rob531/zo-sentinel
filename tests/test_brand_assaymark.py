"""AssayMark brand guard (rebrand 2026-12-05).

Every PR -- including the ones the builder/publisher opens on its own -- runs
this through the pytest gate, so generated pages cannot drift back to the
retired MCPRisky name, wordmark or "cyber" styling. The brand itself lives in
app/brand/brand.json; this test reads it by path (no app import needed).
"""
from __future__ import annotations

import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BRAND = json.loads((ROOT / "app" / "brand" / "brand.json").read_text(encoding="utf-8"))

# User-facing surfaces: the app's static pages plus every root-served HTML view.
SURFACES = sorted(
    {p for p in (ROOT / "app" / "static").glob("*.html")}
    | {p for p in ROOT.glob("*_view.html")}
    | {ROOT / "roadmap_announcement.html"}
)

# Former names as *copy*. Host names (mcprisky.io / .app) are still live
# origins until the domain cutover and are deliberately not matched here.
from zo_sentinel.gates.brand import RETIRED as FORMER  # the ONE definition (publisher uses it too)
GLOW = re.compile(r"text-shadow:\s*0 0 \d+px rgba\((?:52,\s*227,\s*255|0,\s*229,\s*255)")
TEAL_GRADIENT = re.compile(r"linear-gradient\(180deg,\s*#1b9fb3")


def _read(p: Path) -> str:
    return p.read_text(encoding="utf-8")


def test_brand_json_is_the_single_source():
    assert BRAND["name"] == "AssayMark"
    assert BRAND["wordmark"] == {"lead": "Assay", "accent": "Mark"}
    assert "-" not in BRAND["name"], "badge/brand never carries the domain hyphen"
    assert BRAND["unknown_word"] == "Unassayed"
    for rel in BRAND["logo"].values():
        assert (ROOT / "app" / rel.lstrip("/")).is_file(), rel


def test_surfaces_exist():
    assert len(SURFACES) >= 8
    for p in SURFACES:
        assert p.is_file(), p


def test_no_former_brand_in_user_facing_copy():
    hits = [f"{p.relative_to(ROOT)}: {m.group(0)}" for p in SURFACES for m in FORMER.finditer(_read(p))]
    assert not hits, "retired brand in user-facing copy (use AssayMark):\n" + "\n".join(hits)


def test_no_cyan_glow_or_teal_gradient():
    bad = [str(p.relative_to(ROOT)) for p in SURFACES + [ROOT / "app/static/chrome.css"]
           if GLOW.search(_read(p)) or TEAL_GRADIENT.search(_read(p))]
    assert not bad, f"v3 style forbids glow and the teal gradient button: {bad}"


def test_wordmarked_pages_use_the_assaymark_lockup():
    for p in SURFACES:
        s = _read(p)
        if "Assay<span>Mark</span>" in s:
            assert 'class="am-mark"' in s, f"{p.name}: wordmark without the cartouche mark"


def test_tokens_define_the_brand_layer_and_keep_legacy_aliases():
    css = _read(ROOT / "app/static/tokens.css")
    assert f"--accent: {BRAND['accent']}" in css
    for legacy in ("--txt:", "--mut:", "--acc:", "--cyan:", "--LOW:", "--CRITICAL:", "--hi:"):
        assert legacy in css, f"legacy alias {legacy} dropped before the page sweep finished"
    for p in SURFACES:
        assert ":root{--bg:#08060e" not in _read(p), f"{p.name} shadows tokens.css with the old palette"


def test_brand_assets_are_served_allowlisted():
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from app.routers.media_assets import router

    app = FastAPI()
    app.include_router(router)
    c = TestClient(app)
    r = c.get("/static/brand/assaymark-mark.svg")
    assert r.status_code == 200 and r.headers["content-type"].startswith("image/svg+xml")
    assert c.get("/favicon.svg").status_code == 200
    assert c.get("/static/brand/brand.json").status_code == 404
    assert c.get("/static/brand/..%2Fbrand%2Fbrand.json").status_code == 404
    assert c.get("/static/brand/nope.svg").status_code == 404


def test_generators_carry_the_brand_rules():
    """The directive generators (legacy + goose, via Layer 1) and the builder's
    conventions/front-end recipe all hand the AssayMark rules to the models."""
    import importlib.util
    spec = importlib.util.spec_from_file_location("dks_brand", ROOT / "directive_knowledge_sources.py")
    dks = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(dks)
    block = dks.brand_copy_rules()
    assert block.startswith("## Brand: AssayMark") and "MCPRisky" in block  # names what NOT to write
    assert len(block) < 1600, "keep it small: it rides in the capped goose ctx"
    gen = (ROOT / "sentinel_directive_generator.py").read_text(encoding="utf-8")
    assert "{brand_rules}" in gen
    conv = json.loads((ROOT / "builder_conventions.json").read_text(encoding="utf-8"))
    assert any(c.get("id") == "brand_assaymark_copy" for c in conv["conventions"])
    recipe = (ROOT / "goose_recipes/webapp_frontend_react.yaml").read_text(encoding="utf-8")
    assert "AssayMark" in recipe and "Assay<span>Mark</span>" in recipe


# Robin, 2026-12-05: "make sure we keep the heuristics disclaimer". The rebrand
# changes the name, never the disclaimer: these exact phrases must survive.
DISCLAIMER_MUST_SURVIVE = {
    "app/static/landing.html": [
        "automated heuristic estimations</b> produced by a",
        "They are <b>not statements of fact</b>, not a security audit, and not",
        "I acknowledge these are automated heuristic estimations, not statements of fact or security advice.",
        '<a href="/disclaimer">Full disclaimer</a>',
    ],
    "app/static/consent_gate.html": [
        "automated algorithmic estimations and heuristic evaluations",
        "automated heuristic estimations, not statements of fact",
    ],
    "app/static/app.html": ["Risk labels are automated heuristic estimations."],
    "roadmap_announcement.html": ["Assessments are automated heuristics to support"],
}


def test_heuristics_disclaimer_survives_the_rebrand():
    missing = [f"{rel}: {phrase!r}" for rel, phrases in DISCLAIMER_MUST_SURVIVE.items()
               for phrase in phrases if phrase not in _read(ROOT / rel)]
    assert not missing, "heuristics disclaimer was lost:\n" + "\n".join(missing)
    assert "heuristics disclaimer" in BRAND["copy_rules"][0].lower()


def test_disclaimer_covers_every_scored_protocol():
    """Robin 2026-12-05: if the disclaimer is too narrow (MCP-only), widen it to
    the protocols we now score -- same substance, wider scope."""
    s = _read(ROOT / "app/static/consent_gate.html")
    for proto in BRAND["protocols"]:
        assert proto in s, f"disclaimer does not name {proto}"
    assert "no payments or transactions were initiated" in s
    assert '"AS IS"' in s and "Assumption of Risk" in s
    # 2026-12-31: the notice used to say nothing was inspected and no requests were sent.
    # Active unauthenticated reads and the static code reader are live, so it must say so.
    for gone in ("external enumeration ONLY", "software packages were inspected",
                 "no active requests were transmitted"):
        assert gone not in s, f"disclaimer still makes the untrue claim: {gone}"
    for kept in ("automated static analysis only", "never installed, built or executed",
                 "unauthenticated, non-intrusive requests", "no tools are invoked",
                 "no exploitation or vulnerability testing is attempted",
                 "not a penetration test"):
        assert kept in s, f"disclaimer lost: {kept}"
    md = _read(ROOT / "DISCLAIMER.md")
    assert "software packages were inspected" not in md and "automated static analysis only" in md
