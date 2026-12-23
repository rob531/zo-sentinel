#!/usr/bin/env python3
"""Read a server's published description and say which of the three roles it states.

    python tools/combination/derive_roles.py <folder of description texts> <ids.json> <out.json>

Input: one text file per identity (first line = where it came from: npm, pypi or github; the rest is
the package's own description and README), named sha1(identity)[:16].txt, and ids.json mapping
identity -> anything. Output: {identity: {"roles": {role: ["strong", why, quote]}, "source": ...}}.

A role is claimed only when the text itself says so, and the sentence that says it is kept as the
quote. This is a reader, not a judge: it never looks at code, never feeds a rating, and a derived
role is always shown as lower confidence than a hand-read one. No network, no database.
"""
from __future__ import annotations

import hashlib
import json
import re
import sys
from pathlib import Path

U, P, O = "untrusted_input", "private_data", "way_out"

# (role, why, pattern). Patterns are matched on lower-cased text with code blocks and badges removed.
RULES = [
    (U, "its documentation says it searches the web",
     r"\b(web|internet|google|bing|brave|duckduckgo|tavily|exa|serp\w*) search\b|\bsearch(es|ing)? (the|across the) (web|internet)\b|\bweb search\w*"),
    (U, "its documentation says it returns web pages",
     r"\b(scrap(e|es|ing)|crawl(s|ing|er)?)\b.{0,60}\b(web|site|page|url|content)|\b(fetch|retriev|extract|read|convert)\w*\b.{0,40}\b(urls?|web ?pages?|websites?|webpages?)\b"),
    (U, "its documentation says it drives a browser",
     r"\bbrowser automation\b|\bautomat\w+ (a |the |your )?(web )?browser\b|\bheadless (browser|chrome|chromium)\b|\b(playwright|puppeteer|selenium)\b.{0,80}\b(navigat|click|screenshot|page)"),
    (U, "its documentation says it returns mail or messages from other people",
     r"\b(read|list|search|fetch|retriev|get)\w*\b.{0,30}\b(e-?mails?|inbox|mailbox)\b|\b(whatsapp|telegram|discord|imessage|sms)\b.{0,60}\bmessages?\b"),
    (U, "its documentation says it returns issues or pull requests",
     r"\b(issues?|pull requests?|merge requests?)\b.{0,60}\b(github|gitlab|bitbucket)\b|\b(github|gitlab|bitbucket)\b.{0,60}\b(issues?|pull requests?|merge requests?)\b"),
    (U, "its documentation says it returns posts written by the public",
     r"\b(tweets?|subreddits?|reddit (posts?|threads?|comments?)|youtube (videos?|transcripts?|comments?)|video transcripts?|rss feeds?|hacker ?news|news articles?)\b"),
    (P, "its documentation says it reads local files",
     r"\b(read|write|edit|list|search|access|manag)\w*\b.{0,25}\b(local )?(files?|director(y|ies)|folders?)\b.{0,40}\b(on|in|from|within) (your|the) (local|machine|computer|disk|system|file ?system|workspace|project|codebase|repo)|\bfile ?system (access|operations)\b|\b(local|your) (files|file ?system|codebase)\b"),
    (P, "its documentation says it queries a database",
     r"\b(postgres\w*|mysql|mariadb|sqlite|mongodb|redis|bigquery|snowflake|clickhouse|duckdb|sql server|mssql|oracle|dynamodb|firestore|supabase|neo4j|elasticsearch|databases?)\b.{0,80}\b(quer(y|ies)|schemas?|tables?|collections?|read-only access|sql)\b|\b(execut|run)\w*\b.{0,15}\b(sql|quer(y|ies))\b"),
    (P, "its documentation says it reads a mailbox, calendar or documents",
     r"\b(your|user'?s?|users'?) (e-?mails?|inbox|mailbox|calendars?|contacts|notes|documents|vault|google drive|onedrive|dropbox|workspace|notion|slack)\b|\b(gmail|outlook|google calendar|google drive|google sheets|notion|obsidian|confluence|jira|sharepoint|onedrive)\b.{0,60}\b(read|search|list|access|manag|creat)\w*"),
    (P, "its documentation says it reads private repositories",
     r"\bprivate repos(itor(y|ies))?\b|\b(github|gitlab|bitbucket)\b.{0,60}\b(repositor(y|ies)|code search|file contents)\b"),
    (P, "its documentation says it reads cloud resources",
     r"\b(aws|amazon web services|azure|gcp|google cloud|kubernetes|k8s|cloudflare)\b.{0,60}\b(resources?|accounts?|clusters?|buckets?|secrets?|deployments?|pods?)\b"),
    (P, "its documentation says it reads business records",
     r"\b(customers?|invoices?|payments?|orders?|subscriptions?|crm|contacts|deals|tickets|employees?|patients?)\b.{0,50}\b(data|records|list|search|retriev|manag|creat)\w*"),
    (P, "its documentation says it runs commands on a machine",
     r"\b(execut|run)\w*\b.{0,20}\b(shell|terminal|bash|arbitrary|system|cli|ssh) ?(commands?|scripts?|code)\b|\bshell (access|commands?)\b|\bterminal (access|commands?|sessions?)\b|\bremote (servers?|hosts?) (via|over|through) ssh\b"),
    (O, "its documentation says it requests any address",
     r"\b(fetch|retriev|scrap|crawl|extract|convert)\w*\b.{0,40}\b(any |arbitrary |a |given |the )?(urls?|web ?pages?|websites?|webpages?)\b|\b(make|send|perform)\w*\b.{0,15}\bhttp\w* requests?\b|\barbitrary (http|api) (requests?|calls?)\b"),
    (O, "its documentation says it drives a browser to any site",
     r"\bbrowser automation\b|\bautomat\w+ (a |the |your )?(web )?browser\b|\bheadless (browser|chrome|chromium)\b|\bnavigat\w+ to\b.{0,30}\b(urls?|pages?|sites?)"),
    (O, "its documentation says it runs commands, which can reach the network",
     r"\b(execut|run)\w*\b.{0,20}\b(shell|terminal|bash|arbitrary|system|cli|ssh) ?(commands?|scripts?|code)\b|\bshell (access|commands?)\b|\bterminal (access|commands?|sessions?)\b"),
    (O, "its documentation says it sends mail or posts publicly",
     r"\bsend\w*\b.{0,20}\b(e-?mails?|mail)\b|\b(post|publish|creat)\w*\b.{0,20}\b(tweets?|public (posts?|gists?|repositor(y|ies))|gists?|linkedin posts?|reddit posts?)\b"),
    (O, "its documentation says it writes to a code host",
     r"\b(create|update|comment on|merge)s?\b.{0,15}\b(issues?|pull requests?|merge requests?)\b.{0,60}\b(github|gitlab|bitbucket|repositor)|\b(create_issue|create_pull_request|create_merge_request|push_files|create_or_update_file)\b"),
]
COMPILED = [(role, why, re.compile(rx)) for role, why, rx in RULES]
# A description that is only about a server's own docs or a demo states nothing about live data.
NOT_A_TOOL = re.compile(r"^.{0,200}\b(example|demo|template|boilerplate|starter|tutorial|sample) (mcp )?(server|project|app)\b")


