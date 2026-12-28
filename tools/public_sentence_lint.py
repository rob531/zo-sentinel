"""public_sentence_lint: a report-only wording lint over templates and page-building code strings.

What it does
    Reads the files you name (.py, .html/.htm/.jinja/.j2, .txt, .md, .json), pulls out the prose a
    reader could be shown, splits it into sentences and, for each sentence that makes a claim about a
    server, package, skill or publisher, says which of four classes it parses to:

        quote               mostly a quoted span
        dated_observation   "observed / seen / as of DATE ..."
        attributed_report   "REPORTER stated on DATE that ..."
        stated_opinion      "rated X from its public listing on DATE because ..."

    It raises a flag (never a verdict) when
        * a verdict word is used in our own voice, outside quote marks (both directions: the accusing
          words and the all-clear words), or an all-clear phrase such as "nothing found" appears;
        * a claim sentence carries no date inside the sentence itself;
        * a claim sentence fits none of the four classes;
        * a template styles text with a danger-style class name.

Findings implemented
    T-056 (every public sentence has a class; no verdict adjectives in our voice),
    T-024 (the date and basis must be inside the sentence, because a quoted sentence travels alone),
    I-042 (wording lint, including the all-clear direction) with the cross-check changes applied:
    an attribution does not excuse a verdict word (only quote marks do), and danger styling is flagged.

Report-only
    Reads files, writes one JSON report to the path given with --out, prints one summary line.
    No database, no network, no imports from the app, nothing that feeds a rating. Exit code is 0
    whenever a report was written, flags or not; it is 2 only for a usage error.
    A report with zero flags is NOT an all-clear: the report lists what was not read and the limits
    of the reading. This is a pattern match on wording. It is not legal advice.

Run
    python tools/public_sentence_lint.py app/public_pages.py app/static --out /tmp/sentence_lint.json

Undo
    Delete this file and tests/test_public_sentence_lint.py; nothing else refers to it.
"""
from __future__ import annotations

import argparse
import ast
import json
import re
import sys
from datetime import date
from html.parser import HTMLParser
from pathlib import Path

TOOL = "public_sentence_lint"
MAX_FILE_BYTES = 2_000_000
PY_EXT = {".py"}
HTML_EXT = {".html", ".htm", ".jinja", ".jinja2", ".j2"}
TEXT_EXT = {".txt", ".md"}
JSON_EXT = {".json"}
SUPPORTED = PY_EXT | HTML_EXT | TEXT_EXT | JSON_EXT

# Words that read as a statement of fact about someone when written in our own voice.
ACCUSING_WORDS = ("malicious", "malware", "threat", "threats", "attacker", "attackers", "criminal",
                  "criminals", "scam", "scams", "fraud", "fraudulent", "trojan", "backdoor",
                  "backdoored", "stealer", "dangerous", "unsafe", "fake", "untrustworthy", "untrusted")
# The all-clear direction is flagged too: nothing found must never read as reassurance.
ALL_CLEAR_WORDS = ("safe", "clean", "verified", "trusted", "trustworthy", "harmless", "secure")
ALL_CLEAR_PHRASES = ("nothing found", "no issues found", "no problems found", "no vulnerabilities found",
                     "no risks found", "all clear", "all-clear", "passed all checks", "free of vulnerabilities")
DANGER_CLASS_RE = re.compile(r"(danger|malicious|unsafe|threat|skull)", re.I)

_WORD_RE = re.compile(r"\b(" + "|".join(sorted(set(ACCUSING_WORDS + ALL_CLEAR_WORDS), key=len, reverse=True))
                      + r")\b", re.I)
_PHRASE_RE = re.compile("|".join(re.escape(p) for p in ALL_CLEAR_PHRASES), re.I)
_NEGATION_RE = re.compile(r"\b(not|never|no|nor|cannot|can't|don't|doesn't|isn't|aren't|without)\b", re.I)

