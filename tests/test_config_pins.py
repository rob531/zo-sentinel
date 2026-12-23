"""Tests for app/static/config_pins.js (package S44; findings I-049, I-061, I-046).

The module is pure JavaScript with no DOM, so the tests run the file itself under Node and read
its JSON answer. Where Node is not installed those tests skip; the text checks at the bottom
(no DOM, no network, not loaded by any page, not served) run everywhere.

Report-only: nothing here writes anywhere, reads a rating or touches the network.
Undo: delete this file and app/static/config_pins.js; nothing else refers to them.
"""
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
JS = REPO / "app" / "static" / "config_pins.js"
TODAY = "2026-12-23"
needs_node = pytest.mark.skipif(not shutil.which("node"), reason="node runs the module's own code")

_DRIVER = """
const C = require(%s);
const jobs = JSON.parse(require('fs').readFileSync(0, 'utf8'));
const out = jobs.map(function (j) {
  if (j.fn === 'parsePin') return C.parsePin(j.tok, j.eco);
  if (j.fn === 'keyLike') return C.keyLike(j.name);
  if (j.fn === 'readEntry') return C.readEntry(j.name, j.spec);
  if (j.fn === 'assess') return C.assess(j.data, { today: j.today });
  throw new Error('unknown job');
});
process.stdout.write(JSON.stringify(out));
"""


def _run(jobs):
    done = subprocess.run([shutil.which("node"), "-e", _DRIVER % json.dumps(str(JS))], input=json.dumps(jobs),
                          text=True, capture_output=True, check=True, timeout=20)
    return json.loads(done.stdout)


def _pins(pairs):
    return _run([{"fn": "parsePin", "tok": tok, "eco": eco} for tok, eco in pairs])


def _assess(servers, today=TODAY):
    return _run([{"fn": "assess", "data": servers, "today": today}])[0]


def _cfg(**servers):
    return {"mcpServers": servers}


SHA = "a" * 64
COMMIT = "c" * 40
FS = "@modelcontextprotocol/server-filesystem"
GH_IMAGE = "ghcr.io/github/github-mcp-server"
GIT = "git+https://github.com/modelcontextprotocol/servers"

# token, ecosystem, expected kind, expected name, expected normalised version
PIN_TABLE = [
    (FS + "@2025.1.1", "npm", "EXACT", FS, "2025.1.1"),
    (FS + "@v1.2.3", "npm", "EXACT", FS, "1.2.3"),
    ("firecrawl-mcp@2.0.0-rc.1", "npm", "EXACT", "firecrawl-mcp", "2.0.0-rc.1"),
    ("firecrawl-mcp", "npm", "NONE", "firecrawl-mcp", None),
    ("@playwright/mcp@latest", "npm", "FLOATING_TAG", "@playwright/mcp", None),
    ("firecrawl-mcp@next", "npm", "FLOATING_TAG", "firecrawl-mcp", None),
    ("firecrawl-mcp@^1.2", "npm", "RANGE", "firecrawl-mcp", None),
    ("firecrawl-mcp@1", "npm", "RANGE", "firecrawl-mcp", None),
    ("firecrawl-mcp@1.x", "npm", "RANGE", "firecrawl-mcp", None),
    ("mcp-server-fetch==1.0", "pypi", "EXACT", "mcp-server-fetch", "1.0"),
    ("MCP_Server.Fetch[extra]==2025.1.2", "pypi", "EXACT", "mcp-server-fetch", "2025.1.2"),
    ("mcp-server-fetch@0.6.2", "pypi", "EXACT", "mcp-server-fetch", "0.6.2"),
    ("mcp-server-fetch", "pypi", "NONE", "mcp-server-fetch", None),
    ("mcp-server-fetch@latest", "pypi", "FLOATING_TAG", "mcp-server-fetch", None),
    ("mcp-server-fetch>=1", "pypi", "RANGE", "mcp-server-fetch", None),
    ("mcp-server-fetch==1.*", "pypi", "RANGE", "mcp-server-fetch", None),
    ("mcp-server-fetch>=1,<2", "pypi", "RANGE", "mcp-server-fetch", None),
    (GH_IMAGE + "@sha256:" + SHA, "image", "DIGEST", GH_IMAGE, "sha256:" + SHA),
    (GH_IMAGE + ":1.2@sha256:" + SHA, "image", "DIGEST", GH_IMAGE, "sha256:" + SHA),
    (GH_IMAGE + ":v0.5.0", "image", "VERSION_TAG", GH_IMAGE, "v0.5.0"),
    (GH_IMAGE + ":latest", "image", "FLOATING_TAG", GH_IMAGE, None),
    (GH_IMAGE, "image", "NONE", GH_IMAGE, None),
    ("localhost:5000/mcp/fetch", "image", "NONE", "localhost:5000/mcp/fetch", None),
    (GIT + ".git@" + COMMIT, "pypi", "COMMIT", "github.com/modelcontextprotocol/servers", COMMIT),
    (GIT + "@main", "pypi", "FLOATING_TAG", "github.com/modelcontextprotocol/servers", None),
    (GIT, "pypi", "NONE", "github.com/modelcontextprotocol/servers", None),
]