SKIP_SECTION = re.compile(r"install|config|set ?up|contribut|licen[sc]e|develop|support|troubleshoot|debug|build|docker|"
                          r"usage with|quick ?start|getting started|requirement|prerequisite|faq|changelog|testing|"
                          r"feedback|community|security|telemetry|privacy|credits|acknowledg|roadmap|authentication", re.I)


def relevant(text: str) -> str:
    """The parts of a README that describe what the server does: the opening description and any
    section not about installing, configuring or contributing."""
    parts = re.split(r"(?m)^(#{1,4} .*|[^\n]+\n[=-]{3,})$", text)
    keep = [parts[0][:2500]]
    for i in range(1, len(parts) - 1, 2):
        if not SKIP_SECTION.search(parts[i]):
            keep.append(parts[i] + "\n" + parts[i + 1][:6000])
    return "\n".join(keep)


def clean(text: str) -> str:
    text = relevant(text)
    text = re.sub(r"```.*?```", " ", text, flags=re.S)                 # code and config samples
    text = re.sub(r"!\[[^\]]*\]\([^)]*\)|<img[^>]*>|\[!\[[^\]]*\]\([^)]*\)\]\([^)]*\)", " ", text)
    text = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", text)
    text = re.sub(r"<[^>]+>", " ", text)
    return re.sub(r"[ \t]+", " ", text)


def sentence(text: str, start: int, end: int) -> str:
    a = max(text.rfind("\n", 0, start), text.rfind(". ", 0, start)) + 1
    ends = [x for x in (text.find("\n", end), text.find(". ", end)) if x >= 0]
    b = min(ends) if ends else len(text)
    return " ".join(text[a:b].split()).strip(" -*#|>")[:220]


def derive(text: str) -> dict:
    body = clean(text)
    low = body.lower()
    if NOT_A_TOOL.search(low.replace("\n", " ")):
        return {}
    roles = {}
    for role, why, rx in COMPILED:
        if role in roles:
            continue
        m = rx.search(low)
        if m:
            roles[role] = ["strong", why, sentence(body, m.start(), m.end())]
    return roles


def main(folder: str, ids_path: str, out_path: str) -> None:
    out = {}
    for ident in json.loads(Path(ids_path).read_text(encoding="utf-8")):
        f = Path(folder) / (hashlib.sha1(ident.encode(), usedforsecurity=False).hexdigest()[:16] + ".txt")
        if not f.is_file():
            continue
        source, _, text = f.read_text(encoding="utf-8", errors="replace").partition("\n")
        out[ident] = {"source": source, "roles": derive(text)}
    Path(out_path).write_text(json.dumps(out, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    print(len(out), "read;", sum(1 for v in out.values() if v["roles"]), "state at least one role")


if __name__ == "__main__":
    main(*sys.argv[1:4])
