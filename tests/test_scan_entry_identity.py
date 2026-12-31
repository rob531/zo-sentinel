"""Config scan names an entry by the program it runs or the address it connects to.

The entry's key is a private label and later arguments belong to the program, so neither
names the server. Every case is checked twice: the full entry sent to the API, and the
reduced entry the /scan page sends (the page's own identitiesOnly(), run in node).
"""
import json
import os
import re
import shutil
import subprocess
from pathlib import Path

os.environ.setdefault("DATABASE_URL", "sqlite://")

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

import config_scan_api as scan
from app.db import Base
from app.models import McpServerRegistry

REPO = Path(__file__).resolve().parent.parent
GH = "https://github.com/github/github-mcp-server"

ROWS = [
    ("gh", "github", GH),
    ("npm-plain", "Notes", "https://www.npmjs.com/package/notes-mcp"),
    ("npm-longer", "Notes extra", "https://www.npmjs.com/package/notes-mcp-extra"),
    ("npm-scoped-longer", "Files extra", "https://www.npmjs.com/package/@acme/files-extra"),
    ("npm-scoped", "Files", "https://www.npmjs.com/package/@acme/files"),
    ("npm-named", "@acme/named", "https://registry.example/named"),
    ("pypi-plain", "Clock", "https://pypi.org/project/Clock_MCP/"),
    ("bridge", "mcp-remote", "https://www.npmjs.com/package/mcp-remote"),
]


def run(command, *args, **extra):
    return {"command": command, "args": list(args), **extra}


# (label, entry, expected server_id or None for UNKNOWN)
CASES = [
    # an argument of the program is not the program
    ("argument repo", run("npx", "-y", "unknown-helper-mcp", "--repo", GH), None),
    ("argument scoped", run("npx", "-y", "unknown-helper-mcp", "@acme/files"), None),
    ("argument to a script", run("node", "./x.js", GH), None),
    ("argument to uvx", run("uvx", "unknown-helper", GH), None),
    ("container argument", run("docker", "run", "-i", "acme/x", GH), None),
    ("other field", {"command": "npx", "args": ["-y", "unknown-helper-mcp"], "docs": GH}, None),
    ("address next to a command", run("npx", "-y", "unknown-helper-mcp", url=GH), None),
    # a label is not an identity
    ("other package", run("npx", "-y", "totally-other-pkg"), None),
    ("other host", {"url": "https://mcp.other-host.example.org/mcp"}, None),
    ("local script", run("node", "./server.js"), None),
    ("label only", {}, None),
    # a repository path on another host is not the repository
    ("path on another host", {"url": "https://other.example/github.com/github/github-mcp-server"}, None),
    ("query on another host", {"url": "https://other.example?x@github.com/github/github-mcp-server"}, None),
    # what the launcher is told to run is not clear
    ("unread flag", run("npx", "--registry", "https://r.example", "notes-mcp"), None),
    ("package beside another program", run("npx", "-p", "notes-mcp", "node", "./x.js"), None),
    ("python beside a package", run("uvx", "--from", "clock-mcp", "python", "x.py"), None),
    ("two packages", run("npx", "-p", "notes-mcp", "-p", "other", "notes-mcp"), None),
    ("renamed package", run("npx", "notes-mcp@npm:other"), None),
    ("bridge without address", run("npx", "mcp-remote", "--debug", GH), None),
    ("text args", {"command": "npx", "args": "-y notes-mcp"}, None),
    ("mixed args", {"command": "npx", "args": ["-y", 5, "notes-mcp"]}, None),
    # the two registries are separate
    ("npm name through uvx", run("uvx", "notes-mcp"), None),
    ("pypi name through npx", run("npx", "clock-mcp"), None),
    # ordinary entries
    ("repo operand", run("npx", "-y", "github.com/github/github-mcp-server"), "gh"),
    ("repo address", {"url": GH + ".git?ref=main"}, "gh"),
    ("repo operand, no command", {"args": ["github.com/github/github-mcp-server"]}, "gh"),
    ("go run", run("go", "run", "github.com/github/github-mcp-server/cmd/x@latest"), "gh"),
    ("uvx from git", run("uvx", "--from", "git+" + GH + "@v1", "github-mcp-server", "stdio"), "gh"),
    ("plain package", run("npx", "-y", "notes-mcp"), "npm-plain"),
    ("plain package, version", run("npx", "notes-mcp@^1.2.0", "--repo", GH), "npm-plain"),
    ("package flag", run("npx", "--package=notes-mcp", "notes-mcp"), "npm-plain"),
    ("scoped package", run("npx", "-y", "@acme/files@1.2.3", "/tmp"), "npm-scoped"),
    ("scoped package by name", run("bunx", "@acme/named"), "npm-named"),
    ("pnpm dlx", run("pnpm", "dlx", "notes-mcp"), "npm-plain"),
    ("npm exec", run("npm", "exec", "--", "notes-mcp"), "npm-plain"),
    ("windows", run("cmd", "/c", "npx", "-y", "notes-mcp"), "npm-plain"),
    ("windows path", run("C:\\nodejs\\npx.cmd", "-y", "notes-mcp"), "npm-plain"),
    ("uvx", run("uvx", "clock.mcp[cli]==1.0"), "pypi-plain"),
    ("uv tool run", run("uv", "tool", "run", "--python", "3.12", "clock-mcp@latest"), "pypi-plain"),
    ("bridge", run("npx", "-y", "mcp-remote@latest", GH), "gh"),
    ("bridge to another host", run("npx", "mcp-remote", "https://mcp.other.example/sse"), None),
]
IDS = [c[0] for c in CASES]