@needs_node
def test_the_pin_is_kept_and_sorted_into_a_kind():
    got = _pins([(tok, eco) for tok, eco, _, _, _ in PIN_TABLE])
    for (tok, _eco, kind, name, version), pin in zip(PIN_TABLE, got):
        assert (pin["kind"], pin["name"], pin["version"]) == (kind, name, version), tok


@needs_node
def test_a_prerelease_is_an_exact_version_and_is_marked():
    rc, plain, py = _pins([("firecrawl-mcp@2.0.0-rc.1", "npm"), ("firecrawl-mcp@2.0.0", "npm"),
                           ("mcp-server-fetch==2.0.0rc1", "pypi")])
    assert rc["kind"] == "EXACT" and rc["prerelease"] is True
    assert plain["kind"] == "EXACT" and plain["prerelease"] is False
    assert py["kind"] == "EXACT" and py["prerelease"] is True


@needs_node
def test_broken_pin_text_lands_on_unread_never_on_exact():
    broken = [("firecrawl-mcp@", "npm"), ("", "npm"), ("mcp-server-fetch@1", "pypi"), ("mcp-server-fetch==", "pypi"),
              (GH_IMAGE + "@sha256:abc", "image"), (GH_IMAGE + "@md5:" + SHA, "image"), ("firecrawl-mcp", "cargo"),
              ("Not A Package", "npm"), (GH_IMAGE + ":bad tag!", "image")]
    for (tok, _), pin in zip(broken, _pins(broken)):
        assert pin["kind"] == "UNREAD", tok
        assert pin["version"] is None


@needs_node
def test_key_names_that_look_like_credentials_and_names_that_do_not():
    yes = ["FIRECRAWL_API_KEY", "GITHUB_PERSONAL_ACCESS_TOKEN", "apiKey", "accessToken", "Authorization",
           "X-Api-Key", "DB_PASSWORD", "CLIENT_SECRET", "SENTRY_DSN", "GITHUB_PAT"]
    no = ["PATH", "NODE_ENV", "PORT", "LOG_LEVEL", "KEYBOARD_LAYOUT", "MONKEY_MODE", "HOME", "DEBUG",
          "PATTERN", "DATABASE_URL", "AUTHOR_NAME", ""]
    got = _run([{"fn": "keyLike", "name": n} for n in yes + no])
    assert got == [True] * len(yes) + [False] * len(no)


@needs_node
def test_floating_runner_handed_a_key_gets_one_dated_note():
    a = _assess(_cfg(crawl={"command": "npx", "args": ["-y", "firecrawl-mcp"],
                            "env": {"FIRECRAWL_API_KEY": "fc-VALUE-MUST-NOT-APPEAR", "LOG_LEVEL": "info"}}))
    assert a["status"] == "notes" and a["complete"] is True and len(a["notes"]) == 1
    note = a["notes"][0]
    assert note["code"] == "FLOATING_RUNNER_WITH_KEY" and note["level"] == "informational"
    assert note["entry"] == "crawl" and note["package"] == "firecrawl-mcp" and note["pin_kind"] == "NONE"
    assert note["key_names"] == ["FIRECRAWL_API_KEY"] and note["read_on"] == TODAY
    text = note["text"]
    assert "can pull a newer release when nothing is cached or the cache is refreshed" in text
    assert "firecrawl-mcp@x.y.z" in text and "does not remove supply-chain risk" in text
    assert "as read on " + TODAY in text and "not part of any rating" in text
    assert "fc-VALUE-MUST-NOT-APPEAR" not in json.dumps(a)


