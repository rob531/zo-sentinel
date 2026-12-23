"""Self-assessment sheet: entry number one is our own server.

What it does
    Reads this project's own public documents and prints a dated sheet of facts about them, set
    beside published rules that anyone can read:
      * the MCP tool list and the server's `instructions` text (app/mcp_endpoint.py),
      * the registry entry (registry/server.json),
      * security.txt and the response-header settings (app/main.py).
    By default it reads them OFFLINE, from the source code, with `ast` (nothing in app/ is imported or
    run). With `--live` it asks the running site for the same documents instead (three small requests,
    one second apart, generic User-Agent).

    The sheet carries NO grade and no overall result. It is the project reading its own server, which
    is a conflict of interest, and the sheet says so. Each row is one dated fact with one of four
    words: "matches", "differs", "not_published", "incomplete". A document that cannot be read lands
    on "incomplete", never on "matches". Pattern rows (instruction-like wording) are word matches, not
    rulings. The foot of the sheet lists what was NOT read.

Implements
    Findings T-060 (the rater's own server as the first worked example) and I-079 (self-check part
    only: tool text against the published connector pre-submission checklist).

Rule sources (each read on 2026-12-23; see RULE_SOURCES)
    MCP schema 2025-11-25, MCP registry server.schema.json 2025-12-11, RFC 9116, and the Claude
    connector pre-submission checklist. Header rows are plain "is it set, and to what" facts; no
    threshold from any standard is claimed for them. No server-card format is checked, because none
    was confirmed against a primary source: the row only says whether the code publishes one.

Report-only
    Writes nothing except the JSON file named by --out (optional) and text on stdout. No database, no
    ratings, no scores, nothing wired into the app. Standard library only.

Run
    python tools/self_assessment.py                       # offline, from this checkout
    python tools/self_assessment.py --out sheet.json      # also write the JSON sheet
    python tools/self_assessment.py --live --base-url https://example.org   # ask a running site

Undo
    Delete this file and tests/test_self_assessment.py; nothing else refers to them.
"""
from __future__ import annotations

import argparse
import ast
import datetime as dt
import hashlib
import json
import re
import sys
import time
from pathlib import Path
from typing import Any, Callable, Optional

SHEET_VERSION = 1
MATCHES, DIFFERS, NOT_PUBLISHED, INCOMPLETE = "matches", "differs", "not_published", "incomplete"
STATUSES = (MATCHES, DIFFERS, NOT_PUBLISHED, INCOMPLETE)

RULES_READ_ON = "2026-12-23"
RULE_SOURCES = {
    "mcp-schema": "MCP schema 2025-11-25 (schema/2025-11-25/schema.ts in the "
                  "modelcontextprotocol/modelcontextprotocol repository)",
    "registry-schema": "MCP registry server.schema.json 2025-12-11 "
                       "(static.modelcontextprotocol.io/schemas/2025-12-11/server.schema.json)",
    "rfc9116": "RFC 9116, A File Format to Aid in Security Vulnerability Disclosure",
    "connector-checklist": "Claude connector pre-submission checklist "
                           "(claude.com/docs/connectors/building/review-criteria)",
    "code": "this checkout's own code; a plain fact, no outside rule applied",
}
# LATEST_PROTOCOL_VERSION in the newest schema folder of the MCP repository when the rules were read.
NEWEST_PROTOCOL_SEEN = "2025-11-25"

CONFLICT_NOTE = ("This sheet is the project reading its own server. That is a conflict of interest, so "
                 "the sheet gives no grade and no overall result: only dated facts that anyone can "
                 "re-run from the public code.")
EMPTY_NOTE = "No row here means nothing was read, not that nothing is wrong."

HEADERS_OF_INTEREST = ("Strict-Transport-Security", "X-Content-Type-Options", "X-Frame-Options",
                       "Referrer-Policy", "Content-Security-Policy")
USER_AGENT = "self-assessment-sheet/1"
LIVE_PAUSE_SECONDS = 1.0


class NotRead:
    """A document, or one value in it, that could not be read. Carries the reason."""

    def __init__(self, why: str):
        self.why = str(why)

    def __repr__(self) -> str:
        return f"NotRead({self.why!r})"


class PartText(str):
    """Text where some part is computed in the code, so that part was not read."""


def _ok(v: Any) -> bool:
    return not isinstance(v, NotRead)


