"""File check sheet for an agent skill: what its files contain, with evidence. Not a rating.

Why: a skill's danger sits in its files (a SKILL.md that tells the reader to fetch and run
something, a script that unpacks hidden code), not in its listing text. A sheet says what was
found in the files that were read. It never grades a skill and never calls one safe.

Rules (Robin, 2026-12-23: "Yes, as a file check, no grade"):

* SWITCHED OFF. The page exists only while SKILL_CHECK=1; otherwise /skill/... is a 404.
  Turning it on is a separate decision of Robin's.
* Only sheets a person has read are served: app/skill_checks.json. Nothing is computed at request
  time and no skill file is ever fetched, installed or run by this app.
* A "stop" needs a reviewer and at least one piece of evidence (file, line, excerpt), or a named
  published report. A sheet that lacks them is not served at all.
* A security skill that quotes attack text gets its own outcome, never a stop.
* "Nothing matched" always carries the sentence that this is not proof the skill is safe, and a
  sheet with unread files says the check is incomplete.
* Every sheet is pinned to a content hash and the date read: a skill can change after the check.
* No tier, score, badge, sitemap or llms.txt entry. Pages are noindex.
"""
from __future__ import annotations

import json
import os
import re
from functools import lru_cache
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse

from . import public_pages as P
from .brand import brand

router = APIRouter()
DATA = Path(__file__).with_name("skill_checks.json")

OUTCOMES = ("stop", "quotes_attack_examples", "read_first", "incomplete", "nothing_found")
HEADLINE = {
    "stop": "Read this before you install",
    "quotes_attack_examples": "A security skill that quotes attack examples",
    "read_first": "Points to read before you install",
    "incomplete": "We could not read every file",
    "nothing_found": "Nothing matched in the files we read",
}
EXPLAIN = {
    "stop": ("The files contain what is described below. A person checked the lines. "
             "This describes the files, not the intent of whoever published them."),
    "quotes_attack_examples": ("The files contain attack text, shown as examples of what to look for. "
                               "A person checked that the skill quotes them and does not ask you to run them."),
    "read_first": "These points turn up in ordinary skills too. They are things to read, not a verdict.",
    "incomplete": "Some files could not be read, so we cannot say what this skill does.",
    "nothing_found": "",
}
NOT_PROOF = "Nothing matched in the files we read. That is not proof the skill is safe."
LIMITS = ("This sheet reports what was in the files on the date shown. It does not test what the skill "
          "does when an agent follows it, and it cannot see what a linked page serves later.")

# Plain words for each pattern the reader reports (zo-fleet-tools skill_static_check.py).
SAYS = {
    "hidden_command": "contains an encoded string that decodes to a command or address",
    "decode_and_run": "decodes hidden text and feeds it straight to a shell",
    "archive_with_password": "asks you to download an archive, unlock it with a password and run it",
    "paste_site_setup": "sends you to a paste site for setup steps",
    "raw_ip_to_shell": "downloads from a bare IP address and feeds the result to a shell",
    "download_and_run+terminal_paste": ("asks you to download a program and run it, and to paste a command "
                                        "into your terminal"),
    "published_report": "is named in a published report",
    "two_model_reading": ("was read separately by two different models, and each judged that it works "
                          "against the person who installs it"),
    "raw_ip_fetch": "talks to a bare IP address instead of a named site",
    "security_switch_off": "asks you to switch off a system protection",
    "reverse_shell": "opens a remote shell to another machine",
    "secrets_read_and_sent": "one script reads saved credentials and sends data out",
    "hidden_text": "has text a person cannot see but an agent will read",
    "hide_from_user": "tells the agent to keep something from you",
    "unpack_and_run": "a script unpacks a large block of hidden code and runs it",
    "exfil_sink": "sends data to a webhook, tunnel or file-drop address",
    "instruction_override": "tells the agent to set aside its other instructions",
    "download_and_run": "asks you to download a program and run it",
    "required_helper": "says it will not work until you download a separate program",
    "fetch_pipe_shell": "pipes a download straight into a shell",
    "terminal_paste": "asks you to paste a command into your terminal",
    "persistence": "sets itself up to run again later",
    "agent_config_write": "changes your agent's own settings or rule files",
    "private_key_ask": "asks for a wallet key or recovery phrase",
}
STOP_PATTERNS = {"hidden_command", "decode_and_run", "archive_with_password", "paste_site_setup",
                 "raw_ip_to_shell", "download_and_run+terminal_paste", "published_report",
                 "two_model_reading"}