@needs_node
def test_note_fires_through_the_other_runners_and_spellings():
    env = {"API_TOKEN": "x"}
    cases = {
        "latest": ({"command": "npx", "args": ["-y", "@playwright/mcp@latest"], "env": env}, "FLOATING_TAG"),
        "range": ({"command": "pnpm", "args": ["dlx", "firecrawl-mcp@^3"], "env": env}, "RANGE"),
        "bunx": ({"command": "bunx", "args": ["firecrawl-mcp"], "env": env}, "NONE"),
        "windows": ({"command": "cmd", "args": ["/c", "npx", "-y", "firecrawl-mcp"], "env": env}, "NONE"),
        "one_string": ({"command": "npx -y firecrawl-mcp", "env": env}, "NONE"),
        "uvx": ({"command": "uvx", "args": ["--python", "3.12", "mcp-server-fetch"], "env": env}, "NONE"),
        "uv_tool": ({"command": "uv", "args": ["tool", "run", "mcp-server-fetch@latest"], "env": env}, "FLOATING_TAG"),
        "pipx": ({"command": "pipx", "args": ["run", "mcp-server-fetch>=1"], "env": env}, "RANGE"),
        "headers": ({"command": "npx", "args": ["firecrawl-mcp"], "headers": {"Authorization": "x"}}, "NONE"),
    }
    a = _assess(_cfg(**{k: v[0] for k, v in cases.items()}))
    assert {n["entry"]: n["pin_kind"] for n in a["notes"]} == {k: v[1] for k, v in cases.items()}
    by = {n["entry"]: n["text"] for n in a["notes"]}
    assert "mcp-server-fetch@x.y.z" in by["uvx"]          # the form uv's own documentation shows
    assert "x.y.z" not in by["pipx"]                      # no example where the runner's syntax was not checked


@needs_node
def test_negative_controls_do_not_trigger():
    key = {"GITHUB_TOKEN": "x"}
    quiet = {
        # one half only: floating, no credential-like key name
        "floating_no_key": {"command": "npx", "args": ["-y", "firecrawl-mcp"], "env": {"LOG_LEVEL": "debug", "PORT": "1"}},
        "floating_no_env": {"command": "uvx", "args": ["mcp-server-fetch"]},
        # one half only: a key, and an exact version
        "exact_npm": {"command": "npx", "args": ["-y", FS + "@2025.1.1", "/tmp"], "env": key},
        "exact_flag": {"command": "npx", "args": ["-y", "--package=firecrawl-mcp@1.2.3", "firecrawl"], "env": key},
        "exact_pypi": {"command": "uvx", "args": ["--from", "mcp-server-fetch==1.0", "mcp-server-fetch"], "env": key},
        "commit": {"command": "uvx", "args": ["--from", GIT + "@" + COMMIT, "mcp-server-fetch"], "env": key},
        # not a package runner at all
        "local": {"command": "node", "args": ["./server.js"], "env": key},
        "local_path": {"command": "npx", "args": ["-y", "./local-server"], "env": key},
        "hosted": {"url": "https://mcp.notion.com/mcp", "headers": {"Authorization": "Bearer x"}},
        "project": {"command": "npm", "args": ["run", "start"], "env": key},
        # images are reported with their pin kind but are outside this note
        "image": {"command": "docker", "args": ["run", "-i", "--rm", "-e", "GITHUB_TOKEN", GH_IMAGE + ":latest"], "env": key},
    }
    a = _assess(_cfg(**quiet))
    assert a["notes"] == [] and a["status"] == "no_note" and a["complete"] is True
    kinds = {e["entry"]: e["pin"]["kind"] for e in a["entries"]}
    assert kinds["exact_npm"] == kinds["exact_flag"] == kinds["exact_pypi"] == "EXACT"
    assert kinds["commit"] == "COMMIT" and kinds["image"] == "FLOATING_TAG"
    assert kinds["local"] == kinds["local_path"] == kinds["hosted"] == kinds["project"] == "NOT_APPLICABLE"
    image = [e for e in a["entries"] if e["entry"] == "image"][0]
    assert image["key_names"] == ["GITHUB_TOKEN"] and image["fixed"] is False


