"""The "Versions" section of a public page, and the same facts as JSON.

A rating is read from a listing's public text; release code is not read. This section adds, for
each release of the package the listing links to, what public advisories say about that exact
release. Two releases differ here only where a public advisory says so. Every claim shown is the
advisory's: it carries the advisory id, its date and a link.

Rules:

* A release no advisory names reads "No public advisory we read names this version". That is not
  a finding that it is safe, and the section says so once, under the table.
* Only a release reported as compromised gets a rating of its own. Others carry the listing's
  rating. A release an advisory may concern, where that could not be settled, carries none.
* A release that could not be installed when checked, and that no advisory names, carries no
  rating: a listing rating for something nobody can install would mislead.
* A report that cannot be cited is not repeated.
* What the registry showed is always given with the date it was checked.
* When the listing's own rating is not shown (not scored, held back, unrated), no per-release
  rating is shown either: only the standing.
* A reported release is never dropped from the table to make room for an unreported one.
* Nothing is looked up at request time (app/version_ratings_store.py reads a shipped file).
* Off unless VERSION_RATINGS=1.
"""
from __future__ import annotations

import html
import re
from typing import Any, Optional
from urllib.parse import quote

import version_ratings as _rules

from . import version_ratings_store as _store

SCHEMA = "version_ratings/1"
MAX_ROWS = 12
MAX_JSON_VERSIONS = 200
RATING_COLUMN = "Listing rating with advisories"
LEAD = ("This rating is read from the public listing. Release code is not read, so two releases "
        "differ in this table only where a public advisory says so.")
LEAD_NO_RATING = ("The table shows what public advisories say about each release. Release code is "
                  "not read, so two releases differ in this table only where a public advisory says so.")
NOTE = "No public advisory we read names this version. That is not a finding that it is safe."
METHOD = ("The listing's rating plus what public advisories say about each release. Release code is "
          "not read, so two releases differ here only where a public advisory says so.")
STANDING_WORDS = {
    "reported_compromised": "Reported as compromised in a public advisory",
    "reported_vulnerable": "A public advisory reports a vulnerability affecting this version",
    "unclear": "A public advisory may concern this version; it could not be settled from the advisory",
    "no_report": "No public advisory we read names this version",
}
# One sentence for each way an advisory can leave a release unsettled. A reason not listed here
# reads as STANDING_WORDS["unclear"].
UNCLEAR_WORDS = {
    "whole_package_claim": ("A public advisory covers this package as a whole; it does not say "
                            "whether this version is affected"),
    "first_release_named": ("A public advisory reports this package's first release as compromised; "
                            "it does not say whether this later version is affected"),
    "published_after_advisory": ("A public advisory reports earlier versions as compromised and "
                                 "gives no end; this version was published after it"),
}
NOT_CITED = ("Whether a public advisory concerns this version could not be settled; no advisory "
             "could be cited")
GONE_WORDS = "No longer on the registry; no public advisory we read names this version"
NOT_SETTLED = "Not settled"
NO_DATE = "date not recorded"
# What an advisory is, in the words the page may use (the data file's own word is never shown).
ADVISORY_KINDS = {"malicious": "compromise_report", "vulnerability": "vulnerability"}
TIER_CSS = {"LOW": "var(--risk-low)", "MEDIUM": "var(--risk-medium)", "HIGH": "var(--risk-high)",
            "CRITICAL": "var(--risk-critical)"}
_DATE = re.compile(r"\d{4}-\d{2}-\d{2}")
_REASON = re.compile(r"[a-z_]{3,40}")

