"""Scan-page combination check: off by default, runs in the browser, sends nothing, changes no rating."""
import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

os.environ.setdefault("DATABASE_URL", "sqlite://")
REPO = Path(__file__).resolve().parent.parent
JS = REPO / "app" / "static" / "combination_warning.js"
ROLES = REPO / "app" / "static" / "combination_roles.json"
needs_node = pytest.mark.skipif(not shutil.which("node"), reason="node runs the page's own code")


def _assess(config):
    js = ("const C=require(%s),T=require(%s);"
          "process.stdout.write(JSON.stringify(C.assess(JSON.parse(require('fs').readFileSync(0,'utf8')),T)));"
          % (json.dumps(str(JS)), json.dumps(str(ROLES))))
    out = subprocess.run([shutil.which("node"), "-e", js], input=json.dumps(config), text=True,
                         capture_output=True, check=True).stdout
    return json.loads(out)


def _cfg(**servers):
    return {"mcpServers": servers}


FETCH = {"command": "uvx", "args": ["mcp-server-fetch"]}
FILES = {"command": "npx", "args": ["-y", "@modelcontextprotocol/server-filesystem@2025.1.1", "/home/me"]}
GITHUB = {"command": "docker", "args": ["run", "-i", "--rm", "-e", "GITHUB_PERSONAL_ACCESS_TOKEN",
                                        "ghcr.io/github/github-mcp-server:latest"]}
THINK = {"command": "npx", "args": ["-y", "@modelcontextprotocol/server-sequential-thinking"]}
NOTION = {"url": "https://mcp.notion.com/mcp"}


@needs_node
def test_three_roles_across_two_servers_warn_in_the_four_part_shape():
    a = _assess(_cfg(web=FETCH, files=FILES))
    assert a["triggered"] and a["confidence"] == "medium"
    assert set(a["statement"]) == {"attack", "target", "protection_observed", "confidence", "next_step"}
    assert "files" in a["statement"]["target"] and "web" in a["statement"]["protection_observed"]


@needs_node
def test_one_server_holding_all_three_alone_is_named_but_is_not_a_combination():
    brave = {"command": "npx", "args": ["-y", "@modelcontextprotocol/server-brave-search"]}
    for cfg in (_cfg(github=GITHUB), _cfg(github=GITHUB, think=THINK), _cfg(github=GITHUB, search=brave),
                _cfg(github=GITHUB, again={"url": "https://api.githubcopilot.com/mcp/"})):
        a = _assess(cfg)
        assert not a["triggered"] and [s["name"] for s in a["solo"]] == ["github"]
    same = _assess(_cfg(github=GITHUB, **{"GitHub CLI": {"command": "node", "args": ["./gh.js"]},
                                          "_comment_email": {"command": "node", "args": ["./x.js"]}}))
    assert not same["triggered"] and same["servers"] == 2             # same product twice; parked key skipped
    a = _assess(_cfg(github=GITHUB, files=FILES))                      # a second server adds a target
    assert a["triggered"] and a["kind"] == "new_target" and "github" in a["statement"]["next_step"]


@needs_node
def test_a_read_only_setting_in_the_config_closes_the_way_out():
    ro = {"url": "https://api.githubcopilot.com/mcp/readonly"}
    assert not _assess(_cfg(github=ro, files=FILES))["triggered"]
    flag = dict(GITHUB, env={"GITHUB_READ_ONLY": "1"})
    a = _assess(_cfg(github=flag, files=FILES))
    assert not a["triggered"] and not a["solo"]
    assert _assess(_cfg(github=ro, files=FILES, web=FETCH))["triggered"]   # another way out remains


@needs_node
def test_identity_is_read_from_what_runs_not_from_loose_arguments():
    listed = lambda cfg: {e["name"]: e["key"] for e in _assess(cfg)["entries"]}
    fs, pw = "@modelcontextprotocol/server-filesystem", "@playwright/mcp"
    assert listed(_cfg(a={"command": "node", "args": ["/usr/lib/node_modules/%s/dist/index.js" % fs, "/x"]},
                       b={"command": "npx", "args": ["--package=" + pw, "mcp"]},
                       c={"command": "bash", "args": ["-c", "source ~/.env && npx -y " + fs]},
                       d={"command": "npx", "args": ["-y", "supergateway", "--stdio", "npx -y %s /x" % fs]},
                       e={"command": "uvx", "args": ["zz-unlisted-weather", "--label", "serena"]},
                       f={"command": "uvx", "args": ["--key", "sk-mail-123", "some-pkg"]},
                       )) == {"a": fs, "b": pw, "c": fs, "d": fs, "e": None, "f": None}
    quiet = _assess(_cfg(**{"chrome-extension-docs": {"command": "node", "args": ["./i.js"]},
                            "linear-algebra": {"command": "node", "args": ["./j.js"]}}))
    assert not quiet["triggered"] and quiet["recognised"] == 0