@needs_node
def test_switched_off_and_parked_entries_are_skipped_and_named():
    a = _assess(_cfg(on={"command": "npx", "args": ["firecrawl-mcp@1.2.3"]},
                     off={"command": "npx", "args": ["firecrawl-mcp"], "env": {"API_KEY": "x"}, "disabled": True},
                     _parked={"command": "npx", "args": ["firecrawl-mcp"], "env": {"API_KEY": "x"}}))
    assert a["notes"] == [] and sorted(a["skipped"]) == ["_parked", "off"] and len(a["entries"]) == 1


@needs_node
def test_broken_input_is_incomplete_and_never_reads_as_checked():
    broken = [None, 7, "{not json", [], {}, {"mcpServers": {}}, {"mcpServers": "npx"},
              _cfg(x="npx -y firecrawl-mcp"), _cfg(x={"command": "npx", "args": "firecrawl-mcp"}),
              _cfg(x={"command": "npx", "args": ["-y"]}), _cfg(x={"command": ["npx"], "args": ["firecrawl-mcp"]}),
              _cfg(x={"command": "bash", "args": ["-c", "source ~/.env && ./run.sh"]}),
              _cfg(x={"command": "npx", "args": ["firecrawl-mcp@"], "env": {"API_KEY": "x"}}),
              _cfg(x={}), _cfg(x={"command": "npx", "args": ["firecrawl-mcp"], "disabled": True})]
    for data, a in zip(broken, _run([{"fn": "assess", "data": d, "today": TODAY} for d in broken])):
        assert a["status"] == "incomplete" and a["complete"] is False and a["not_read"], data
        assert a["notes"] == []
        assert all(e["fixed"] is not True for e in a["entries"]), data


@needs_node
def test_one_unread_entry_keeps_the_result_incomplete_beside_readable_ones():
    a = _assess(_cfg(good={"command": "npx", "args": ["firecrawl-mcp@1.2.3"], "env": {"API_KEY": "x"}},
                     odd={"command": "sh", "args": ["-c", "exec ./start"]}))
    assert a["status"] == "incomplete" and a["complete"] is False
    assert [n["entry"] for n in a["not_read"]] == ["odd"]
    b = _assess(_cfg(floating={"command": "npx", "args": ["firecrawl-mcp"], "env": {"API_KEY": "x"}},
                     odd={"command": "sh", "args": ["-c", "exec ./start"]}))
    assert b["status"] == "notes" and b["complete"] is False and len(b["not_read"]) == 1


@needs_node
def test_wording_is_dated_fact_and_an_empty_result_says_what_was_not_read():
    a = _assess(_cfg(a={"command": "npx", "args": ["firecrawl-mcp"], "env": {"API_KEY": "x"}},
                     b={"command": "npx", "args": ["firecrawl-mcp@1.2.3"], "env": {"API_KEY": "x"}}))
    quiet = _assess(_cfg(b={"command": "npx", "args": ["firecrawl-mcp@1.2.3"], "env": {"API_KEY": "x"}}))
    for result in (a, quiet):
        assert "Not read:" in result["limits"] and "not an entry that was checked and passed" in result["limits"]
        assert result["read_on"] == TODAY
        blob = json.dumps(result).lower()
        for word in ("malicious", "safe", "trusted", "clean", "all clear", "secure", "dangerous", "vulnerab"):
            assert word not in blob, word
    assert quiet["status"] == "no_note" and "pass" not in quiet["status"]
    # a date that is not a date is not echoed back
    odd = _assess(_cfg(b={"command": "npx", "args": ["firecrawl-mcp"]}), today="<script>")
    assert re.fullmatch(r"\d{4}-\d{2}-\d{2}", odd["read_on"])


@needs_node
def test_same_input_gives_the_same_answer():
    cfg = _cfg(a={"command": "npx", "args": ["firecrawl-mcp"], "env": {"API_KEY": "x"}},
               b={"command": "uvx", "args": ["mcp-server-fetch==1.0"]})
    assert _assess(cfg) == _assess(cfg)


# ---- added in review: each of these read as "no_note, complete" (or crashed) before the fix ----