# Scoped to this section. On a narrow screen each release becomes a labelled card, so the
# standing is readable without scrolling sideways.
_CSS = """
.vr-wrap{overflow-x:auto;-webkit-overflow-scrolling:touch}
.vr td.v,.vr td.d{white-space:nowrap}
.vr td.s{min-width:180px}
.vr th{vertical-align:bottom}
.vr th.reg{min-width:118px}
.vr .cur{display:block;width:max-content;max-width:104px;margin:4px 0 0;padding:2px 7px;border:1px solid var(--border);border-radius:8px;color:var(--text-2);font-family:var(--font-ui);font-size:var(--fs-caption);line-height:1.3;white-space:normal}
.vr .dot{width:8px;height:8px;margin-right:6px}
.vr .rate{white-space:nowrap;font-weight:600}
.vr .norate{color:var(--text-3);font-weight:400}
.vr .adv a,.vr .adv .when{white-space:nowrap}
.vr .adv .when{color:var(--text-3)}
@media(max-width:640px){
.vr,.vr tbody{display:block}
.vr thead{position:absolute;width:1px;height:1px;overflow:hidden;clip:rect(0 0 0 0)}
.vr tr{display:block;margin:0 0 10px;padding:6px 12px;border:1px solid var(--border);border-radius:8px;background:var(--surface-1)}
.vr td{display:flex;gap:10px;border:0;padding:4px 0}
.vr td::before{content:attr(data-l);flex:0 0 36%;color:var(--text-3);font-family:var(--font-ui);font-weight:400;white-space:normal}
.vr td.v,.vr td.d,.vr .rate{white-space:normal}
.vr td.s{min-width:0}
.vr .cur{max-width:none}
.vr td.none{display:none}
.vr td>span.c{min-width:0;overflow-wrap:anywhere}
}
"""


def _esc(s) -> str:
    return html.escape("" if s is None else str(s), quote=True)


def _record(view: dict) -> Optional[dict]:
    """The stored record for the first of this server's packages that has one, or None (off, no exact
    package link on any listing, no record)."""
    if not _rules.enabled():
        return None
    for url in package_urls(view):
        record = _store.for_url(url)
        if isinstance(record, dict) and isinstance(record.get("versions"), list):
            return record
    return None


def package_urls(view: dict) -> list:
    """The package pages to read for this server: every listing's (public_pages._package_listings), or the
    shown listing's own link when the view does not carry them."""
    return view["package_urls"] if view.get("package_urls") is not None else [view.get("url")]


def _listing_tier(view: dict) -> Optional[str]:
    """The listing's tier when the page shows one, else None."""
    tier = view.get("tier")
    if view.get("status") != "scored" or view.get("held_back") or tier not in TIER_CSS:
        return None
    return tier


def day(value: Any) -> Optional[str]:
    """A YYYY-MM-DD date exactly, else None. Nothing else from the file is shown as a date."""
    return value if isinstance(value, str) and _DATE.fullmatch(value) else None


def checked_words(record: dict) -> str:
    """'on 2026-12-24', or '(date not recorded)': how a statement about the registry is dated."""
    checked = day(record.get("checked"))
    return f"on {checked}" if checked else f"({NO_DATE})"


def registry_column(record: dict) -> str:
    return f"On the registry when checked ({day(record.get('checked')) or NO_DATE})"


def registry_note(record: dict) -> Optional[str]:
    """What to say when the package has no current release, else None."""
    checked = day(record.get("checked"))
    if record.get("registry_removed") is True:
        return ("The registry has replaced this package with a security notice "
                f"({'checked ' + checked if checked else NO_DATE}).")
    if not record.get("current"):
        return (f"No release of this package could be installed from {record.get('registry')} "
                f"when we checked {checked_words(record)}.")
    return None


def unrated(record: dict, entry: dict) -> bool:
    """True when a release no advisory names must carry no rating: nothing of this package, or not
    this release, could be installed when checked."""
    return not record.get("current") or entry.get("installable") is False


def gone(record: dict, entry: dict) -> bool:
    """True when the words for such a release say it is no longer on the registry."""
    return unrated(record, entry) and entry.get("installable") is not True


def standing_text(standing: Any, reason: Any = None, *, cited: bool = True, is_gone: bool = False) -> str:
    """The plain words for one release's standing."""
    if standing == "no_report":
        return GONE_WORDS if is_gone else STANDING_WORDS["no_report"]
    if not cited:
        return NOT_CITED
    if standing in ("reported_compromised", "reported_vulnerable"):
        return STANDING_WORDS[standing]
    return UNCLEAR_WORDS.get(reason, STANDING_WORDS["unclear"]) if isinstance(reason, str) \
        else STANDING_WORDS["unclear"]


