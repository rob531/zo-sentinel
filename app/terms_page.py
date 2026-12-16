"""Public terms of use at /terms (DRAFT for Robin's review and a legal read, 2026-12-16).

Plain-HTML, no scripts. Bracketed [OPERATOR ...] / [GOVERNING LAW] fields must be
filled in by the operator, and the text checked by a lawyer, before it is linked
from listings. Keeps the heuristics disclaimer word for word (brand copy rule).
"""
from __future__ import annotations

from fastapi import APIRouter
from fastapi.responses import HTMLResponse

from . import public_pages as P
from .brand import brand

router = APIRouter()

UPDATED = "16 December 2026"
CONTACT = "hello@ai-assaymark.ai"


def _body() -> str:
    return f"""
<h1>Terms of use</h1>
<p class="note">Last updated {UPDATED}.</p>

<h2>1. Who we are and these terms</h2>
<p>AssayMark (ai-assaymark.ai, its badges, API and the MCP lookup at <code>/mcp</code>, together
"the Service") is operated by [OPERATOR LEGAL NAME], [OPERATOR POSTAL ADDRESS] ("we"). By using
the Service you accept these terms. If you use it for an organisation, you accept them for that
organisation. Our <a href="/privacy">privacy notice</a> explains how we handle personal data.</p>

<h2>2. What the Service is, and is not</h2>
<p>{P._esc(P.DISCLAIMER)}</p>
<p>Assessments are produced automatically from public evidence at the time shown on each page and
may be incomplete, out of date or wrong. They express our heuristic estimate, not a statement
that any server, publisher or person has done anything wrong. They are not a security audit,
penetration test, certification, endorsement or professional advice. You remain responsible for
your own decision to connect, install or rely on any server, and for your own security review.</p>

<h2>3. Corrections and disputes</h2>
<p>If you maintain a server and believe its assessment is inaccurate, use the
<a href="/dispute">dispute form</a> or email <a href="mailto:{CONTACT}">{CONTACT}</a>. We review
disputes in good faith and correct, re-assess or annotate pages where the evidence supports it.</p>

<h2>4. Acceptable use</h2>
<p>Don't: overload, probe or attack the Service or bypass its rate limits; scrape it in bulk to
build a competing dataset; present our assessments without the notice above or as our
certification of a server; or use the Service to break the law or harass anyone. Badges may be
embedded as served, linking back to the server's page.</p>

<h2>5. Accounts</h2>
<p>Keep your sign-in secure and tell us about unauthorised use. We may suspend accounts that
break these terms.</p>

<h2>6. Our content</h2>
<p>We own the Service, its assessments and its software, except third-party material, which
belongs to its owners. Names and marks of assessed servers belong to their owners and are used
only to identify them.</p>

<h2>7. No warranty</h2>
<p>The Service is provided free of charge, "as is" and "as available". To the fullest extent the
law allows, we give no warranties or conditions, express or implied, including of accuracy,
fitness for a particular purpose, availability or non-infringement.</p>

<h2>8. Limitation of liability</h2>
<p>Nothing in these terms limits liability that cannot be limited by law, including for death or
personal injury caused by negligence, or for fraud. Subject to that, we are not liable for any
indirect or consequential loss, or for loss of profit, revenue, data, goodwill or business
opportunity, or for any loss arising from a decision to connect or not connect to a server. Our
total liability to you arising from the Service in any 12 months is limited to the greater of
the amount you paid us in that period and £100. If you use the Service as a consumer, you also
have legal rights these terms do not affect.</p>

<h2>9. Changes and ending</h2>
<p>We may change or withdraw the Service or these terms. We'll update the date above, and give
account holders notice of material changes. You can stop using the Service at any time.</p>

<h2>10. Law</h2>
<p>These terms are governed by [GOVERNING LAW, e.g. the laws of England and Wales], and its courts
have jurisdiction, except that consumers may also bring claims where they live.</p>

<h2>Contact</h2>
<p><a href="mailto:{CONTACT}">{CONTACT}</a></p>
"""


def render() -> str:
    b = brand()
    return (f'<!doctype html><html lang="en"><head><meta charset="utf-8">'
            f'<meta name="viewport" content="width=device-width,initial-scale=1">'
            f'<title>Terms of use: {P._esc(b["name"])}</title>'
            f'<link rel="canonical" href="{P._origin()}/terms">'
            f'<link rel="stylesheet" href="/static/tokens.css"><style>{P._PAGE_CSS}</style></head>'
            f'<body><main><a class="brand" href="/">{P._esc(b["name"])}</a>{_body()}</main></body></html>')


@router.get("/terms", response_class=HTMLResponse, include_in_schema=False)
def terms_page():
    return HTMLResponse(render(), headers={"Cache-Control": "public, max-age=3600"})