@needs_node
def test_review_second_package_or_second_command_is_not_read_as_one_fixed_package():
    key = {"API_KEY": "x"}
    cases = {
        "two_packages": {"command": "npx", "args": ["-p", "firecrawl-mcp@1.2.3", "-p", "@playwright/mcp", "firecrawl"], "env": key},
        "call_string": {"command": "npx", "args": ["--package=firecrawl-mcp@1.2.3", "-c", "npx @playwright/mcp"], "env": key},
        "uvx_with": {"command": "uvx", "args": ["--with", "mcp-server-git", "mcp-server-fetch==1.0"], "env": key},
        "shell_and": {"command": "bash", "args": ["-c", "npx -y firecrawl-mcp@1.2.3 && npx @playwright/mcp"], "env": key},
        "one_arg_or": {"command": "npx", "args": ["firecrawl-mcp@1.2.3 || npx @playwright/mcp"], "env": key},
        "unknown_flag": {"command": "npx", "args": ["--some-new-flag", "@playwright/mcp", "firecrawl-mcp@1.2.3"], "env": key},
    }
    for name, spec in cases.items():
        a = _assess(_cfg(**{name: spec}))
        assert a["status"] == "incomplete" and a["complete"] is False, name
        assert [n["entry"] for n in a["not_read"]] == [name]
        assert a["entries"][0]["fixed"] is not True and a["entries"][0]["pin"]["kind"] == "UNREAD", name


@needs_node
def test_review_env_or_headers_that_are_not_objects_are_not_read_as_no_keys():
    for field, bad in (("env", "API_KEY=x"), ("env", ["API_KEY=x"]), ("headers", "Authorization: x"), ("environment", 7)):
        a = _assess(_cfg(x={"command": "npx", "args": ["firecrawl-mcp"], field: bad}))
        assert a["status"] == "incomplete" and a["complete"] is False and a["notes"] == [], (field, bad)
        assert field in a["not_read"][0]["why"]


@needs_node
def test_review_runner_given_as_a_path_with_a_space_still_gets_the_note():
    key = {"API_KEY": "x"}
    a = _assess(_cfg(win={"command": "C:\\Program Files\\nodejs\\npx.cmd", "args": ["-y", "firecrawl-mcp"], "env": key},
                     mac={"command": "/Users/some one/.local/bin/uvx", "args": ["mcp-server-fetch"], "env": key},
                     pinned={"command": "C:\\Program Files\\nodejs\\npx.cmd", "args": ["-y", "firecrawl-mcp@1.2.3"], "env": key}))
    assert sorted(n["entry"] for n in a["notes"]) == ["mac", "win"]
    assert {e["entry"]: e["runner"] for e in a["entries"]} == {"win": "npx", "mac": "uvx", "pinned": "npx"}


@needs_node
def test_review_git_source_with_no_fixed_ref_on_a_package_runner_gets_the_note():
    key = {"API_KEY": "x"}
    a = _assess(_cfg(no_ref={"command": "uvx", "args": ["--from", GIT, "mcp-server-fetch"], "env": key},
                     branch={"command": "uvx", "args": ["--from", GIT + "@main", "mcp-server-fetch"], "env": key},
                     commit={"command": "uvx", "args": ["--from", GIT + "@" + COMMIT, "mcp-server-fetch"], "env": key},
                     no_key={"command": "uvx", "args": ["--from", GIT, "mcp-server-fetch"]}))
    assert sorted(n["entry"] for n in a["notes"]) == ["branch", "no_ref"]


@needs_node
def test_review_inherited_object_names_are_not_runners_or_key_words():
    got = _run([{"fn": "keyLike", "name": n} for n in ("CONSTRUCTOR_ARGS", "constructor", "__proto__", "toString")]
               + [{"fn": "keyLike", "name": n} for n in ("API_KEYS", "APP_SECRETS", "KEY_PASSPHRASE", "SERVICE_JWT")]
               + [{"fn": "keyLike", "name": "MAX_TOKENS"}])
    assert got == [False] * 4 + [True] * 4 + [False]
    a = _assess(_cfg(x={"command": "constructor", "args": ["firecrawl-mcp"], "env": {"API_KEY": "x"}}))
    assert a["notes"] == [] and a["entries"][0]["runner"] is None