@needs_node
def test_odd_shapes_do_not_break_it():
    a = _assess({"mcpServers": [{"name": {"toString": 1}}, None, 5, "x",
                                {"name": "a", **FILES}, {"name": "a", **FETCH}]})
    assert a["servers"] == 6 and a["triggered"]                        # two entries may share a name
    assert _assess(_cfg(a=dict(FETCH, enabled=False), b=dict(FILES, disabled="true")))["servers"] == 0
    assert _assess({})["servers"] == 0 and _assess([])["servers"] == 0


@needs_node
def test_two_of_three_roles_do_not_warn():
    assert not _assess(_cfg(files=FILES, think=THINK))["triggered"]
    assert not _assess(_cfg(web=FETCH, think=THINK))["triggered"]


@needs_node
def test_weak_roles_do_not_count():
    # Notion reads private pages (strong) but only writes inside its workspace (weak): no way out.
    a = _assess(_cfg(notion=NOTION, search={"command": "npx", "args": ["-y", "@modelcontextprotocol/server-brave-search"]}))
    assert not a["triggered"]


@needs_node
def test_unknown_servers_are_reported_and_never_guessed():
    a = _assess(_cfg(mine={"command": "node", "args": ["./build/index.js"]}, files=FILES))
    assert a["unrecognised"] == ["mine"] and a["recognised"] == 1 and not a["triggered"]


@needs_node
def test_a_chain_that_needs_a_name_guess_is_only_a_possible_chain():
    a = _assess(_cfg(files=FILES, **{"my-scraper": {"command": "python", "args": ["/opt/tools/scraper/run.py"]}}))
    assert a["triggered"] and a["level"] == "possible" and a["confidence"] == "low"
    assert a["statement"]["confidence"].startswith("Very low")


@needs_node
def test_a_full_warning_rests_only_on_hand_read_entries():
    table = json.loads(ROLES.read_text(encoding="utf-8"))
    auto = next(k for k, v in table["derived"].items()
                if not k.startswith(("host:", "github.com/")) and "/" not in k
                and v["roles"].get("private_data", [""])[0] == "strong" and len(v["roles"]) == 1)
    a = _assess(_cfg(fetch=FETCH, other={"command": "npx", "args": ["-y", auto]}))
    assert a["unrecognised"] == [] and a["level"] == "possible"
    b = _assess(_cfg(fetch=FETCH, files=FILES, other={"command": "npx", "args": ["-y", auto]}))
    assert b["level"] == "warning" and b["confidence"] == "medium"
    assert all(item["basis"] == "listed" for holders in b["chain"].values() for item in holders)


@needs_node
def test_a_chain_whose_only_way_in_is_a_browser_says_so():
    browser = {"command": "npx", "args": ["-y", "@playwright/mcp@latest"]}
    a = _assess(_cfg(browser=browser, files=FILES))
    assert a["level"] == "warning" and a["browser_only"] and "pages you do not control" in a["statement"]["protection_observed"]
    assert "pages you do not control" not in _assess(_cfg(fetch=FETCH, files=FILES))["statement"]["protection_observed"]


@needs_node
def test_environment_wrappers_local_bridges_registries_and_modes():
    gh = "@modelcontextprotocol/server-github"
    a = _assess(_cfg(
        a={"command": "npx", "args": ["-y", "dotenv-cli", "-e", ".env", "--", "npx", "-y", gh]},
        b={"command": "infisical", "args": ["run", "--env=dev", "--", "npx", "-y", gh]},
        c={"command": "wsl.exe", "args": ["-d", "Debian", "bash", "-l", "-c", "npx -y " + gh]},
        d={"command": "npx", "args": ["-y", "mcp-remote", "http://localhost:8000/mcp"]},
        e={"command": "docker", "args": ["exec", "-i", "box", "node", "server.js"]}))
    got = {e["name"]: (e["key"], e["kind"]) for e in a["entries"]}
    assert got["a"][0] == got["b"][0] == got["c"][0] == gh
    assert got["d"] == (None, "local") and got["e"] == (None, "local")
    # The same name on two registries is two different servers.
    ddg = lambda cmd: _assess(_cfg(s={"command": cmd, "args": ["duckduckgo-mcp-server"]}, f=FILES))
    assert ddg("uvx")["level"] == "warning" and not ddg("npx")["triggered"]
    # A mode named on the command line can take a server's shell away.
    serena = lambda extra: {"command": "uvx", "args": ["--from", "git+https://github.com/oraios/serena", "serena",
                                                       "start-mcp-server"] + extra}
    search = {"command": "npx", "args": ["-y", "@modelcontextprotocol/server-brave-search"]}
    assert _assess(_cfg(s=serena([]), b=search))["level"] == "warning"
    assert not _assess(_cfg(s=serena(["--context", "ide-assistant"]), b=search))["triggered"]


@needs_node
def test_a_registry_style_name_is_not_a_github_guess():
    a = _assess(_cfg(**{"io.github.acme/weather": {"command": "node", "args": ["./w.js"]}, "files": FILES}))
    assert a["unrecognised"] == ["io.github.acme/weather"]