_SUBJECT_RE = re.compile(r"\b(servers?|packages?|publishers?|maintainers?|skills?|tools?|releases?|versions?|"
                         r"listings?|repos?|repositor(?:y|ies)|authors?|projects?)\b", re.I)
_SUBJECT_PLACEHOLDER_RE = re.compile(r"\{[^{}]*(name|server|package|publisher|skill|repo|slug)[^{}]*\}", re.I)
_CLAIM_RE = re.compile(r"\b(is|are|was|were|has|have|had|contains?|contained|found|detected|observed|seen|"
                       r"reported|rated|matched|listed|compromised|flagged|scored|exposes?|requests?|sends?|"
                       r"reads?|writes?|can|does|did|stated|states|says?|said|shows?|showed|carries|declares?)\b", re.I)

_MONTH = (r"(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|jun(?:e)?|jul(?:y)?|aug(?:ust)?|"
          r"sep(?:t(?:ember)?)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)")
_DATE_RE = re.compile(r"\b\d{4}-\d{2}-\d{2}\b|\b\d{1,2}\s+" + _MONTH + r"\.?\s+\d{4}\b|\b" + _MONTH
                      + r"\.?\s+\d{1,2},?\s+\d{4}\b|\b" + _MONTH + r"\s+\d{4}\b", re.I)
_DATE_PLACEHOLDER_RE = re.compile(r"\{[^{}]*(date|_at\b|_at[^a-z]|as_?of|when|day|seen|since|timestamp|"
                                  r"_ts\b|time|_on\b)[^{}]*\}", re.I)
_ANON_PLACEHOLDER_RE = re.compile(r"\{\}|\{\d+\}|%\(?\w*\)?[sdr]")

_QUOTE_RE = re.compile(r"“[^”]+”|\"[^\"]+\"|‘[^’]+’|«[^»]+»")
# A placeholder is a brace group with no space in it; "{any words here}" is prose and is still read.
_PLACEHOLDER_RE = re.compile(r"\{[^{}\s]{0,80}\}")
# A Python string is read as HTML only when it holds something shaped like a real tag.
_TAG_RE = re.compile(r"</?[A-Za-z][\w-]*(?:\s+[\w:.-]+=(?:\"[^\"]*\"|'[^']*'|[^\s<>\"'=]+))*\s*/?>")
_ATTRIBUTED_RE = re.compile(r"\b(reported by|according to|as reported|stated (?:on|that)|states that|"
                            r"said (?:on|that)|reports? that|published by|advisory|source:)", re.I)
_OPINION_RE = re.compile(r"\b(rated|rating|we rate|our (?:view|opinion|estimate|rating|label)|opinion|"
                         r"heuristic|estimat\w+|labell?ed|tier)\b", re.I)
_OBSERVATION_RE = re.compile(r"\b(observed|seen|as of|matched|listed|contained|recorded|checked on|read on|"
                             r"fetched|last (?:seen|checked|scored|read))\b", re.I)

_URL_RE = re.compile(r"https?://\S+|(?<![\w{])/[\w\-./{}#=?&%]+")
_CODE_SPAN_RE = re.compile(r"`[^`]*`")
_SQL_RE = re.compile(r"^\s*(select|insert|update|delete|with|create|alter|drop)\b.*\b(from|into|set|table|as)\b",
                     re.I | re.S)
_SENT_SPLIT_RE = re.compile(r"(?<=[.!?])[\"”’)]?\s+(?=[A-Z\"“‘{(\[])|\n\s*\n|\n\s*[-*•]\s+")
_LOG_NAMES = {"log", "logger", "logging", "_log", "LOG"}
_LOG_METHODS = {"debug", "info", "warning", "warn", "error", "exception", "critical"}


# --------------------------------------------------------------------------- text extraction