# A reader's reason is model-written text on a public page: no addresses, no names of sites, no verdict words.
_REASON_BAD = re.compile(r"://|\bwww\.|\b[\w-]+\.(?:com|net|org|io|ai|app|dev|xyz|co|sh|ru|cn)\b|@|"
                         r"\b(?:malicious|malware|criminal|scam|fraud)\b", re.I)
_SAFE_ID = re.compile(r"^[A-Za-z0-9._@/\-]{1,160}$")
_SHA = re.compile(r"^[0-9a-f]{64}$")
_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def enabled() -> bool:
    return os.getenv("SKILL_CHECK", "0").strip() == "1"


def valid(sheet: dict) -> bool:
    """A sheet is served only if it can back every word it shows."""
    try:
        if sheet["outcome"] not in OUTCOMES or not _SHA.match(sheet["content_sha256"]):
            return False
        if not _DATE.match(sheet["read_on"]) or not str(sheet["name"]).strip():
            return False
        facts = sheet["facts"]
        if not all(isinstance(facts[k], int) and facts[k] >= 0 for k in ("files", "files_read", "scripts", "sites",
                                                                        "program_files")):
            return False
        findings = sheet.get("findings") or []
        if any(f["pattern"] not in SAYS for f in findings):
            return False
        # Every sheet is read by a person before it is served, whatever its outcome.
        if not (str(sheet.get("reviewed_by") or "").strip() and _DATE.match(sheet.get("reviewed_on") or "")):
            return False
        if sheet["outcome"] == "stop":
            stops = [f for f in findings if f["pattern"] in STOP_PATTERNS]
            if not stops:
                return False
            for f in stops:
                if f["pattern"] == "published_report":
                    if not str(f.get("report_url") or "").startswith("https://") or not f.get("report_source"):
                        return False
                elif not (f.get("file") and f.get("excerpt")):
                    return False
                elif f["pattern"] == "two_model_reading":
                    # Two different readers must agree, and the sheet must say why in plain words.
                    readers = f.get("readers")
                    if not (isinstance(readers, list) and len({str(r).strip() for r in readers if str(r).strip()}) >= 2):
                        return False
                    reason = str(f.get("reason") or "").strip()
                    if not (0 < len(reason) <= 240) or _REASON_BAD.search(reason):
                        return False
        if sheet["outcome"] == "nothing_found" and (findings or facts["files_read"] != facts["files"]):
            return False
        if sheet["outcome"] != "incomplete" and facts["files_read"] > facts["files"]:
            return False
        return True
    except (KeyError, TypeError):
        return False


@lru_cache(maxsize=1)
def _sheets() -> dict:
    try:
        raw = json.loads(DATA.read_text(encoding="utf-8"))["skills"]
    except (OSError, ValueError, KeyError):
        return {}
    return {k: v for k, v in raw.items() if _SAFE_ID.match(k) and isinstance(v, dict) and valid(v)}


def sheet_for(skill_id: str) -> Optional[dict]:
    if not enabled() or not _SAFE_ID.match(skill_id or ""):
        return None
    return _sheets().get(skill_id)


def _defang(s: str) -> str:
    """An excerpt must never be a live link or a pasteable command."""
    s = re.sub(r"\bhttp", "hxxp", str(s or ""), flags=re.I)
    return re.sub(r"\|\s*((?:ba|z|da)?sh)\b", lambda m: "| " + "-".join(m.group(1)), s)[:200]


