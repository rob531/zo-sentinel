"""The scan page must send only server names and public identities, never the pasted credentials."""
import json
import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

os.environ.setdefault("DATABASE_URL", "sqlite://")
REPO = Path(__file__).resolve().parent.parent

CONFIG = {"mcpServers": {
    "inspector": {"command": "npx", "args": ["-y", "github.com/anthropics/mcp-inspector"],
                  "env": {"API_KEY": "SECRET1", "BASE": "https://env.example/SECRET2"}},
    "fs": {"command": "npx", "args": ["-y", "@modelcontextprotocol/server-filesystem@1.2.3", "/home/SECRET3"]},
    "hosted": {"url": "https://user:SECRET4@mcp.example.com/s/SECRET5/mcp?key=SECRET6",
               "headers": {"Authorization": "Bearer SECRET7"}},
    "repo": {"url": "https://SECRET8@github.com/acme/tool.git?token=SECRET9"},
    "db": {"command": "node", "args": ["./x.js", "postgres://u:SECRET10@db.example/app", "--key=SECRET11"]},
    "odd": None,
}}


def _sent(config_text):
    html = (REPO / "scan_view.html").read_text(encoding="utf-8")
    code = re.search(r"const GIT_RX=.*?(?=async function scan\(\))", html, re.S).group(0)
    js = code + "\nprocess.stdout.write(identitiesOnly(require('fs').readFileSync(0,'utf8')));"
    return subprocess.run([shutil.which("node"), "-e", js], input=config_text, text=True,
                          capture_output=True, check=True).stdout


@pytest.mark.skipif(not shutil.which("node"), reason="node runs the page's own code")
def test_no_secret_leaves_the_browser_and_matching_still_works():
    from config_scan_api import extract_servers
    from vuln_identity import repo_key

    sent = _sent(json.dumps(CONFIG))
    assert "SECRET" not in sent
    hints = {e["name"]: e["hint"] for e in extract_servers(sent)}
    assert set(hints) == set(CONFIG["mcpServers"])
    assert repo_key(hints["inspector"]) == "repo:github.com/anthropics/mcp-inspector"
    assert repo_key(hints["repo"]) == "repo:github.com/acme/tool"
    assert hints["fs"] == "@modelcontextprotocol/server-filesystem"
    assert hints["hosted"] == "https://mcp.example.com"
    assert hints["db"] is None and hints["odd"] is None


@pytest.mark.skipif(not shutil.which("node"), reason="node runs the page's own code")
def test_list_shape_is_kept():
    sent = json.loads(_sent(json.dumps({"servers": [{"name": "a", "url": "https://a.example/k"}, {}]})))
    assert sent == {"mcpServers": [{"name": "a", "url": "https://a.example"}, {"name": "server_1"}]}


def test_page_posts_the_reduced_config():
    html = (REPO / "scan_view.html").read_text(encoding="utf-8")
    assert "JSON.stringify({config:safe})" in html and "{config:cfg}" not in html


def test_server_ignores_addresses_in_env_and_headers():
    from config_scan_api import extract_servers
    cfg = {"mcpServers": {"x": {"command": "node", "env": {"U": "https://env.example/SECRET"},
                                "headers": {"R": "https://h.example/SECRET"}}}}
    assert extract_servers(json.dumps(cfg)) == [{"name": "x", "hint": None}]