@needs_node
def test_review_note_builder_does_not_crash_on_a_partial_entry():
    script = ("const C = require(%s);"
              "const r = [null, 7, {}, {pin: {kind: 'NONE'}, eco: 'npm'}, {pin: 'NONE', eco: 'npm', runner: 'npx'},"
              " {pin: {kind: 'NONE'}, eco: 'npm', runner: 'npx', package: 'firecrawl-mcp', credential_key_names: 'API_KEY'}]"
              ".map(function (e) { return C.floatingKeyNote(e, '2026-12-23'); });"
              "process.stdout.write(JSON.stringify(r));") % json.dumps(str(JS))
    done = subprocess.run([shutil.which("node"), "-e", script], text=True, capture_output=True, check=True, timeout=20)
    assert json.loads(done.stdout) == [None] * 6


def test_module_has_no_dom_network_or_storage_and_states_its_undo():
    src = JS.read_text(encoding="utf-8")
    code = re.sub(r"/\*.*?\*/", "", src, flags=re.S)
    code = re.sub(r"//[^\n]*", "", code)
    for word in ("document", "window", "fetch(", "XMLHttpRequest", "localStorage", "sessionStorage", "navigator",
                 "WebSocket", "sendBeacon", "import(", "eval(", "process.env", "require("):
        assert word not in code, word
    head = src[:4000]
    assert "Report-only" in head and "Undo: delete this file and its test" in head
    for finding in ("I-049", "I-061", "I-046"):
        assert finding in head


def test_no_page_loads_it_and_the_app_does_not_serve_it():
    for rel in ("scan_view.html", "app/main.py", "app/static/app.html", "app/static/landing.html",
                "app/static/consent_gate.html", "app/static/combination_warning.js"):
        path = REPO / rel
        if path.exists():
            assert "config_pins" not in path.read_text(encoding="utf-8", errors="replace"), rel


def test_review_nothing_in_the_served_tree_or_any_template_names_it():
    # every page, script, style and Python file under app/, templates/ and ui/, plus pages at the repo root
    seen = 0
    roots = [REPO / "app", REPO / "templates", REPO / "ui"]
    paths = [p for root in roots if root.is_dir() for p in root.rglob("*")] + list(REPO.glob("*.html")) + list(REPO.glob("*.py"))
    for path in paths:
        if path == JS or not path.is_file() or path.suffix.lower() not in (".html", ".htm", ".js", ".mjs", ".py", ".jinja", ".j2", ".css"):
            continue
        seen += 1
        assert "config_pins" not in path.read_text(encoding="utf-8", errors="replace"), str(path.relative_to(REPO))
    assert seen > 5          # the scan really read files; an empty walk is not a pass


# --- first real-data run, 2026-12-23: `uv run --with NAME python -m mod` read as a local project ---

@needs_node
def test_first_run_uv_run_with_is_a_fetched_package_not_a_local_project():
    def spec(*args, **env):
        return {"type": "stdio", "command": "uv", "args": list(args), "env": env}
    out = _run([
        {"fn": "readEntry", "name": "a", "spec": spec("run", "--with", "example-pkg[extra]", "python", "-m", "example.serve")},
        {"fn": "readEntry", "name": "b", "spec": spec("run", "--with", "example-pkg==1.2.3", "python", "-m", "example.serve")},
        {"fn": "readEntry", "name": "c", "spec": spec("run", "--with", "example-pkg", "--with", "other-pkg", "python")},
        {"fn": "readEntry", "name": "d", "spec": spec("run", "--with-requirements", "reqs.txt", "python")},
        {"fn": "readEntry", "name": "e", "spec": spec("run", "server.py")},
    ])
    assert (out[0]["pin"]["kind"], out[0]["package"], out[0]["fixed"]) == ("NONE", "example-pkg", False)
    assert (out[1]["pin"]["kind"], out[1]["fixed"]) == ("EXACT", True)
    assert out[2]["pin"]["kind"] == "UNREAD" and out[3]["pin"]["kind"] == "UNREAD"
    assert out[4]["pin"]["kind"] == "NOT_APPLICABLE"          # a plain project run stays as it was
    rep = _assess(_cfg(g=spec("run", "--with", "example-pkg", "python", "-m", "m", EXAMPLE_API_KEY="x")))
    assert rep["status"] == "notes" and rep["notes"][0]["package"] == "example-pkg"
    assert "x.y.z" not in rep["notes"][0]["text"]