def _advisories(entry: dict) -> list[dict]:
    out = []
    for a in entry.get("advisories") or []:
        if not isinstance(a, dict) or not a.get("id"):
            continue
        out.append({"id": str(a["id"]), "kind": ADVISORY_KINDS.get(a.get("kind"), "advisory"),
                    "published": day(a.get("published")), "url": _rules.advisory_url(str(a["id"]))})
    return out


def _is_current(record: dict, entry: dict) -> bool:
    current = record.get("current")
    return bool(current) and entry.get("version") == current


def _shown(record: dict, listing_tier: Optional[str]) -> list[dict]:
    """Every release held, as it is shown: the same dict feeds the table and the JSON."""
    out = []
    for e in record["versions"]:
        if not isinstance(e, dict):
            continue
        advisories = _advisories(e)
        standing = e.get("standing")
        if standing != "no_report" and (standing not in STANDING_WORDS or not advisories):
            standing = "unclear"          # a report we cannot cite is not repeated
        reason = e.get("reason") if standing == "unclear" else None
        reason = reason if isinstance(reason, str) and _REASON.fullmatch(reason) else None
        tier = None
        if listing_tier is not None and not (standing == "no_report" and unrated(record, e)):
            tier = _rules.version_tier(standing, listing_tier)
            tier = tier if tier in TIER_CSS else None
        out.append({
            "version": e.get("version"), "published": day(e.get("published")),
            "installable": e.get("installable") is True, "current": _is_current(record, e),
            "standing": standing,
            "standing_text": standing_text(standing, reason, cited=bool(advisories),
                                           is_gone=gone(record, e)),
            "reason": reason, "tier": tier, "advisories": advisories,
        })
    return out


def _ordered(shown: list[dict]) -> list[dict]:
    """Reported as compromised, then reported vulnerable, then the current release, then the
    unsettled, then the rest; newest first inside each group (the file's own order)."""
    def rank(e: dict) -> int:
        if e["standing"] == "reported_compromised":
            return 0
        if e["standing"] == "reported_vulnerable":
            return 1
        if e["current"]:
            return 2
        return 3 if e["standing"] == "unclear" else 4
    return sorted(shown, key=rank)       # sorted() is stable, so the file's order holds in a group


def _capped(shown: list[dict]) -> list[dict]:
    """At most MAX_JSON_VERSIONS for the JSON, in the file's order. Reported releases are all kept
    whatever the cap, then the current release, then the newest."""
    if len(shown) <= MAX_JSON_VERSIONS:
        return shown
    ranked = _ordered(shown)
    reported = sum(1 for e in ranked if e["standing"] in ("reported_compromised", "reported_vulnerable"))
    keep = {id(e) for e in ranked[:max(MAX_JSON_VERSIONS, reported)]}
    return [e for e in shown if id(e) in keep]


def _versions_json_path(view: dict) -> str:
    return "/versions/" + quote(str(view.get("server_id") or ""), safe="")


def _cell(label: str, inner: str, cls: str = "") -> str:
    attr = f' class="{cls}"' if cls else ""
    return f'<td{attr} data-l="{_esc(label)}"><span class="c">{inner}</span></td>'


def _row_html(record: dict, e: dict, with_rating: bool) -> str:
    version = _esc(e["version"])
    if e["current"]:
        version += '<span class="cur">current release when checked</span>'
    cells = [
        _cell("Version", version, "v"),
        _cell("Published", _esc(e["published"] or "Not recorded"), "d"),
        _cell(registry_column(record), "Yes" if e["installable"] else "No"),
        _cell("Standing", _esc(e["standing_text"]), "s"),
    ]
    if with_rating:
        if e["tier"]:
            rating = (f'<span class="rate"><span class="dot" style="background:{TIER_CSS[e["tier"]]}">'
                      f'</span>{_esc(e["tier"])}</span>')
        elif e["standing"] == "unclear":
            rating = ('<span class="rate"><span class="dot" style="background:var(--risk-unknown)">'
                      f'</span>{NOT_SETTLED}</span>')
        else:
            rating = '<span class="rate norate" title="No rating">&ndash;</span>'
        cells.append(_cell(RATING_COLUMN, rating))
    links = []
    for a in e["advisories"]:
        when = f' <span class="when">{_esc(a["published"])}</span>' if a["published"] else ""
        name = (f'<a href="{_esc(a["url"])}" rel="nofollow noopener">{_esc(a["id"])}</a>'
                if a["url"] else _esc(a["id"]))
        links.append(f'<span class="adv">{name}{when}</span>')
    cells.append(_cell("Advisory", "<br>".join(links), "") if links else _cell("Advisory", "None", "none"))
    return "<tr>" + "".join(cells) + "</tr>"