class _Text(HTMLParser):
    """Collects visible text with line numbers; skips script/style; marks quotes; notes danger classes."""

    BLOCK = {"p", "div", "li", "br", "h1", "h2", "h3", "h4", "h5", "h6", "td", "th", "tr", "section",
             "title", "dt", "dd", "pre", "summary", "label", "option", "button"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.chunks = []          # [line, text]
        self.danger = []          # (line, class value)
        self._skip = 0
        self._cur = None

    def _break(self):
        self._cur = None

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style", "template", "noscript"):
            self._skip += 1
        for k, v in attrs:
            if k == "class" and v and DANGER_CLASS_RE.search(v):
                self.danger.append((self.getpos()[0], v))
            if k in ("title", "alt", "aria-label", "placeholder") and v and not self._skip:
                self._break()                 # attribute text a reader is shown is read as its own piece
                self._add(v)
                self._break()
        if tag in self.BLOCK:
            self._break()
        if tag in ("q", "blockquote"):
            self._add("“")

    def handle_endtag(self, tag):
        if tag in ("script", "style", "template", "noscript") and self._skip:
            self._skip -= 1
        if tag in ("q", "blockquote"):
            self._add("”")
        if tag in self.BLOCK:
            self._break()

    def handle_data(self, data):
        if not self._skip:
            self._add(data)

    def _add(self, data):
        if self._cur is None:
            if not data.strip():
                return
            self._cur = [self.getpos()[0], ""]
            self.chunks.append(self._cur)
        self._cur[1] += data


class _Unfinished(ValueError):
    """Markup that stops part-way, so some of its text would be dropped without notice."""


_JINJA_EXPR_RE = re.compile(r"\{\{\s*(.*?)\s*\}\}", re.S)
_JINJA_STMT_RE = re.compile(r"\{%.*?%\}|\{#.*?#\}", re.S)


def _placeholder(expr_text):
    """A template or f-string expression becomes {name.like.this} so the date and subject hints still work."""
    inner = re.sub(r"[^\w.]+", ".", expr_text).strip(".")[:60]
    return "{" + inner + "}"


def _html_chunks(text, line_offset=0):
    """-> (chunks [(line, text)], danger [(line, class)]). Jinja expressions become placeholders."""
    text = _JINJA_STMT_RE.sub(lambda m: "\n" * m.group(0).count("\n"), text)
    text = _JINJA_EXPR_RE.sub(lambda m: _placeholder(m.group(1)) + "\n" * m.group(0).count("\n"), text)
    p = _Text()
    p.feed(text)
    pending = p.rawdata
    p.close()
    if p._skip or "<" in pending:
        raise _Unfinished("HTML ends inside an unclosed tag, comment or script; the text after it was not read")
    return ([(ln + line_offset, t) for ln, t in p.chunks],
            [(ln + line_offset, c) for ln, c in p.danger])


_HEADER_POLICY_RE = re.compile(r"\b(?:default|script|style|img|font|connect|frame|object|base|form)-(?:src|uri|action|ancestors)\s+['\"*a-z]")


def _looks_like_prose(s):
    s = s.strip()
    if len(s) < 12 or " " not in s:
        return False
    words = re.findall(r"[A-Za-z][A-Za-z'’-]+", s)
    if len(words) < 3:
        return False
    if _SQL_RE.match(s) or _HEADER_POLICY_RE.search(s):
        return False  # a query or a response-header policy value is not a sentence a reader sees
    lettery = sum(ch.isalpha() or ch.isspace() for ch in s)
    return lettery / len(s) >= 0.6


class _PyStrings(ast.NodeVisitor):
    """Collects string values a page could show. Skips docstrings, log calls, regex sources and annotations."""

    def __init__(self):
        self.found = []           # (line, text)
        self.skipped = {"docstring": 0, "log_call": 0, "regex_source": 0}

    def _docstring_skip(self, node):
        body = getattr(node, "body", None)
        if body and isinstance(body[0], ast.Expr) and isinstance(getattr(body[0], "value", None), ast.Constant) \
                and isinstance(body[0].value.value, str):
            self.skipped["docstring"] += 1
            for child in body[1:]:
                self.visit(child)
            for field in ("args", "decorator_list", "bases", "keywords", "returns"):
                val = getattr(node, field, None)
                for item in (val if isinstance(val, list) else [val] if val is not None else []):
                    self.visit(item)
            return True
        return False

    def visit_Module(self, node):
        if not self._docstring_skip(node):
            self.generic_visit(node)

    visit_FunctionDef = visit_AsyncFunctionDef = visit_ClassDef = visit_Module

    def visit_Call(self, node):
        f = node.func
        if isinstance(f, ast.Attribute) and isinstance(f.value, ast.Name):
            if f.value.id in _LOG_NAMES and f.attr in _LOG_METHODS:
                self.skipped["log_call"] += 1
                return
            if f.value.id == "re":
                self.skipped["regex_source"] += 1
                return
        self.generic_visit(node)

    def _flatten(self, node):
        """Joins + concatenations and f-strings into one text; other expressions become placeholders."""
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            return node.value, True
        if isinstance(node, ast.JoinedStr):
            parts = []
            for v in node.values:
                if isinstance(v, ast.Constant) and isinstance(v.value, str):
                    parts.append(v.value)
                else:
                    inner = getattr(v, "value", v)
                    parts.append(_placeholder(ast.unparse(inner)))
                    self.visit(inner)          # strings nested inside the expression are read on their own
            return "".join(parts), True
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
            left, l_str = self._flatten(node.left)
            right, r_str = self._flatten(node.right)
            if l_str or r_str:
                return left + right, True
            return _placeholder(ast.unparse(node)), False
        self.visit(node)
        return _placeholder(ast.unparse(node)), False

    def _take(self, node):
        text, is_str = self._flatten(node)
        if is_str:
            self.found.append((node.lineno, text))

    def visit_Constant(self, node):
        if isinstance(node.value, str):
            self.found.append((node.lineno, node.value))

    def visit_JoinedStr(self, node):
        self._take(node)

    def visit_BinOp(self, node):
        if isinstance(node.op, ast.Add):
            self._take(node)
        else:
            self.generic_visit(node)


def _json_strings(obj, out):
    if isinstance(obj, str):
        out.append(obj)
    elif isinstance(obj, dict):
        for v in obj.values():
            _json_strings(v, out)
    elif isinstance(obj, list):
        for v in obj:
            _json_strings(v, out)


def extract(path, raw):
    """-> dict(status, reason, chunks [(line, text)], danger [(line, cls)], skipped {}).

    status is "read" or "incomplete"; a file that cannot be parsed is never reported as read.
    """
    ext = path.suffix.lower()
    out = {"status": "read", "reason": "", "chunks": [], "danger": [], "skipped": {}}
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as e:
        out.update(status="incomplete", reason="not valid UTF-8 text (%s)" % e.reason)
        return out
    if "\x00" in text:
        out.update(status="incomplete", reason="contains NUL bytes; treated as binary")
        return out
    if ext in PY_EXT:
        try:
            tree = ast.parse(text)
        except (SyntaxError, ValueError, RecursionError) as e:
            out.update(status="incomplete", reason="Python did not parse: %s" % type(e).__name__)
            return out
        v = _PyStrings()
        try:
            v.visit(tree)
        except RecursionError:
            out.update(status="incomplete", reason="Python is nested too deeply to walk")
            return out
        out["skipped"] = v.skipped
        for line, s in v.found:
            chunks = None
            if _TAG_RE.search(s):
                try:
                    chunks, danger = _html_chunks(s, line_offset=line - 1)
                except _Unfinished:
                    chunks = None          # a piece of markup: read the string as plain text instead
            if chunks is not None:
                out["chunks"].extend(c for c in chunks if _looks_like_prose(c[1]))
                out["danger"].extend(danger)
            elif _looks_like_prose(s):
                out["chunks"].append((line, s))
    elif ext in HTML_EXT:
        try:
            out["chunks"], out["danger"] = _html_chunks(text)
        except _Unfinished as e:
            out.update(status="incomplete", reason=str(e))
            return out
    elif ext in JSON_EXT:
        try:
            strings = []
            # object_pairs_hook keeps every value, so a repeated key cannot hide an earlier string
            _json_strings(json.loads(text, object_pairs_hook=lambda pairs: [v for _, v in pairs]), strings)
        except (ValueError, RecursionError) as e:
            out.update(status="incomplete", reason="JSON did not parse: %s" % type(e).__name__)
            return out
        out["chunks"] = [(0, s) for s in strings if _looks_like_prose(s)]
    else:
        line = 1
        for block in re.split(r"(\n\s*\n)", text):
            if block.strip():
                out["chunks"].append((line, block))
            line += block.count("\n")
    return out


# --------------------------------------------------------------------------- sentence reading

def split_sentences(text):
    return [s for s in (re.sub(r"\s+", " ", p or "").strip() for p in _SENT_SPLIT_RE.split(text)) if s]


def _strip_noise(s):
    return _CODE_SPAN_RE.sub(" ", _URL_RE.sub(" ", s))


def has_date(s):
    return bool(_DATE_RE.search(s) or _DATE_PLACEHOLDER_RE.search(s))


def classify(sentence):
    """-> one of quote, attributed_report, stated_opinion, dated_observation, unclassified."""
    s = _strip_noise(sentence)
    quoted = sum(len(m.group(0)) for m in _QUOTE_RE.finditer(s))
    letters = max(1, len(s))
    if quoted and quoted / letters >= 0.5:
        return "quote"
    if _ATTRIBUTED_RE.search(s):
        return "attributed_report"
    if _OPINION_RE.search(s):
        return "stated_opinion"
    if _OBSERVATION_RE.search(s) or has_date(s):
        return "dated_observation"
    return "unclassified"


def is_server_claim(sentence):
    s = _strip_noise(sentence)
    if s.rstrip().endswith("?"):
        return False
    subject = _SUBJECT_RE.search(s) or _SUBJECT_PLACEHOLDER_RE.search(sentence)
    return bool(subject and _CLAIM_RE.search(s))


def lint_sentence(sentence):
    """-> (class or None, [flag dicts]). Class is None when the sentence is not a claim about a server."""
    flags = []
    plain = _strip_noise(sentence)
    outside_quotes = _QUOTE_RE.sub(" ", plain)
    outside_quotes = _PLACEHOLDER_RE.sub(" ", outside_quotes)
    for m in _WORD_RE.finditer(outside_quotes):
        word = m.group(1).lower()
        negated = bool(_NEGATION_RE.search(outside_quotes[:m.start()]))
        direction = "all_clear" if word in ALL_CLEAR_WORDS else "accusing"
        flags.append({"kind": "verdict_word_after_negation" if negated else "verdict_word",
                      "word": word, "direction": direction,
                      "note": ("the word follows a negation in the same sentence; a shortened quote can drop "
                               "the negation" if negated else
                               "verdict word in our own voice, outside quote marks")})
    for m in _PHRASE_RE.finditer(outside_quotes):
        flags.append({"kind": "all_clear_phrase", "word": m.group(0).lower(), "direction": "all_clear",
                      "note": "reads as reassurance; say what was read and what was not"})
    if not is_server_claim(sentence):
        return None, flags
    cls = classify(sentence)
    if cls == "unclassified":
        flags.append({"kind": "no_class",
                      "note": "claim about a server that fits none of: quote, dated observation, "
                              "attributed report, stated opinion"})
    if cls != "quote" and not has_date(plain):
        if _ANON_PLACEHOLDER_RE.search(plain):
            flags.append({"kind": "date_not_visible",
                          "note": "no date in the sentence text; one may arrive through an unnamed placeholder"})
        else:
            flags.append({"kind": "undated_claim",
                          "note": "no date inside the sentence; a banner date does not travel with a quote"})
    return cls, flags


# --------------------------------------------------------------------------- run and report

def _iter_files(paths):
    """Yields (path, found). found is False for a named folder in which no file was found to read."""
    for p in paths:
        p = Path(p)
        if p.is_dir():
            any_file = False
            for f in sorted(x for x in p.rglob("*") if x.is_file()):
                rel = f.relative_to(p).parts
                if "__pycache__" not in rel and not any(part.startswith(".") for part in rel):
                    any_file = True
                    yield f, True
            if not any_file:
                yield p, False
        else:
            yield p, True


def run(paths, today=None, max_flags=2000):
    today = today or date.today().isoformat()
    files, flags, not_read = [], [], []
    class_counts = {"quote": 0, "dated_observation": 0, "attributed_report": 0, "stated_opinion": 0,
                    "unclassified": 0}
    kind_counts = {}
    sentences_total = claims_total = 0
    dropped = 0
    for f, found in _iter_files(paths):
        rec = {"path": str(f), "status": "read", "reason": "", "sentences_read": 0, "server_claims": 0,
               "flags": 0}
        files.append(rec)
        if not found:
            rec.update(status="incomplete", reason="folder holds no file this tool would open")
            not_read.append(rec["path"])
            continue
        if f.suffix.lower() not in SUPPORTED:
            rec.update(status="not_read", reason="file type %r is not read by this tool" % f.suffix)
            not_read.append(rec["path"])
            continue
        try:
            size = f.stat().st_size
            raw = f.read_bytes()[:MAX_FILE_BYTES + 1]
        except OSError as e:
            rec.update(status="incomplete", reason="could not be opened: %s" % type(e).__name__)
            not_read.append(rec["path"])
            continue
        if size == 0:
            rec.update(status="incomplete", reason="empty file; nothing to read")
            not_read.append(rec["path"])
            continue
        if len(raw) > MAX_FILE_BYTES:
            rec.update(status="incomplete", reason="larger than %d bytes; not read" % MAX_FILE_BYTES)
            not_read.append(rec["path"])
            continue
        try:
            got = extract(f, raw)
            pieces = [(line, split_sentences(text)) for line, text in got["chunks"]]
        except (RecursionError, MemoryError, ValueError, TypeError, AttributeError, IndexError, KeyError) as e:
            got = {"status": "incomplete", "reason": "reader failed: %s" % type(e).__name__}
        if got["status"] == "read" and not any(sents for _, sents in pieces) and not got["danger"]:
            # A: a file that yields no sentence was not shown to hold acceptable wording
            got = {"status": "incomplete", "reason": "opened, but no sentence was found in it to read"}
        if got["status"] != "read":
            rec.update(status=got["status"], reason=got["reason"])
            not_read.append(rec["path"])
            continue
        if got["skipped"]:
            rec["strings_skipped"] = got["skipped"]

        def add(line, kind, sentence, cls, extra):
            nonlocal dropped
            kind_counts[kind] = kind_counts.get(kind, 0) + 1
            rec["flags"] += 1
            if len(flags) >= max_flags:
                dropped += 1
                return
            row = {"file": rec["path"], "line": line, "kind": kind, "sentence_class": cls,
                   "sentence": sentence[:300]}
            row.update(extra)
            flags.append(row)

        for line, cls_value in got["danger"]:
            add(line, "danger_styling", 'class="%s"' % cls_value[:120], None,
                {"note": "danger-style class name; neutral styling is the stated rule for a match or a tier"})
        for line, sentences in pieces:
            for sentence in sentences:
                rec["sentences_read"] += 1
                cls, sflags = lint_sentence(sentence)
                if cls is not None:
                    rec["server_claims"] += 1
                    class_counts[cls] += 1
                for fl in sflags:
                    kind = fl.pop("kind")
                    add(line, kind, sentence, cls, fl)
        sentences_total += rec["sentences_read"]
        claims_total += rec["server_claims"]

    read_count = sum(1 for r in files if r["status"] == "read")
    if not files or read_count == 0:
        status = "incomplete"
        status_note = "No file was read, so nothing can be said about the wording."
    elif not_read:
        status = "incomplete"
        status_note = "%d of %d files were not read; flags below cover only the files that were." % (
            len(not_read), len(files))
    elif kind_counts:
        status = "flags_raised"
        status_note = "Flags were raised in the files read. A flag is a prompt for a person to look, not a finding."
    else:
        status = "no_flags_in_what_was_read"
        status_note = ("No flag was raised in the files read. This is not an all-clear: see limits and "
                       "files for what the reading covered.")
    return {
        "tool": TOOL,
        "run_on": today,
        "what_this_is": "A pattern match on wording, run on %s over the files listed. Report-only. "
                        "Not legal advice and not a review of any server." % today,
        "status": status,
        "status_note": status_note,
        "totals": {"files_named": len(files), "files_read": read_count, "files_not_read": len(not_read),
                   "sentences_read": sentences_total, "server_claims": claims_total,
                   "flags": sum(kind_counts.values()), "flags_listed": len(flags),
                   "flags_not_listed_over_cap": dropped},
        "server_claims_by_class": class_counts,
        "flags_by_kind": dict(sorted(kind_counts.items())),
        "not_read": not_read,
        "limits": [
            "Only the named files were read; pages built elsewhere, JavaScript and text that comes from a "
            "database or a model at request time were not read.",
            "Python strings are read from the source; whether a given string reaches a public page was not checked.",
            "Log calls, regular-expression sources and docstrings in Python files were skipped.",
            "A sentence split across several separate string pieces is read piece by piece and can be misread.",
            "The class is guessed from wording cues; a sentence can be given a class it does not deserve.",
            "A date placeholder is recognised by its name only; whether it renders a date was not checked.",
            "Words inside quote marks are not flagged; whether the quote has a source was not checked.",
            "HTML attribute text other than title, alt, aria-label and placeholder, <template> bodies, Python "
            "bytes literals and string literals inside a template expression were not read.",
            "Hidden files and folders inside a named folder were skipped and are not listed.",
            "Look-alike letters, full-width letters and words split by invisible characters are not matched.",
        ],
        "files": files,
        "flags": flags,
    }


def main(argv=None):
    ap = argparse.ArgumentParser(prog=TOOL, description="Report-only wording lint for public sentences.")
    ap.add_argument("paths", nargs="+", help="files or folders to read")
    ap.add_argument("--out", required=True, help="path of the JSON report to write")
    ap.add_argument("--date", default=None, help="run date to stamp on the report (default: today)")
    ap.add_argument("--max-flags", type=int, default=2000, help="most flags to list in full (all are counted)")
    args = ap.parse_args(argv)
    report = run(args.paths, today=args.date, max_flags=args.max_flags)
    out = Path(args.out)
    try:
        out.parent.mkdir(parents=True, exist_ok=True)
        # backslashreplace: a lone surrogate from a source string is written as an escape, not a crash
        out.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8",
                       errors="backslashreplace")
    except OSError as e:
        print("%s: no report written, --out %r could not be written (%s)" % (TOOL, args.out, type(e).__name__),
              file=sys.stderr)
        return 2
    t = report["totals"]
    print(("%s %s: status=%s; read %d of %d files, %d sentences, %d server claims, %d flags; report at %s. %s" % (
        TOOL, report["run_on"], report["status"], t["files_read"], t["files_named"], t["sentences_read"],
        t["server_claims"], t["flags"], out, report["status_note"])).encode("utf-8", "backslashreplace").decode("utf-8"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