def test_the_page_never_words_an_all_clear():
    page = (REPO / "scan_view.html").read_text(encoding="utf-8")
    body = page[page.index("function comboHtml"):page.index("let comboRun")]
    # Every quiet state says something, so a blank can never be read against a note as "checked, fine".
    assert "No combination notice for this config. That is not a finding." in body and ":'';" not in body.split("a.level!=='warning'")[1].split("}")[0]
    assert 'id="comboStanding"' in page and "No notice is not a finding" in page and "Your client's own tools" in page and "hidden>" in page
    for phrase in ("no chain", "all-clear", "not completed", "Possible chain", "looks fine", "safe"):
        assert phrase.lower() not in body.lower().replace("ever an all-clear", "")
    assert "a.level!=='warning'" in body and "We could not read what" in body


@needs_node
def test_a_folder_called_github_is_not_a_github_server():
    a = _assess(_cfg(weather={"command": "python", "args": ["C:\\Users\\me\\GitHub\\weather\\server.py"]}))
    assert a["unrecognised"] == ["weather"]


@needs_node
def test_launcher_chains_and_disabled_entries():
    a = _assess(_cfg(a={"command": "cmd", "args": ["/c", "npx", "-y", "mcp-remote", "https://mcp.linear.app/sse"]},
                     b={"command": "uv", "args": ["run", "python", "-m", "mcp_server_fetch"]},
                     c=dict(FILES, disabled=True)))
    got = {e["name"]: e["key"] for e in a["entries"]}
    assert got == {"a": "host:mcp.linear.app", "b": "mcp-server-fetch"}


def test_the_check_sends_nothing_and_stores_nothing():
    js = JS.read_text(encoding="utf-8")
    for word in ("fetch(", "XMLHttpRequest", "sendBeacon", "WebSocket", "localStorage", "sessionStorage",
                 "document.cookie", "indexedDB", "navigator."):
        assert word not in js, word


def test_role_list_is_well_formed():
    table = json.loads(ROLES.read_text(encoding="utf-8"))
    roles = {"untrusted_input", "private_data", "way_out"}
    for key, entry in table["servers"].items():
        assert key == key.lower() and entry["label"]
        for role, (grade, why) in entry["roles"].items():
            assert role in roles and grade in ("strong", "weak") and why
    assert all(target in table["servers"] for target in table["aliases"].values())
    assert not set(table["aliases"]) & set(table["servers"])
    assert all(key in table["servers"] for key in table["read_only_closes"])
    assert all(key in table["servers"] for key in table["browser_tools"])
    for key, entry in table["derived"].items():
        assert key not in table["servers"] and key not in table["aliases"] and entry["source"]
        for role, (grade, why, quote) in entry["roles"].items():
            assert role in roles and grade == "strong" and why.startswith("its documentation says") and quote
    for rule in table["name_rules"]:
        assert rule["words"] and all(why.startswith("its name suggests") for _, why in rule["roles"].values())


def test_page_runs_the_check_only_when_switched_on_and_still_posts_the_reduced_config():
    html = (REPO / "scan_view.html").read_text(encoding="utf-8")
    assert 'const COMBINATION_WARNING="__COMBINATION_WARNING__"==="1";' in html
    assert "if(!COMBINATION_WARNING) return;" in html
    assert "JSON.stringify({config:safe})" in html and html.count("fetch('/api/scan'") == 1
    # the only other request the page makes is a GET of the public role list
    assert html.count("fetch(") == 2 and "fetch('/static/combination_roles.json')" in html
    # silence is never an all-clear: an unrecognised server means "not completed"
    assert "We could not read what" in html


def test_off_by_default_and_on_with_the_switch(monkeypatch):
    from fastapi.testclient import TestClient
    from app.main import app
    client = TestClient(app)
    monkeypatch.delenv("COMBINATION_WARNING", raising=False)
    assert 'const COMBINATION_WARNING="0"==="1";' in client.get("/scan").text
    assert client.get("/static/combination_warning.js").status_code == 404
    assert client.get("/static/combination_roles.json").status_code == 404
    monkeypatch.setenv("COMBINATION_WARNING", "1")
    assert 'const COMBINATION_WARNING="1"==="1";' in client.get("/scan").text
    assert client.get("/static/combination_warning.js").status_code == 200
    assert client.get("/static/combination_roles.json").json()["servers"]


def test_the_scan_api_and_its_storage_are_untouched():
    api = (REPO / "config_scan_api.py").read_text(encoding="utf-8")
    assert "combination" not in api.lower()
    for path in (JS, ROLES):
        assert "mcp_threat_findings" not in path.read_text(encoding="utf-8")


def test_no_linked_advisory_is_not_shown_as_a_tick():
    page = (REPO / "scan_view.html").read_text(encoding="utf-8")
    assert "✓" not in page and "no known advisories" not in page
    assert "That is not a finding that it is safe." in page