def _more_words(left: list[dict]) -> str:
    """'8 more releases, including 3 reported as compromised, in the JSON'."""
    n = len(left)
    hidden = sum(1 for e in left if e["standing"] == "reported_compromised")
    noun = "release" if n == 1 else "releases"
    if hidden:
        return f"{n} more {noun}, including {hidden} reported as compromised, in the JSON"
    return f"{n} more {noun} in the JSON"


def section_html(view: dict) -> str:
    """The "Versions" section for a public page. "" when off or no record is held."""
    record = _record(view)
    if record is None:
        return ""
    listing_tier = _listing_tier(view)
    shown = _shown(record, listing_tier)
    if not shown:
        return ""
    in_json = _capped(shown)
    ranked = _ordered(in_json)
    rows, left = ranked[:MAX_ROWS], ranked[MAX_ROWS:]
    with_rating = listing_tier is not None
    heads = ["Version", "Published", registry_column(record), "Standing"]
    if with_rating:
        heads.append(RATING_COLUMN)
    heads.append("Advisory")
    table = ('<div class="vr-wrap"><table class="vr"><thead><tr>'
             + "".join(f'<th class="reg">{_esc(h)}</th>' if i == 2 else f"<th>{_esc(h)}</th>"
                       for i, h in enumerate(heads)) + "</tr></thead><tbody>"
             + "".join(_row_html(record, e, with_rating) for e in rows) + "</tbody></table></div>")
    package = (f'<p class="note">Package: <span style="font-family:var(--font-mono)">'
               f'{_esc(record.get("package"))}</span> on {_esc(record.get("registry"))}.')
    no_current = registry_note(record)
    if no_current:
        package += " " + _esc(no_current)
    cut_current = next((e for e in left if e["current"]), None)
    if cut_current is not None:
        package += (f' Current release when checked ({_esc(day(record.get("checked")) or NO_DATE)}): '
                    f'{_esc(cut_current["version"])}. It is not in the table below; it is in the JSON.')
    package += "</p>"
    path = _esc(_versions_json_path(view))
    if left:
        more_html = f'<a href="{path}" rel="nofollow">{_esc(_more_words(left))}</a>'
    else:
        more_html = f'<a href="{path}" rel="nofollow">This table as JSON</a>'
    checked = day(record.get("checked"))
    foot = (f'<p class="note">{_esc(NOTE)} What an advisory says is the advisory\'s claim, shown '
            f'with its id and date.{f" Advisories read on {_esc(checked)}." if checked else ""} '
            f'{more_html}.</p>')
    return (f'<section id="versions" aria-labelledby="versions-h"><style>{_CSS}</style>'
            f'<h2 id="versions-h" style="font-size:var(--fs-h2);margin:28px 0 4px">Versions</h2>'
            f'<p class="note">{_esc(LEAD if with_rating else LEAD_NO_RATING)}</p>{package}{table}{foot}'
            f'</section>')


def versions_payload(view: dict) -> Optional[dict]:
    """The same facts as JSON: at most MAX_JSON_VERSIONS releases, every reported one among them.
    None when off or no record is held."""
    record = _record(view)
    if record is None:
        return None
    listing_tier = _listing_tier(view)
    shown = _shown(record, listing_tier)
    versions = _capped(shown)
    return {
        "schema": SCHEMA, "package": record.get("package"), "registry": record.get("registry"),
        "checked": day(record.get("checked")), "current": record.get("current") or None,
        "registry_removed": record.get("registry_removed") is True,
        "registry_note": registry_note(record),
        "listing_tier": listing_tier, "versions": versions,
        "truncated": len(versions) < len(shown), "versions_total": len(shown),
        "note": NOTE, "method": METHOD,
    }