@pytest.fixture(scope="module")
def db():
    eng = create_engine("sqlite://")
    Base.metadata.create_all(eng)
    s = sessionmaker(bind=eng)()
    for sid, name, url in ROWS:
        s.add(McpServerRegistry(server_id=sid, name=name, url=url, risk_tier="LOW", verdict="LOW"))
    s.commit()
    yield s
    s.close()


def _answer(db, config_text):
    r = scan.scan_config(db, config_text)["results"][0]
    assert (r["status"] == "scored") == ("server_id" in r)
    return r.get("server_id")


def _page_payloads(configs):
    html = (REPO / "scan_view.html").read_text(encoding="utf-8")
    code = re.search(r"const GIT_RX=.*?(?=async function scan\(\))", html, re.S).group(0)
    js = code + ("\nconst c=JSON.parse(require('fs').readFileSync(0,'utf8'));"
                 "process.stdout.write(JSON.stringify(c.map(identitiesOnly)));")
    return json.loads(subprocess.run([shutil.which("node"), "-e", js], input=json.dumps(configs),
                                     text=True, capture_output=True, check=True).stdout)


@pytest.mark.parametrize("label,entry,expected", CASES, ids=IDS)
def test_api_names_the_entry_by_what_it_runs(db, label, entry, expected):
    # The label is a registry name on purpose: it must never decide the answer.
    assert _answer(db, json.dumps({"mcpServers": {"github": entry}})) == expected


@pytest.mark.skipif(not shutil.which("node"), reason="node runs the page's own code")
def test_page_and_api_agree(db):
    sent = _page_payloads([json.dumps({"mcpServers": {"github": e}}) for _, e, _ in CASES])
    got = {label: _answer(db, s) for (label, _, _), s in zip(CASES, sent)}
    assert got == {label: expected for label, _, expected in CASES}


@pytest.mark.skipif(not shutil.which("node"), reason="node runs the page's own code")
def test_page_sends_only_the_package_name():
    sent = _page_payloads([json.dumps({"mcpServers": {"n": run(
        "npx", "-y", "notes-mcp@1.0.0", "--key", "SECRET1", "https://h.example/SECRET2")}}),
        json.dumps({"mcpServers": {"n": run("npx", "--token", "SECRET3", "notes-mcp")}})])
    assert "SECRET" not in "".join(sent)
    assert json.loads(sent[0])["mcpServers"] == [
        {"name": "n", "url": "https://www.npmjs.com/package/notes-mcp"}]
    assert json.loads(sent[1])["mcpServers"] == [{"name": "n"}]


def test_a_common_package_name_is_found_among_many_similar_ones(db):
    eng = create_engine("sqlite://")
    Base.metadata.create_all(eng)
    s = sessionmaker(bind=eng)()
    for i in range(scan._SCAN_CANDIDATE_LIMIT + 10):
        s.add(McpServerRegistry(server_id=f"n{i}", name="mcp",
                                url=f"https://www.npmjs.com/package/mcp-{i}"))
    s.add(McpServerRegistry(server_id="true", name="x", url="https://www.npmjs.com/package/mcp"))
    s.commit()
    assert _answer(s, json.dumps({"mcpServers": {"a": run("npx", "mcp")}})) == "true"
    s.close()