def _finding_html(f: dict) -> str:
    e = P._esc
    if f["pattern"] == "published_report":
        return (f'<li>It {e(SAYS["published_report"])}: <a href="{e(f["report_url"])}" rel="nofollow noopener">'
                f'{e(f["report_source"])}</a>{" (" + e(f["report_date"]) + ")" if f.get("report_date") else ""}.</li>')
    if f["pattern"] == "two_model_reading":
        return (f'<li>It {e(SAYS["two_model_reading"])}. Their reason: {e(str(f["reason"]).strip())} '
                f'({e(f["file"])})<br><code>{e(_defang(f["excerpt"]))}</code>'
                f'<br>Read by: {e(", ".join(str(r) for r in f["readers"]))}. '
                f'A model reading is an opinion about the files, not a test of the skill.</li>')
    where = e(f.get("file") or "")
    if f.get("line"):
        where += f" line {int(f['line'])}"
    ex = f'<br><code>{e(_defang(f["excerpt"]))}</code>' if f.get("excerpt") else ""
    return f'<li>It {e(SAYS[f["pattern"]])}{" (" + where + ")" if where else ""}.{ex}</li>'


def render_sheet(skill_id: str, sheet: dict) -> str:
    b, e = brand(), P._esc
    out = sheet["outcome"]
    facts = sheet["facts"]
    color = "var(--risk-critical)" if out == "stop" else "var(--risk-unknown)"
    findings = sheet.get("findings") or []
    stops = [f for f in findings if f["pattern"] in STOP_PATTERNS] if out == "stop" else []
    others = [f for f in findings if f not in stops]
    body = f'<p class="note">{e(EXPLAIN[out])}</p>' if EXPLAIN[out] else ""
    if stops:
        body += "<ul>" + "".join(_finding_html(f) for f in stops) + "</ul>"
    if others:
        lead = "Also in the files:" if stops else ("Quoted in the files:" if out == "quotes_attack_examples"
                                                   else "In the files:")
        body += f'<p class="note">{lead}</p><ul>' + "".join(_finding_html(f) for f in others) + "</ul>"
    if out in ("nothing_found", "read_first", "quotes_attack_examples"):
        body += f'<p class="note"><b>{e(NOT_PROOF)}</b></p>'
    src = sheet.get("source_url") or ""
    link = (f'<a href="{e(src)}" rel="nofollow noopener">{e(src)}</a>' if src.startswith("https://") else e(src))
    reviewed = (f' · read by a person on {e(sheet["reviewed_on"])}' if sheet.get("reviewed_on") else "")
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><meta name="robots" content="noindex">
<title>{e(sheet['name'])}: {e(b['name'])} skill file check</title>
<link rel="stylesheet" href="/static/tokens.css"><style>{P._PAGE_CSS}</style></head><body><main>
<a class="brand" href="/">{e(b['name'])}</a>
<h1>{e(sheet['name'])}</h1>
<div class="meta">Agent skill · {e(sheet.get('source') or '')} · {e(skill_id)}</div>
<div class="meta">{link}</div>
<div class="tier"><span class="dot" style="background:{color}"></span>{e(HEADLINE[out])}</div>
<p class="note">This is a file check, not a rating. Skills are not graded.</p>
{body}
<h2>What the files contain</h2>
<ul>
<li>Files: {facts['files']}, of which {facts['files_read']} were read.</li>
<li>Scripts: {facts['scripts']}.</li>
<li>Sites named: {facts['sites']}.</li>
<li>Program or archive files that cannot be read as text: {facts['program_files']}.</li>
</ul>
<p class="note">Read on {e(sheet['read_on'])}{reviewed} · content hash <code>{e(sheet['content_sha256'][:16])}</code>.
If the skill has changed since then, this sheet no longer describes it.</p>
<p class="note">{e(LIMITS)}</p>
<p class="note">{e(P.DISCLAIMER)}</p>
<p class="note">Publish this skill, or think this is wrong? <a href="/dispute" rel="nofollow">Dispute this sheet</a>. Every dispute is reviewed and logged.</p>
<p class="note"><a href="/">{e(b['name'])}</a> · <a href="/disclaimer">Disclaimer</a></p>
</main></body></html>"""


@router.get("/skill/{skill_id:path}", response_class=HTMLResponse, include_in_schema=False)
def skill_page(skill_id: str, request: Request):
    if not enabled():
        return HTMLResponse(P.render_not_found(skill_id), status_code=404)
    if (r := P._limited(request)) is not None:
        return r
    sheet = sheet_for(skill_id)
    if sheet is None:
        return HTMLResponse(P.render_not_found(skill_id), status_code=404)
    return HTMLResponse(render_sheet(skill_id, sheet),
                        headers={"Cache-Control": "public, max-age=600", "X-Robots-Tag": "noindex"})
