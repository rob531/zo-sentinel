"""Public privacy notice at /privacy (DRAFT for Robin's review, 2026-12-16).

Plain-HTML, no scripts, no cookies. Describes only what the code actually
collects (see app/traffic.py, app/models.py, app/public_pages.py rate limiter,
app/mcp_endpoint.py). Bracketed [OPERATOR ...] fields must be filled in by the
operator before this is linked from listings.
"""
from __future__ import annotations

from fastapi import APIRouter
from fastapi.responses import HTMLResponse

from . import public_pages as P
from .brand import brand

router = APIRouter()

UPDATED = "16 December 2026"
CONTACT = "hello@ai-assaymark.ai"

_BODY = f"""
<h1>Privacy notice</h1>
<p class="note">Last updated {UPDATED}.</p>

<h2>Who we are</h2>
<p>AssayMark (ai-assaymark.ai) is operated by [OPERATOR LEGAL NAME], [OPERATOR POSTAL ADDRESS]
("we"). We are the controller of the personal data described here. Contact:
<a href="mailto:{CONTACT}">{CONTACT}</a>.</p>

<h2>What we collect and why</h2>
<ul>
<li><b>Looking up a server</b> (web pages, badges, the public MCP lookup at <code>/mcp</code>):
no account is needed. We do not store your lookup queries with anything that identifies you.
We keep daily <i>aggregate</i> counts (page type, response status, a coarse browser/crawler class
and the referring website's host name) with no IP address, user id or query text. Your IP address
is held in memory for a few minutes only, to rate-limit abuse, and is not written to our database.</li>
<li><b>Notice acknowledgement</b>: a cookie <code>consent_ack</code> (30 days) records that you
ticked the heuristics notice, so we don't ask again. It holds no identifier.</li>
<li><b>Accounts and the waitlist</b>: if you join the waitlist or sign up, our sign-in provider
(Clerk) collects your email address and, if you use a social sign-in, your name. We store your
email and account id to run your account and contact you about it. Legal basis: performance of a
contract (UK/EU GDPR Art. 6(1)(b)).</li>
<li><b>Disputes</b>: if you dispute an assessment, we keep what you submit and your account id
to review it. Legal basis: legitimate interests in accurate assessments (Art. 6(1)(f)).</li>
<li><b>Email</b>: if you email us we keep the correspondence. We may email maintainers of assessed
servers at publicly listed project contact addresses about their server's page or badge
(legitimate interests, Art. 6(1)(f); information under Art. 14). Reply "stop" and we won't
contact you again.</li>
<li><b>Operational logs</b>: our hosting and network providers keep short-lived technical logs
(which can include IP addresses) to run and protect the service.</li>
</ul>
<p>We do not sell or share personal information for cross-context behavioural advertising, we use
no advertising or analytics trackers, and we make no automated decisions about you with legal or
similarly significant effects. Assessments are about servers, not people.</p>

<h2>Who processes it for us</h2>
<p>Fly.io (hosting and database), Cloudflare (DNS, network protection and email routing), Clerk
(sign-in and waitlist), Google (email). Some are in the United States. Where UK or EU personal
data is transferred, we rely on the provider's adequacy certification (e.g. the EU-US Data
Privacy Framework and UK extension) or standard contractual clauses / the UK International Data
Transfer Addendum (UK/EU GDPR Art. 44-46).</p>

<h2>How long we keep it</h2>
<p>Account data: while your account exists, then deleted within 30 days of a deletion request.
Waitlist entries that are never invited: up to 12 months. Disputes: as long as the assessment they
concern is published. Aggregate counts contain no personal data and may be kept indefinitely.</p>

<h2>Your rights</h2>
<p>Under the UK GDPR, the Data Protection Act 2018 and the EU GDPR you can ask for access,
correction, deletion, restriction, portability, and object to processing based on legitimate
interests (Arts. 15-21). California residents have equivalent rights under the CCPA as amended by
the CPRA, including to know, delete and correct, and not to be discriminated against for using
them. Email <a href="mailto:{CONTACT}">{CONTACT}</a>; we reply within one month. You may complain
to the UK Information Commissioner's Office (ico.org.uk) or your local data protection
authority.</p>

<h2>Children</h2>
<p>AssayMark is a professional tool and is not directed at children under 16.</p>

<h2>Changes</h2>
<p>We'll update the date above when this notice changes, and email account holders about material
changes.</p>
"""


def render() -> str:
    b = brand()
    return (f'<!doctype html><html lang="en"><head><meta charset="utf-8">'
            f'<meta name="viewport" content="width=device-width,initial-scale=1">'
            f'<title>Privacy notice: {P._esc(b["name"])}</title>'
            f'<link rel="canonical" href="{P._origin()}/privacy">'
            f'<link rel="stylesheet" href="/static/tokens.css"><style>{P._PAGE_CSS}</style></head>'
            f'<body><main><a class="brand" href="/">{P._esc(b["name"])}</a>{_BODY}'
            f'<p class="note">{P._esc(P.DISCLAIMER)}</p></main></body></html>')


@router.get("/privacy", response_class=HTMLResponse, include_in_schema=False)
def privacy_page():
    return HTMLResponse(render(), headers={"Cache-Control": "public, max-age=3600"})
