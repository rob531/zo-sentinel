"""A record about a source repository and a fixing commit, carried to the packages it names.

Such a record (OSV "GIT" export) names no package version. The refresh carries it to a package only
when the registry's own record declares the same repository and the record's text spells the exact
package name; every release then reads "may concern this version; not settled", never affected and
never fixed. No test downloads anything."""
import pytest

import version_ratings as VR
from tools.evidence import version_ratings_refresh as R

REPO = "https://github.com/acme/agent-tools"
FIX = "c2ad42e3eb9b27830db41a3e6f51ca7179d9b168"
CVE = {"id": "CVE-2099-0001", "published": "2099-08-27T14:51:20Z", "modified": "2099-12-08T06:45:42Z",
       "summary": "acme MCP servers bind every interface without authentication",
       "details": ("startServer.ts in the http-kit package of agent-tools defaulted its listen address. The "
                   "@acme/server-commands and @acme/server-files entry points pass no middleware. The "
                   "package version stayed at 1.2.4, so the boundary is the commit rather than a release."),
       "affected": [{"ranges": [{"type": "GIT", "repo": REPO,
                                 "events": [{"introduced": "0"}, {"fixed": FIX}]}],
                     "versions": ["v0.1.0", "@acme/server-commands@1.0.1-beta.10"]}]}


def npm_doc(name, repo, versions=("1.2.4", "1.2.5")):
    return {"name": name, "dist-tags": {"latest": versions[-1]},
            "repository": {"type": "git", "url": repo},
            "versions": {v: {} for v in versions},
            "time": {v: f"2099-0{i + 1}-01T00:00:00Z" for i, v in enumerate(versions)}}


@pytest.fixture
def net(monkeypatch):
    docs = {"https://osv-vulnerabilities.storage.googleapis.com/GIT/CVE-2099-0001.json": CVE,
            "https://registry.npmjs.org/http-kit": npm_doc("http-kit", "git+https://github.com/acme/agent-tools.git"),
            "https://registry.npmjs.org/@acme%2Fserver-commands": npm_doc("@acme/server-commands", "git+ssh://git@github.com/Acme/Agent-Tools.git"),
            "https://registry.npmjs.org/@acme%2Fserver-browser": npm_doc("@acme/server-browser", REPO),
            "https://registry.npmjs.org/@acme%2Fhttp-kit": npm_doc("@acme/http-kit", REPO),
            "https://registry.npmjs.org/elsewhere": npm_doc("elsewhere", "https://github.com/other/agent-tools"),
            "https://registry.npmjs.org/norepo": {**npm_doc("norepo", REPO), "repository": None}}
    seen = []

    def fetch(url):
        seen.append(url)
        return docs.get(url)
    monkeypatch.setattr(R, "fetch", fetch)
    docs["seen"] = seen
    return docs


def test_list_line_accepts_the_marked_id_and_still_refuses_a_bad_one():
    assert R.parse_line("npm:http-kit=git:CVE-2099-0001") == ("npm:http-kit", ["git:CVE-2099-0001"])
    assert R.parse_line("npm:http-kit=MAL-2099-1+git:CVE-2099-0001  # why") == ("npm:http-kit", ["MAL-2099-1", "git:CVE-2099-0001"])
    for bad in ("npm:http-kit=git:", "npm:http-kit=git:no", "npm:http-kit=svn:CVE-2099-0001", "npm:http-kit=git:CVE 1"):
        with pytest.raises(ValueError):
            R.parse_line(bad)


@pytest.mark.parametrize("key", ["npm:http-kit", "npm:@acme/server-commands"])
def test_every_release_reads_not_settled_and_cites_the_record(net, key):
    record = R.build(key, ["git:CVE-2099-0001"], found=[], checked="2099-12-31")
    assert VR.sound(record) and record["current"] == "1.2.5"
    assert [v["version"] for v in record["versions"]] == ["1.2.5", "1.2.4"]
    for v in record["versions"]:
        assert v["standing"] == VR.UNCLEAR and v["reason"] == "cannot_tell"
        assert v["advisories"] == [{"id": "CVE-2099-0001", "kind": "vulnerability", "published": "2099-08-27"}]
        # not settled means no rating for that release, whatever the listing's own rating is
        assert VR.version_tier(v["standing"], "LOW") is None and VR.version_tier(v["standing"], "CRITICAL") is None