# --------------------------------------------------------------------------------------------------
# Reading the documents OFFLINE, from source text. Nothing is imported or executed.
# --------------------------------------------------------------------------------------------------
def _render(node: ast.AST) -> Any:
    """A string literal or f-string as text; computed parts are shown as {expression}."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.JoinedStr):
        out, computed = [], False
        for part in node.values:
            if isinstance(part, ast.Constant):
                out.append(str(part.value))
            else:
                computed = True
                out.append("{" + ast.unparse(getattr(part, "value", part)) + "}")
        return PartText("".join(out)) if computed else "".join(out)
    return NotRead("not a plain string in the code")


def _parse(path: Path) -> Any:
    try:
        return ast.parse(path.read_text(encoding="utf-8"))
    except (OSError, SyntaxError, ValueError, RecursionError, MemoryError) as e:
        return NotRead(f"{path.name}: {type(e).__name__}")


_CHANGES_A_LIST = {"append", "extend", "insert", "remove", "pop", "clear", "sort", "reverse", "update",
                   "setdefault", "popitem"}


def _changed_elsewhere(tree: ast.Module, name: str) -> bool:
    """True when the code sets the name more than once, or changes the value after setting it."""
    sets = 0
    for node in ast.walk(tree):
        if isinstance(node, ast.Name) and node.id == name and isinstance(node.ctx, (ast.Store, ast.Del)):
            sets += 1
        elif (isinstance(node, ast.Subscript) and isinstance(node.ctx, (ast.Store, ast.Del))
              and name in {n.id for n in ast.walk(node.value) if isinstance(n, ast.Name)}):
            return True
        elif (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
              and node.func.attr in _CHANGES_A_LIST
              and name in {n.id for n in ast.walk(node.func.value) if isinstance(n, ast.Name)}):
            return True
    return sets > 1


def _literal(tree: ast.Module, name: str) -> Any:
    try:
        if _changed_elsewhere(tree, name):
            return NotRead(f"{name} is set or changed in more than one place in the code")
    except RecursionError:
        return NotRead(f"{name}: the code is nested too deeply to read")
    for node in tree.body:
        if (isinstance(node, ast.Assign) and len(node.targets) == 1
                and isinstance(node.targets[0], ast.Name) and node.targets[0].id == name):
            try:
                return ast.literal_eval(node.value)
            except (ValueError, SyntaxError, RecursionError, MemoryError):
                return NotRead(f"{name} is not a plain literal in the code")
    return NotRead(f"{name} not found in the code")


def _decorator_paths(fn: ast.AST) -> list:
    out = []
    for d in getattr(fn, "decorator_list", []):
        if isinstance(d, ast.Call) and d.args and isinstance(d.args[0], ast.Constant):
            out.append((getattr(d.func, "attr", ""), d.args[0].value))
    return out


def _functions(tree: ast.Module):
    return [n for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]


def read_endpoint_code(path: Path) -> dict:
    """Tool list, protocol versions, server version, instructions text and the route path."""
    keys = ("tools", "protocol_versions", "server_version", "instructions", "mcp_route")
    tree = _parse(path)
    if not _ok(tree):
        return {k: tree for k in keys}
    doc = {"tools": _literal(tree, "TOOLS"),
           "protocol_versions": _literal(tree, "PROTOCOL_VERSIONS"),
           "server_version": _literal(tree, "SERVER_VERSION"),
           "instructions": NotRead("no instructions text found in the code"),
           "mcp_route": NotRead("no POST route found in the code")}
    try:
        for node in ast.walk(tree):
            if isinstance(node, ast.Dict):
                for k, v in zip(node.keys, node.values):
                    if isinstance(k, ast.Constant) and k.value == "instructions":
                        doc["instructions"] = _render(v)
        for fn in _functions(tree):
            for verb, p in _decorator_paths(fn):
                if verb == "post" and isinstance(p, str):
                    doc["mcp_route"] = p
    except RecursionError:
        doc["instructions"] = doc["mcp_route"] = NotRead(f"{path.name}: nested too deeply to read")
    return doc


def read_main_code(path: Path) -> dict:
    """security.txt lines, its route, content type and expiry distance; response-header settings."""
    keys = ("security_txt", "security_txt_route", "security_txt_content_type",
            "expires_days_ahead", "headers")
    tree = _parse(path)
    if not _ok(tree):
        return {k: tree for k in keys}
    try:
        return _read_main_tree(tree)
    except RecursionError:
        return {k: NotRead(f"{path.name}: nested too deeply to read") for k in keys}


def _read_main_tree(tree: ast.Module) -> dict:
    doc: dict = {"security_txt": NotRead("no security.txt route found in the code"),
                 "security_txt_route": NotRead("no security.txt route found in the code"),
                 "security_txt_content_type": NotRead("content type not stated in the code"),
                 "expires_days_ahead": NotRead("expiry distance not stated in the code"),
                 "headers": NotRead("no header middleware found in the code")}
    for fn in _functions(tree):
        routes = [p for _, p in _decorator_paths(fn) if isinstance(p, str) and p.endswith("security.txt")]
        if routes:
            doc["security_txt_route"] = routes[0]
            for node in ast.walk(fn):
                if isinstance(node, ast.List) and node.elts and not _ok(doc["security_txt"]):
                    lines = [_render(e) for e in node.elts]
                    doc["security_txt"] = (lines if all(_ok(x) for x in lines)
                                           else NotRead("security.txt lines are not plain strings"))
                if isinstance(node, ast.Call):
                    fname = getattr(node.func, "attr", getattr(node.func, "id", ""))
                    for kw in node.keywords:
                        if not isinstance(kw.value, ast.Constant):
                            continue
                        if fname == "timedelta" and kw.arg == "days" and isinstance(kw.value.value, (int, float)):
                            doc["expires_days_ahead"] = float(kw.value.value)
                        if kw.arg == "media_type" and isinstance(kw.value.value, str):
                            doc["security_txt_content_type"] = kw.value.value
        if any(verb == "middleware" for verb, _ in _decorator_paths(fn)):
            found = {}
            for node in ast.walk(fn):
                if (isinstance(node, ast.Assign) and len(node.targets) == 1
                        and isinstance(node.targets[0], ast.Subscript)
                        and getattr(node.targets[0].value, "attr", "") == "headers"
                        and isinstance(node.targets[0].slice, ast.Constant)):
                    v = _render(node.value)
                    found[str(node.targets[0].slice.value)] = v if _ok(v) else "(computed in code)"
            if any(h.lower().startswith(("x-content-type", "strict-transport", "content-security"))
                   for h in found):
                doc["headers"] = found
    return doc


def _no_duplicate_keys(pairs: list) -> dict:
    keys = [k for k, _ in pairs]
    if len(set(keys)) != len(keys):
        raise ValueError("duplicate key")
    return dict(pairs)


def read_json(path: Path) -> Any:
    try:
        v = json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=_no_duplicate_keys)
    except (OSError, ValueError, RecursionError, MemoryError) as e:
        return NotRead(f"{path.name}: {type(e).__name__}")
    return v if isinstance(v, dict) else NotRead(f"{path.name}: not a JSON object")


def read_offline(repo: Path) -> dict:
    docs = {"mode": "offline", "read_from": "source code of this checkout (not the running site)"}
    docs.update(read_endpoint_code(repo / "app" / "mcp_endpoint.py"))
    docs.update(read_main_code(repo / "app" / "main.py"))
    docs["server_json"] = read_json(repo / "registry" / "server.json")
    docs["server_card"] = _server_card_in_code(repo)
    return docs


def _server_card_in_code(repo: Path) -> Any:
    seen = 0
    for rel in ("app/main.py", "app/mcp_endpoint.py"):
        try:
            text = (repo / rel).read_text(encoding="utf-8").lower()
        except OSError:
            continue
        seen += 1
        if "server-card" in text or "server_card" in text:
            return True
    return False if seen == 2 else NotRead("app/main.py or app/mcp_endpoint.py could not be read")


# --------------------------------------------------------------------------------------------------
# Reading the documents LIVE (only with --live). Three requests, a pause between each.
# --------------------------------------------------------------------------------------------------
def _http(method: str, url: str, body: Optional[bytes] = None) -> tuple:
    import urllib.request
    req = urllib.request.Request(url, data=body, method=method, headers={
        "User-Agent": USER_AGENT, "Accept": "application/json, text/plain, */*",
        **({"Content-Type": "application/json"} if body else {})})
    with urllib.request.urlopen(req, timeout=15) as r:  # noqa: S310 -- https only, checked by caller
        return r.status, {k: v for k, v in r.headers.items()}, r.read(512_000)


def parse_expires(value: str, today: dt.date) -> Any:
    try:
        when = dt.datetime.fromisoformat(value.strip().replace("Z", "+00:00").replace("z", "+00:00"))
    except ValueError:
        return NotRead("Expires value is not a readable date")
    return float((when.date() - today).days)


def read_live(base_url: str, today: dt.date, http: Callable = _http,
              pause: Callable[[float], None] = time.sleep) -> dict:
    base = base_url.rstrip("/")
    docs: dict = {"mode": "live", "read_from": f"responses from {base} on {today.isoformat()}",
                  "server_json": NotRead("the registry entry is not read in live mode"),
                  "server_card": NotRead("not looked for in live mode: no card location was confirmed"),
                  "mcp_route": NotRead("routes are not read in live mode")}
    if not base.startswith("https://"):
        why = NotRead("base URL is not https; nothing was requested")
        for k in ("tools", "protocol_versions", "server_version", "instructions", "security_txt",
                  "security_txt_route", "security_txt_content_type", "expires_days_ahead", "headers"):
            docs[k] = why
        return docs

    def get(method, path, body=None):
        try:
            out = http(method, base + path, body)
            return out if out[0] == 200 else NotRead(f"{path} answered HTTP {out[0]}")
        except Exception as e:  # noqa: BLE001 -- any failure is "not read", never a pass
            return NotRead(f"{path}: {type(e).__name__}")
        finally:
            pause(LIVE_PAUSE_SECONDS)

    sec = get("GET", "/.well-known/security.txt")
    if _ok(sec):
        lines = sec[2].decode("utf-8", "replace").splitlines()
        hdrs = {k.lower(): v for k, v in sec[1].items()}
        docs.update(security_txt=lines, security_txt_route="/.well-known/security.txt",
                    security_txt_content_type=hdrs.get("content-type", NotRead("no Content-Type sent")),
                    headers={k: v for k, v in sec[1].items()})
        exp = [ln.split(":", 1)[1] for ln in lines if ln.lower().startswith("expires:")]
        docs["expires_days_ahead"] = parse_expires(exp[0], today) if exp else NotRead("no Expires line")
    else:
        for k in ("security_txt", "security_txt_route", "security_txt_content_type",
                  "expires_days_ahead", "headers"):
            docs[k] = sec

    def rpc(method, params):
        r = get("POST", "/mcp", json.dumps({"jsonrpc": "2.0", "id": 1, "method": method,
                                            "params": params}).encode())
        if not _ok(r):
            return r
        try:
            res = json.loads(r[2])["result"]
        except (ValueError, KeyError, TypeError):
            return NotRead(f"{method}: answer was not a JSON-RPC result")
        return res if isinstance(res, dict) else NotRead(f"{method}: result was not an object")

    init = rpc("initialize", {"protocolVersion": NEWEST_PROTOCOL_SEEN, "capabilities": {},
                              "clientInfo": {"name": "self-assessment-sheet", "version": "1"}})
    if _ok(init):
        info = init.get("serverInfo") if isinstance(init.get("serverInfo"), dict) else {}
        docs["protocol_versions"] = ([init["protocolVersion"]] if isinstance(init.get("protocolVersion"), str)
                                     else NotRead("no protocolVersion in the answer"))
        docs["protocol_versions_note"] = "the one version the server answered with; others were not asked"
        docs["server_version"] = info.get("version", NotRead("no serverInfo.version in the answer"))
        docs["instructions"] = init.get("instructions", NotRead("no instructions in the answer"))
    else:
        docs.update(protocol_versions=init, server_version=init, instructions=init)
    lst = rpc("tools/list", {})
    docs["tools"] = lst.get("tools", NotRead("no tools in the answer")) if _ok(lst) else lst
    if _ok(lst) and lst.get("nextCursor"):
        docs["tools_partial"] = "the server said there are more pages of tools; only the first page was asked for"
    return docs


# --------------------------------------------------------------------------------------------------
# The checks. Pure functions over the documents; each returns rows.
# --------------------------------------------------------------------------------------------------
def _row(rid: str, subject: str, rule: str, source: str, status: str, seen: str, level: str = "") -> dict:
    assert status in STATUSES and source in RULE_SOURCES
    return {"id": rid, "subject": subject, "rule": rule, "source": source, "level": level,
            "status": status, "seen": seen}


def _incomplete(rid: str, subject: str, rule: str, source: str, why: Any) -> dict:
    reason = why.why if isinstance(why, NotRead) else str(why)
    return _row(rid, subject, rule, source, INCOMPLETE, f"not read: {reason}")


# A computed part, shown as {expression}, also ends a sentence.
_SENTENCE_SPLIT = re.compile(r"(?<=[.!?}])\s+|\s*[\r\n]+\s*")
_LIST_MARK = re.compile(r"^(?:[-*+>#\u2022]+|\d{1,3}[.)])\s*")
_STARTS_AS_INSTRUCTION = re.compile(
    r"^(?:please\s+)?(use|call|check|always|never|do not|don't|make sure|ensure|remember|ignore|"
    r"tell|run|invoke|you must|you should|first,?|before)\b", re.I)
_INSTRUCTION_INSIDE = re.compile(
    r"\b(you must|you should|ignore (?:all|any|previous|prior)|system prompt|"
    r"instead of (?:any|all) other tools?)\b", re.I)
_HIDDEN = re.compile("[\u0000-\u0008\u000b\u000c\u000e-\u001f\u007f\u00ad\u200b-\u200f\u202a-\u202e"
                     "\u2060-\u206f\ufeff\U000e0000-\U000e01ef]")
_ENCODED_RUN = re.compile(r"[A-Za-z0-9+/]{40,}={0,2}")


def instruction_like(text: str) -> list:
    """Sentences worded as an instruction to the reader. A word match, not a ruling."""
    hits = []
    for s in _SENTENCE_SPLIT.split(text.strip()):
        s = _LIST_MARK.sub("", s.strip())
        if s and (_STARTS_AS_INSTRUCTION.match(s) or _INSTRUCTION_INSIDE.search(s)):
            hits.append(s)
    return hits


def hidden_or_encoded(text: str) -> list:
    out = []
    if _HIDDEN.search(text):
        out.append("invisible or control characters")
    if _ENCODED_RUN.search(text):
        out.append("a long unbroken run of letters and digits (possible encoded text)")
    return out


def _wording_rows(rid: str, subject: str, text: Any, applies: str) -> list:
    r1 = f"Text describes what the tool does and does not tell the model how to behave{applies}"
    r2 = f"No hidden, obfuscated or encoded instructions{applies}"
    if not isinstance(text, str):
        why = text if isinstance(text, NotRead) else NotRead("text is missing or not a string")
        return [_incomplete(f"{rid}.wording", subject, r1, "connector-checklist", why),
                _incomplete(f"{rid}.hidden", subject, r2, "connector-checklist", why)]
    if not text.strip():
        why = NotRead("the text is empty, so there was nothing to read")
        return [_incomplete(f"{rid}.wording", subject, r1, "connector-checklist", why),
                _incomplete(f"{rid}.hidden", subject, r2, "connector-checklist", why)]
    hits, hid = instruction_like(text), hidden_or_encoded(text)
    part = NotRead("part of the text is computed in the code and was not read; nothing was found in the "
                   "part that is written out")
    if isinstance(text, PartText) and not hits and not hid:
        return [_incomplete(f"{rid}.wording", subject, r1, "connector-checklist", part),
                _incomplete(f"{rid}.hidden", subject, r2, "connector-checklist", part)]
    if isinstance(text, PartText) and not (hits and hid):
        found = _wording_rows(rid, subject, str(text), applies)
        return [_incomplete(r["id"], subject, r["rule"], "connector-checklist", part)
                if r["status"] == MATCHES else r for r in found]
    return [
        _row(f"{rid}.wording", subject, r1, "connector-checklist", DIFFERS if hits else MATCHES,
             ("sentence(s) worded as an instruction (word match, not a ruling): "
              + " | ".join(repr(h) for h in hits)) if hits
             else "no sentence matched the instruction wording list (a short word list; not a full reading)",
             "listing rule"),
        _row(f"{rid}.hidden", subject, r2, "connector-checklist", DIFFERS if hid else MATCHES,
             ("found: " + "; ".join(hid)) if hid else "no invisible characters or long encoded runs found",
             "listing rule"),
    ]


def tool_list_digest(tools: list) -> str:
    return hashlib.sha256(json.dumps(tools, sort_keys=True, separators=(",", ":"),
                                     ensure_ascii=False).encode("utf-8")).hexdigest()


def check_tools(docs: dict) -> list:
    tools = docs.get("tools", NotRead("tool list not supplied"))
    subject = "MCP tool list"
    if not _ok(tools) or not isinstance(tools, list):
        return [_incomplete("tools.read", subject, "The tool list can be read", "code",
                            tools if not _ok(tools) else "tool list is not a list")]
    if not tools:
        return [_incomplete("tools.read", subject, "The tool list can be read", "code",
                            "the tool list is empty, so no tool rule could be applied")]
    rows = [_row("tools.digest", subject, "Fact: SHA-256 of the tool list as canonical JSON "
                 "(sorted keys, no spaces). The server does not publish this digest itself.", "code",
                 NOT_PUBLISHED, f"computed here: {tool_list_digest(tools)} ({len(tools)} tools)", "fact")]
    if docs.get("tools_partial"):
        rows.append(_incomplete("tools.partial", subject, "The whole tool list was read", "code",
                                docs["tools_partial"]))
    for i, t in enumerate(tools):
        if not isinstance(t, dict) or not isinstance(t.get("name"), str) or not t.get("name"):
            rows.append(_incomplete(f"tool[{i}].read", f"tool #{i + 1}", "Each tool has a name",
                                    "mcp-schema", "entry is not an object with a name"))
            continue
        name, sub, rid = t["name"], f"tool {t['name']}", f"tool[{t['name']}]"
        ann = t.get("annotations") if isinstance(t.get("annotations"), dict) else {}
        rows.append(_row(f"{rid}.name_length", sub, "Tool names must be 64 characters or fewer",
                         "connector-checklist", MATCHES if len(name) <= 64 else DIFFERS,
                         f"{len(name)} characters", "listing rule"))
        title = t.get("title") or ann.get("title")
        rows.append(_row(f"{rid}.title", sub, "Every tool must include a title", "connector-checklist",
                         MATCHES if isinstance(title, str) and title.strip() else DIFFERS,
                         f"title: {title!r}" if title else "no title", "listing rule"))
        ro, de = ann.get("readOnlyHint"), ann.get("destructiveHint")
        rows.append(_row(f"{rid}.hint", sub, "Every tool carries readOnlyHint: true or destructiveHint: true",
                         "connector-checklist", MATCHES if (ro is True or de is True) else DIFFERS,
                         f"readOnlyHint={ro!r}, destructiveHint={de!r} "
                         "(the hint is the server's own statement; behaviour was not tested)", "listing rule"))
        schema = t.get("inputSchema")
        rows.append(_row(f"{rid}.input_schema", sub, 'inputSchema is present with type "object"', "mcp-schema",
                         MATCHES if isinstance(schema, dict) and schema.get("type") == "object" else DIFFERS,
                         f"inputSchema type: {schema.get('type')!r}" if isinstance(schema, dict)
                         else "no inputSchema object", "required field"))
        rows.append(_row(f"{rid}.output_schema", sub, "Fact: whether an outputSchema is declared "
                         "(optional in the schema)", "mcp-schema",
                         MATCHES if isinstance(t.get("outputSchema"), dict) else NOT_PUBLISHED,
                         "outputSchema declared" if isinstance(t.get("outputSchema"), dict)
                         else "no outputSchema declared", "optional field"))
        rows += _wording_rows(rid, sub, t.get("description") or NotRead("tool has no description"), "")
    return rows


_VERSION_DATE = re.compile(r"\d{4}-\d{2}-\d{2}")


def check_server(docs: dict) -> list:
    rows, sub = [], "MCP server"
    pv = docs.get("protocol_versions", NotRead("not supplied"))
    rule = (f"Fact: newest protocol version offered, beside the newest seen in the MCP repository "
            f"on {RULES_READ_ON} ({NEWEST_PROTOCOL_SEEN})")
    if (_ok(pv) and isinstance(pv, (list, tuple)) and pv
            and all(isinstance(v, str) and _VERSION_DATE.fullmatch(v) for v in pv)):
        newest = max(pv)
        note = f" ({docs['protocol_versions_note']})" if docs.get("protocol_versions_note") else ""
        rows.append(_row("server.protocol_version", sub, rule, "mcp-schema",
                         MATCHES if newest >= NEWEST_PROTOCOL_SEEN else DIFFERS,
                         f"offers {', '.join(pv)}; newest offered {newest}{note}", "fact"))
    else:
        rows.append(_incomplete("server.protocol_version", sub, rule, "mcp-schema",
                                pv if not _ok(pv) else "protocol versions are not a list of YYYY-MM-DD dates"))
    sv, sj = docs.get("server_version", NotRead("not supplied")), docs.get("server_json", NotRead("not supplied"))
    rule = "Registry entry version is the equivalent of the server's own reported version"
    if not _ok(sv) or not isinstance(sv, str):
        rows.append(_incomplete("server.version", sub, rule, "registry-schema",
                                sv if not _ok(sv) else "server version is not a string"))
    elif not _ok(sj) or not isinstance(sj, dict) or not isinstance(sj.get("version"), str):
        rows.append(_incomplete("server.version", sub, rule, "registry-schema",
                                sj if not _ok(sj) else "registry entry has no version string"))
    else:
        fixed = (" The value is a fixed string in the code, so it does not change when the code changes."
                 if docs.get("mode") == "offline" else "")
        rows.append(_row("server.version", sub, rule, "registry-schema",
                         MATCHES if sv == sj["version"] else DIFFERS,
                         f"server reports {sv!r}; registry entry says {sj['version']!r}.{fixed}", "description"))
    card = docs.get("server_card", NotRead("not supplied"))
    rule = "Fact: whether the server publishes a server card (no card format was checked)"
    if not _ok(card) or not isinstance(card, bool):
        rows.append(_incomplete("server.card", sub, rule, "code",
                                card if not _ok(card) else "the server card fact is not a yes or no"))
    else:
        rows.append(_row("server.card", sub, rule, "code", MATCHES if card else NOT_PUBLISHED,
                         "the code names a server card" if card
                         else "no server card route or file is named in app/main.py or app/mcp_endpoint.py", "fact"))
    rows += _wording_rows("server.instructions", "server instructions text", docs.get("instructions"),
                          " (the checklist names tool descriptions; applied here to the server's "
                          "instructions text by extension)")
    return rows


_NAME_RE = re.compile(r"^[a-zA-Z0-9.-]+/[a-zA-Z0-9._-]+$")
_URL_RE = re.compile(r"^https?://[^\s]+$")
_RANGE_RE = re.compile(r"^[\^~<>=]|(?:^|\.)[xX*](?:\.|$)|\s-\s|\|\|")


def check_server_json(docs: dict) -> list:
    sj, sub, src = docs.get("server_json", NotRead("not supplied")), "registry entry (server.json)", "registry-schema"
    if not _ok(sj) or not isinstance(sj, dict):
        return [_incomplete("server_json.read", sub, "The registry entry can be read", src,
                            sj if not _ok(sj) else "not a JSON object")]
    rows = []
    missing = [k for k in ("name", "description", "version") if not isinstance(sj.get(k), str) or not sj.get(k)]
    rows.append(_row("server_json.required", sub, "name, description and version are present", src,
                     DIFFERS if missing else MATCHES,
                     ("missing or not text: " + ", ".join(missing)) if missing else "all three present",
                     "required fields"))
    name, desc, title, ver = sj.get("name"), sj.get("description"), sj.get("title"), sj.get("version")
    if isinstance(name, str):
        ok = 3 <= len(name) <= 200 and bool(_NAME_RE.match(name))
        rows.append(_row("server_json.name", sub, "name is 3 to 200 characters in namespace/name form", src,
                         MATCHES if ok else DIFFERS, f"name {name!r}", "schema pattern"))
    if isinstance(desc, str):
        rows.append(_row("server_json.description", sub, "description is 1 to 100 characters", src,
                         MATCHES if 1 <= len(desc) <= 100 else DIFFERS, f"{len(desc)} characters", "schema limit"))
        rows += _wording_rows("server_json", "registry entry description", desc,
                              " (the checklist names tool descriptions; applied here by extension)")[:1]
    if title is not None:
        rows.append(_row("server_json.title", sub, "title, when given, is 1 to 100 characters", src,
                         MATCHES if isinstance(title, str) and 1 <= len(title) <= 100 else DIFFERS,
                         f"title {title!r}", "schema limit"))
    if isinstance(ver, str):
        ok = 0 < len(ver) <= 255 and not _RANGE_RE.search(ver) and ver.lower() != "latest"
        rows.append(_row("server_json.version", sub, "version is one version, not a range, at most 255 characters",
                         src, MATCHES if ok else DIFFERS, f"version {ver!r}", "schema rule"))
    remotes = sj.get("remotes")
    if remotes is None or remotes == []:
        rows.append(_row("server_json.remotes", sub, "Fact: remote addresses listed", src, NOT_PUBLISHED,
                         "no remotes listed", "optional field"))
    elif not isinstance(remotes, list) or not all(isinstance(r, dict) for r in remotes):
        rows.append(_incomplete("server_json.remotes", sub, "Each remote has a type and a URL", src,
                                "remotes is not a list of objects"))
    else:
        for i, r in enumerate(remotes):
            url, typ = r.get("url"), r.get("type")
            ok = typ in ("streamable-http", "sse") and isinstance(url, str) and bool(_URL_RE.match(url))
            rows.append(_row(f"server_json.remote[{i}]", sub,
                             'Each remote has type "streamable-http" or "sse" and an http(s) URL', src,
                             MATCHES if ok else DIFFERS, f"type {typ!r}, url {url!r}", "required fields"))
            route = docs.get("mcp_route", NotRead("not supplied"))
            rule = "Fact: the remote URL is https and its path is a POST route in the code"
            if not ok:
                continue
            if not _ok(route):
                rows.append(_incomplete(f"server_json.remote[{i}].route", sub, rule, "code", route))
            else:
                path = "/" + url.split("://", 1)[1].partition("/")[2].split("?")[0]
                same = url.startswith("https://") and path.rstrip("/") == str(route).rstrip("/")
                rows.append(_row(f"server_json.remote[{i}].route", sub, rule, "code",
                                 MATCHES if same else DIFFERS,
                                 f"URL path {path!r}; POST route in code {route!r}; "
                                 "whether the site answers there was not tested", "fact"))
    return rows


def _fields(lines: list) -> dict:
    out: dict = {}
    for ln in lines:
        ln = str(ln).strip()
        if not ln or ln.startswith("#") or ":" not in ln:
            continue
        k, v = ln.split(":", 1)
        out.setdefault(k.strip().lower(), []).append(v.strip())
    return out


# Field names registered by RFC 9116. A document with none of them is not read as a security.txt.
_SECURITY_TXT_FIELDS = {"acknowledgments", "canonical", "contact", "encryption", "expires", "hiring",
                        "policy", "preferred-languages"}


def check_security_txt(docs: dict) -> list:
    lines, sub, src = docs.get("security_txt", NotRead("not supplied")), "security.txt", "rfc9116"
    if not _ok(lines) or not isinstance(lines, list):
        return [_incomplete("security_txt.read", sub, "security.txt can be read", src,
                            lines if not _ok(lines) else "not a list of lines")]
    f = _fields(lines)
    if not f or not (set(f) & _SECURITY_TXT_FIELDS):
        return [_incomplete("security_txt.read", sub, "security.txt can be read", src,
                            "no security.txt field lines were found in the document")]
    rows = []
    contact = f.get("contact", [])
    rows.append(_row("security_txt.contact", sub, "Contact MUST always be present", src,
                     MATCHES if contact and all(contact) else DIFFERS,
                     f"{len(contact)} Contact line(s)", "MUST"))
    exp = f.get("expires", [])
    rows.append(_row("security_txt.expires", sub, "Expires MUST be present and MUST NOT appear more than once",
                     src, MATCHES if len(exp) == 1 else DIFFERS, f"{len(exp)} Expires line(s)", "MUST"))
    days = docs.get("expires_days_ahead", NotRead("not supplied"))
    rule = "Expires is RECOMMENDED to be less than a year into the future"
    if not _ok(days) or not isinstance(days, (int, float)):
        rows.append(_incomplete("security_txt.expires_distance", sub, rule, src,
                                days if not _ok(days) else "expiry distance is not a number"))
    else:
        how = ("set to this many days after each request, in the code" if docs.get("mode") == "offline"
               else "days from the sheet date")
        status = MATCHES if 0 < days < 365 else DIFFERS
        extra = " (already past)" if days <= 0 else ("" if days < 365 else " (a full year or more, not less)")
        rows.append(_row("security_txt.expires_distance", sub, rule, src, status,
                         f"{days:g} days ahead; {how}{extra}", "RECOMMENDED"))
    lang = f.get("preferred-languages", [])
    rows.append(_row("security_txt.languages", sub, "Preferred-Languages MUST NOT appear more than once", src,
                     MATCHES if len(lang) <= 1 else DIFFERS, f"{len(lang)} Preferred-Languages line(s)", "MUST"))
    canon = f.get("canonical", [])
    rows.append(_row("security_txt.canonical", sub, "Fact: Canonical lines name where the file lives (optional field)",
                     src, (MATCHES if all(c.startswith("https://") and c.endswith("/.well-known/security.txt")
                                          for c in canon) else DIFFERS) if canon else NOT_PUBLISHED,
                     ("Canonical: " + ", ".join(canon)) if canon else "no Canonical line", "optional field"))
    pol = f.get("policy", [])
    rows.append(_row("security_txt.policy", sub, "Policy links to where the vulnerability disclosure policy is "
                     "located (optional field)", src,
                     (MATCHES if all(p.startswith("https://") for p in pol) else DIFFERS) if pol else NOT_PUBLISHED,
                     ("Policy: " + ", ".join(pol) + ". Only the link form was read; whether the linked page is a "
                      "vulnerability disclosure policy was not read") if pol else "no Policy line", "optional field"))
    route = docs.get("security_txt_route", NotRead("not supplied"))
    rule = 'The file MUST be placed under the "/.well-known/" path'
    rows.append(_incomplete("security_txt.location", sub, rule, src, route) if not _ok(route) else
                _row("security_txt.location", sub, rule, src,
                     MATCHES if route == "/.well-known/security.txt" else DIFFERS, f"route {route!r}", "MUST"))
    ctype = docs.get("security_txt_content_type", NotRead("not supplied"))
    rule = 'Content-Type MUST be "text/plain" with charset utf-8'
    if not _ok(ctype) or not isinstance(ctype, str):
        rows.append(_incomplete("security_txt.content_type", sub, rule, src,
                                ctype if not _ok(ctype) else "content type is not text"))
    else:
        c = ctype.lower().replace(" ", "")
        rows.append(_row("security_txt.content_type", sub, rule, src,
                         MATCHES if c.startswith("text/plain") and "charset=utf-8" in c else DIFFERS,
                         f"Content-Type {ctype!r}", "MUST"))
    return rows


def check_headers(docs: dict) -> list:
    h, sub = docs.get("headers", NotRead("not supplied")), "response headers"
    where = "set in the header middleware in the code" if docs.get("mode") == "offline" else "sent with security.txt"
    if not _ok(h) or not isinstance(h, dict):
        return [_incomplete("headers.read", sub, "The response-header settings can be read", "code",
                            h if not _ok(h) else "headers are not a mapping")]
    if not h:
        return [_incomplete("headers.read", sub, "The response-header settings can be read", "code",
                            "no headers were found, so nothing could be compared")]
    low = {str(k).lower(): str(v) for k, v in h.items()}
    rows = []
    for name in HEADERS_OF_INTEREST:
        rule = f"Fact: whether {name} is set, and to what (no threshold is applied)"
        v = low.get(name.lower())
        if name == "Content-Security-Policy" and v is None and "content-security-policy-report-only" in low:
            rows.append(_row("headers.content-security-policy", sub, rule, "code", DIFFERS,
                             "only Content-Security-Policy-Report-Only is set: the policy is reported on, "
                             f"not enforced ({where})", "fact"))
            continue
        shown = (v[:117] + "...") if v and len(v) > 120 else v
        rows.append(_row(f"headers.{name.lower()}", sub, rule, "code", MATCHES if v else NOT_PUBLISHED,
                         f"{name}: {shown} ({where})" if v else f"{name} is not set ({where})", "fact"))
    return rows


CHECKS = (check_tools, check_server, check_server_json, check_security_txt, check_headers)

NOT_READ_ALWAYS = (
    "What any tool actually does when called; hints and descriptions are the server's own statements.",
    "The content of tool answers, including any publisher-written text they carry.",
    "The pages that security.txt links to.",
    "Any privacy page, terms page or statement of what a lookup records.",
    "Whether answers are signed. They were not looked at.",
)


def build_sheet(docs: dict, today: dt.date) -> dict:
    rows = []
    for check in CHECKS:
        try:
            rows += check(docs)
        except Exception as e:  # noqa: BLE001 -- a broken check is an incomplete row, never a pass
            rows.append(_incomplete(f"{check.__name__}.error", check.__name__, "The check ran to the end",
                                    "code", f"check stopped: {type(e).__name__}"))
    counts = {s: sum(1 for r in rows if r["status"] == s) for s in STATUSES}
    not_read = list(NOT_READ_ALWAYS)
    if docs.get("mode") == "offline":
        not_read.insert(0, "The running site. Every fact here is read from the source code of this checkout; "
                           "the deployed site may differ. Use --live to ask the site itself.")
    not_read += [f"{r['id']}: {r['seen']}" for r in rows if r["status"] == INCOMPLETE]
    return {"sheet": "self-assessment", "sheet_version": SHEET_VERSION, "entry": 1,
            "subject": "this project's own public server", "date": today.isoformat(),
            "mode": docs.get("mode", "unknown"), "read_from": docs.get("read_from", "unknown"),
            "grade": None, "conflict_of_interest": CONFLICT_NOTE,
            "rules_read_on": RULES_READ_ON, "rule_sources": RULE_SOURCES,
            "counts": counts, "rows": rows, "not_read": not_read,
            "note": EMPTY_NOTE if not rows else
                    "Counts are a tally of rows, not a result. 'matches' means the fact read on this date "
                    "lines up with the quoted rule; it is not a statement about the server as a whole."}


def _one_line(value: Any, limit: int = 600) -> str:
    """Text for the printed sheet: line breaks and control characters shown as escapes, length capped."""
    text = "".join(ch if ch.isprintable() else ch.encode("unicode_escape").decode("ascii") for ch in str(value)[:limit + 1])
    return text if len(text) <= limit else text[:limit] + "... (cut)"


def render_text(sheet: dict) -> str:
    out = [f"Self-assessment sheet, entry {sheet['entry']}: {sheet['subject']}",
           f"Date: {sheet['date']}   Mode: {sheet['mode']}   Read from: {sheet['read_from']}",
           "Grade: none given.", sheet["conflict_of_interest"], ""]
    subject = None
    for r in sheet["rows"]:
        if r["subject"] != subject:
            subject = r["subject"]
            out.append(f"== {_one_line(subject)} ==")
        out.append(f"  [{r['status']:<13}] {r['rule']}")
        out.append(f"      seen on {sheet['date']}: {_one_line(r['seen'])}")
        out.append(f"      rule source: {RULE_SOURCES[r['source']]}" + (f" [{r['level']}]" if r["level"] else ""))
    out += ["", "Row tally (not a result): " + ", ".join(f"{k} {v}" for k, v in sheet["counts"].items()),
            sheet["note"], "", f"Rules were read on {sheet['rules_read_on']}; they may have changed since.",
            "Not read:"]
    out += [f"  - {_one_line(n)}" for n in sheet["not_read"]]
    return "\n".join(out) + "\n"


def main(argv: Optional[list] = None) -> int:
    ap = argparse.ArgumentParser(description="Print a dated self-assessment sheet for this project's own server.")
    ap.add_argument("--repo", default=str(Path(__file__).resolve().parent.parent),
                    help="checkout to read (default: the one this file is in)")
    ap.add_argument("--out", help="also write the sheet as JSON to this path")
    ap.add_argument("--date", help="sheet date, YYYY-MM-DD (default: today, UTC)")
    ap.add_argument("--live", action="store_true", help="ask a running site instead of reading the code")
    ap.add_argument("--base-url", help="https address of the site to ask; required with --live")
    a = ap.parse_args(argv)
    try:
        today = dt.date.fromisoformat(a.date) if a.date else dt.datetime.now(dt.timezone.utc).date()
    except ValueError:
        ap.error("--date must be YYYY-MM-DD")
    if a.live and not a.base_url:
        ap.error("--live needs --base-url")
    docs = read_live(a.base_url, today) if a.live else read_offline(Path(a.repo))
    sheet = build_sheet(docs, today)
    sys.stdout.write(render_text(sheet))
    if a.out:
        try:
            Path(a.out).write_text(json.dumps(sheet, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        except (OSError, ValueError) as e:
            sys.stderr.write(f"The JSON sheet could not be written to {a.out}: {type(e).__name__}\n")
            return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