def test_what_is_carried_over_keeps_only_the_commit_range(net):
    adv = R.source_range_advisory("npm", "http-kit", "CVE-2099-0001")
    assert adv["affected"] == [{"package": {"ecosystem": "npm", "name": "http-kit"},
                                "ranges": [{"type": "GIT", "repo": REPO,
                                            "events": [{"introduced": "0"}, {"fixed": FIX}]}]}]
    assert "details" not in adv and "versions" not in adv["affected"][0]


@pytest.mark.parametrize("package, why", [
    ("@acme/server-browser", "does not name this package in its text"),      # same repository, not named
    ("@acme/http-kit", "does not name this package in its text"),            # the text means the unscoped name
    ("elsewhere", "gives no commit range for the repository this package declares"),
    ("norepo", "declares no source repository"),
])
def test_a_package_the_record_does_not_reach_is_left_out(net, package, why):
    with pytest.raises(R.Skip) as e:
        R.build(f"npm:{package}", ["git:CVE-2099-0001"], found=[], checked="2099-12-31")
    assert why in str(e.value)


def test_a_record_that_is_missing_or_answers_to_another_id_stops_the_package(net):
    with pytest.raises(R.Skip, match="not in the OSV source-repository export"):
        R.source_range_advisory("npm", "http-kit", "CVE-2099-9999")
    net["https://osv-vulnerabilities.storage.googleapis.com/GIT/CVE-2099-0002.json"] = CVE
    with pytest.raises(R.Skip, match="carries another id"):
        R.source_range_advisory("npm", "http-kit", "CVE-2099-0002")


def test_a_pypi_package_is_matched_by_the_repository_its_own_page_declares(net):
    page = {"info": {"home_page": "", "project_urls": {"Documentation": "https://example.org/docs",
                                                       "Repository": "https://github.com/acme/agent-tools"}}}
    net["https://pypi.org/pypi/http-kit/json"] = page
    adv = R.source_range_advisory("pypi", "http-kit", "CVE-2099-0001")
    assert adv["affected"][0]["package"] == {"ecosystem": "PyPI", "name": "http-kit"}
    net["https://pypi.org/pypi/http-kit/json"] = {"info": {"home_page": "https://github.com/other/agent-tools", "project_urls": None}}
    with pytest.raises(R.Skip, match="gives no commit range for the repository this package declares"):
        R.source_range_advisory("pypi", "http-kit", "CVE-2099-0001")
    net["https://pypi.org/pypi/http-kit/json"] = None
    with pytest.raises(R.Skip, match="declares no source repository"):
        R.source_range_advisory("pypi", "http-kit", "CVE-2099-0001")


def test_a_run_without_the_scan_reads_the_held_id_once_by_its_source_record(net):
    first = R.build("npm:http-kit", ["git:CVE-2099-0001"], found=[], checked="2099-12-31")
    packages, skipped = R.refresh({"npm:http-kit": ["git:CVE-2099-0001"]}, {"npm:http-kit": first},
                                  checked="2100-01-01", found=None)
    assert skipped == {} and packages["npm:http-kit"]["versions"] == first["versions"]
    assert not any("/npm/CVE-2099-0001.json" in u for u in net["seen"])


def test_the_checked_in_list_and_data_agree_on_the_three_packages():
    import json
    want = R.wanted(R.COMPROMISED, R.PACKAGES)
    data = json.loads(R.OUT.read_text(encoding="utf-8"))["packages"]
    for key in ("npm:@agent-infra/mcp-server-commands", "npm:@agent-infra/mcp-server-filesystem", "npm:mcp-http-server"):
        assert want[key] == ["git:CVE-2026-81735"] and VR.sound(data[key])
        assert {v["standing"] for v in data[key]["versions"]} == {VR.UNCLEAR}
        assert {r["id"] for v in data[key]["versions"] for r in v["advisories"]} == {"CVE-2026-81735"}
    assert "npm:@agent-infra/mcp-server-browser" not in data and "npm:@agent-infra/mcp-http-server" not in data
