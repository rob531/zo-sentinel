"""The advisory reader: public records that name register packages, found without a forwarded report.

Report-only. No test downloads anything: the export is a small zip in memory."""
import io
import json
import zipfile

import pytest

from tools.evidence import advisory_reader as A

R = A.R        # the reader's own copy of the refresh module: the one whose download and fetch it calls

SID1, SID2, SID3 = "a" * 32, "b" * 16, "c" * 32
NEW_VULN = {"id": "GHSA-f897-62hf-6gxq", "aliases": ["CVE-2099-160880"], "published": "2099-12-28T00:00:00Z",
            "modified": "2099-12-29T00:00:00Z", "summary": "no limit on request size",
            "database_specific": {"severity": "HIGH"},
            "affected": [{"package": {"ecosystem": "npm", "name": "@proto/sdk"},
                          "ranges": [{"type": "SEMVER", "events": [{"introduced": "1.10.0"}, {"fixed": "1.30.1"}]}]},
                         {"package": {"ecosystem": "npm", "name": "not-listed"}}]}
NEW_MAL = {"id": "MAL-2099-1", "published": "2099-12-30T00:00:00Z", "modified": "2099-12-30T00:00:00Z",
           "summary": "Malicious code in bad-mcp (npm)",
           "affected": [{"package": {"ecosystem": "npm", "name": "bad-mcp"}, "versions": ["1.0.1"]}]}
OLD_VULN = {"id": "GHSA-2222-3333-4444", "published": "2099-01-01T00:00:00Z", "modified": "2099-01-02T00:00:00Z",
            "affected": [{"package": {"ecosystem": "npm", "name": "@proto/sdk"}}]}
GONE = {**NEW_MAL, "id": "MAL-2099-2", "withdrawn": "2099-12-31T00:00:00Z"}
PY = {"id": "PYSEC-2099-7", "published": "2099-12-30T00:00:00Z", "modified": "2099-12-30T00:00:00Z",
      "affected": [{"package": {"ecosystem": "PyPI", "name": "Memory_Service"}}]}
SOURCE = {"id": "CVE-2099-0001", "published": "2099-08-27T00:00:00Z", "modified": "2099-12-08T00:00:00Z",
          "summary": "servers bind every interface", "details": "The http-kit package and @acme/server-commands.",
          "affected": [{"ranges": [{"type": "GIT", "repo": "https://github.com/acme/agent-tools",
                                    "events": [{"introduced": "0"}, {"fixed": "c" * 40}]}]}]}


def crosswalk():
    return {"npm": {"@proto/sdk": [SID1], "bad-mcp": [SID2, SID3], "http-kit": [SID1], "@acme/server-commands": [SID2],
                    "@acme/server-browser": [SID3]},
            "pypi": {"memory-service": [SID3]}, "left_out": 0}


def zipped(*docs, extra=None):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for d in docs:
            z.writestr(f"{d['id']}.json", json.dumps(d))
        for name, raw in (extra or {}).items():
            z.writestr(name, raw)
    return buf.getvalue()


@pytest.fixture
def net(monkeypatch, tmp_path):
    state = {"npm": zipped(NEW_VULN, NEW_MAL, OLD_VULN, GONE), "PyPI": zipped(PY), "pages": {}, "seen": []}
    state["pages"]["https://osv-vulnerabilities.storage.googleapis.com/GIT/CVE-2099-0001.json"] = SOURCE
    for name in ("http-kit", "@acme%2Fserver-commands", "@acme%2Fserver-browser"):
        state["pages"]["https://registry.npmjs.org/" + name] = {"repository": {"url": "git+https://github.com/acme/agent-tools.git"}}

    def download(url, dest):
        eco = {"/npm/all.zip": "npm", "/PyPI/all.zip": "PyPI"}[url.split("googleapis.com", 1)[1]]
        if isinstance(state[eco], Exception):
            raise state[eco]
        dest.write_bytes(state[eco])

    def fetch(url):
        state["seen"].append(url)
        return state["pages"].get(url)
    monkeypatch.setattr(R, "download", download)
    monkeypatch.setattr(R, "fetch", fetch)
    return state


def by(report, key):
    return [h for h in report["hits"] if h["package"] == key]


def test_recent_records_that_name_register_packages_are_found_and_old_ones_are_not(net):
    rep = A.run(crosswalk(), "2099-12-20", listed=set())
    assert rep["complete"] and rep["export_failed"] == {}
    assert [(h["id"], h["package"]) for h in rep["hits"]] == [
        ("MAL-2099-1", "npm:bad-mcp"), ("MAL-2099-2", "npm:bad-mcp"),
        ("GHSA-f897-62hf-6gxq", "npm:@proto/sdk"), ("PYSEC-2099-7", "pypi:memory-service")]
    sdk = by(rep, "npm:@proto/sdk")[0]
    assert sdk["kind"] == "vulnerability" and sdk["severity"] == "HIGH" and sdk["server_ids"] == [SID1]
    assert by(rep, "npm:bad-mcp")[0]["kind"] == "compromise_report" and by(rep, "npm:bad-mcp")[0]["server_ids"] == [SID2, SID3]
    # a withdrawn record is shown and never proposed; a package outside the register is not a hit
    assert rep["proposed_lines"] == ["npm:@proto/sdk=GHSA-f897-62hf-6gxq", "npm:bad-mcp=MAL-2099-1",
                                     "pypi:memory-service=PYSEC-2099-7"]
    assert all(R.parse_line(l) for l in rep["proposed_lines"])
    assert "changes a rating" in rep["rating_note"]


def test_a_package_already_in_the_versions_list_is_reported_and_not_proposed_again(net):
    rep = A.run(crosswalk(), "2099-12-20", listed={"npm:@proto/sdk"})
    assert by(rep, "npm:@proto/sdk")[0]["already_in_versions_list"] is True
    assert not any(l.startswith("npm:@proto/sdk=") for l in rep["proposed_lines"])


def test_an_id_asked_for_is_looked_up_even_when_old_and_a_miss_is_said_out_loud(net):
    ids = A.ids_in("top=ghsa-2222-3333-4444 | note=x CVE-2099-160880, CVE-2099-0001 and CVE-2099-9999; cve-2099-9999 again")
    assert ids == ["GHSA-2222-3333-4444", "CVE-2099-160880", "CVE-2099-0001", "CVE-2099-9999"]
    rep = A.run(crosswalk(), "2099-12-20", ids, listed=set())
    old = [h for h in rep["hits"] if h["id"] == "GHSA-2222-3333-4444"]
    assert len(old) == 1 and old[0]["found_by"] == "asked_by_id"
    assert rep["asked_ids_not_in_the_export"] == ["CVE-2099-9999"]
    # found through its alias in the npm export, so it is not looked for among source records
    assert not any("GIT/CVE-2099-160880" in u for u in net["seen"])


def test_a_source_repository_record_is_shown_for_the_packages_it_reaches_and_never_proposed(net):
    rep = A.run(crosswalk(), "2099-12-20", ["CVE-2099-0001"], listed=set())
    src = [h for h in rep["hits"] if h.get("source_record")]
    assert sorted(h["package"] for h in src) == ["npm:@acme/server-commands", "npm:http-kit"]   # not server-browser
    assert all(h["found_by"] == "source_repository_record" for h in src)
    assert not any("CVE-2099-0001" in l for l in rep["proposed_lines"])
    assert "not proposed" in A.for_the_judge(rep)
    net["pages"]["https://registry.npmjs.org/http-kit"] = {"repository": {"url": "https://github.com/other/x"}}
    net["pages"]["https://registry.npmjs.org/@acme%2Fserver-commands"] = None
    rep = A.run(crosswalk(), "2099-12-20", ["CVE-2099-0001"], listed=set())
    assert rep["asked_ids_naming_no_register_package"] == [{"id": "CVE-2099-0001", "summary": "servers bind every interface"}]


def test_an_export_that_cannot_be_read_makes_the_run_incomplete_not_quiet(net):
    net["PyPI"] = OSError("down")
    rep = A.run(crosswalk(), "2099-12-20", listed=set())
    assert rep["complete"] is False and rep["export_failed"] == {"pypi": "OSError"}
    assert "Incomplete run" in A.for_the_judge(rep) and by(rep, "npm:bad-mcp")
    net["npm"] = zipped(NEW_MAL, extra={"broken.json": b"{not json"})
    net["PyPI"] = zipped(PY)
    rep = A.run(crosswalk(), "2099-12-20", listed=set())
    assert rep["complete"] is True          # an old-looking broken member is not parsed at all
    net["npm"] = zipped(NEW_MAL, extra={"broken.json": b'{"modified": "2099-12-30", not json'})
    rep = A.run(crosswalk(), "2099-12-20", listed=set())
    assert rep["export_failed"] == {"npm": "JSONDecodeError"} and not by(rep, "npm:bad-mcp")


def test_more_proposals_than_the_limit_are_held_back(net, monkeypatch):
    monkeypatch.setattr(A, "MAX_PROPOSED", 2)
    rep = A.run(crosswalk(), "2099-12-20", listed=set())
    assert len(rep["proposed_lines"]) == 2 and rep["proposed_lines_held_back"] == ["pypi:memory-service=PYSEC-2099-7"]
    assert "held back" in A.for_the_judge(rep)


def test_crosswalk_reads_both_shapes_and_leaves_out_bad_rows(tmp_path):
    j = tmp_path / "c.jsonl"
    j.write_text("\n".join(json.dumps(r) for r in [
        {"server_id": SID1, "ecosystem": "npm", "package": "@Proto/SDK"},
        {"server_id": SID2, "ecosystem": "PyPI", "package": "Memory_Service"},
        {"server_id": SID3, "ecosystem": "PyPI", "package": "memory.service"},
        {"server_id": SID3, "ecosystem": "cargo", "package": "x"},
        {"server_id": "not an id", "ecosystem": "npm", "package": "y"},
        {"server_id": SID1, "ecosystem": "npm", "package": "bad name!"}]), encoding="utf-8")
    c = A.read_crosswalk(j)
    assert c["npm"] == {"@proto/sdk": [SID1]} and c["pypi"] == {"memory-service": [SID2, SID3]} and c["left_out"] == 3
    t = tmp_path / "c.tsv"
    t.write_text(f"server_id\tpackage\tecosystem\n{SID1}\tleft-pad\tnpm\n", encoding="utf-8")
    assert A.read_crosswalk(t)["npm"] == {"left-pad": [SID1]}


def test_main_off_writes_nothing_and_on_writes_three_files_outside_the_checkout(net, tmp_path, monkeypatch, capsys):
    cw = tmp_path / "c.jsonl"
    cw.write_text(json.dumps({"server_id": SID2, "ecosystem": "npm", "package": "bad-mcp"}) + "\n", encoding="utf-8")
    out = tmp_path / "out"
    switch = tmp_path / "switch.txt"
    monkeypatch.setattr(A, "SWITCH_FILE", switch)
    for text in ("# off\n0\n", "", "1\n1\n", "yes\n"):
        switch.write_text(text, encoding="utf-8")
        assert A.main(["--crosswalk", str(cw), "--out", str(out)]) == 0 and not out.exists()
    switch.unlink()
    assert A.main(["--crosswalk", str(cw), "--out", str(out)]) == 0 and not out.exists()
    switch.write_text("# on\n1\n", encoding="utf-8")
    assert A.main(["--crosswalk", str(cw), "--out", str(R.ROOT / "x")]) == 2 and not (R.ROOT / "x").exists()
    assert A.main(["--crosswalk", str(cw), "--out", str(out), "--since-days", "400"]) == 0
    assert sorted(p.name for p in out.iterdir()) == ["for_the_judge.md", "proposed_lines.txt", "report.json"]
    assert json.loads((out / "report.json").read_text())["schema"] == A.SCHEMA
    assert (out / "proposed_lines.txt").read_text() == "npm:bad-mcp=MAL-2099-1\n"


def test_the_checked_in_switch_is_on_and_the_tool_edits_nothing_in_the_checkout():
    assert A.switched_on() is True
    src = (R.ROOT / "tools" / "evidence" / "advisory_reader.py").read_text(encoding="utf-8")
    assert "R.PACKAGES.write" not in src and "R.OUT" not in src and "psycopg" not in src and "duckdb" not in src


def test_an_asked_id_in_a_package_export_that_names_no_register_package_is_still_listed(net):
    elsewhere = {"id": "MAL-2099-9", "published": "2099-01-01T00:00:00Z", "modified": "2099-01-02T00:00:00Z",
                 "affected": [{"package": {"ecosystem": "npm", "name": "not-ours"}, "versions": ["0.0.1"]}]}
    net["npm"] = zipped(NEW_VULN, NEW_MAL, OLD_VULN, GONE, elsewhere)
    rep = A.run(crosswalk(), "2099-12-20", ["MAL-2099-9", "MAL-2099-1", "CVE-2099-9999"], listed=set())
    assert rep["asked_ids_in_a_package_export_naming_no_register_package"] == [
        {"id": "MAL-2099-9", "packages": ["npm:not-ours"]}]
    assert rep["asked_ids_not_in_the_export"] == ["CVE-2099-9999"]
    assert not any(h["id"] == "MAL-2099-9" for h in rep["hits"]) and not any("not-ours" in l for l in rep["proposed_lines"])
    note = A.for_the_judge(rep)
    assert "MAL-2099-9: names `npm:not-ours`" in note
    # every asked id is in exactly one place: a hit, or one of the three lists
    placed = ({h["id"] for h in rep["hits"]} | set(rep["asked_ids_not_in_the_export"])
              | {r["id"] for r in rep["asked_ids_in_a_package_export_naming_no_register_package"]}
              | {r["id"] for r in rep["asked_ids_naming_no_register_package"]})
    assert set(rep["asked_ids"]) <= placed


def test_a_package_the_register_has_just_learned_gets_its_old_records_reported_once(net):
    quiet = A.run(crosswalk(), "2099-12-20", listed=set())
    assert not any(h["id"] == "GHSA-2222-3333-4444" for h in quiet["hits"])
    rep = A.run(crosswalk(), "2099-12-20", listed=set(), first_seen={"npm": {"@proto/sdk", "not-in-register"}, "pypi": set()})
    old = [h for h in rep["hits"] if h["id"] == "GHSA-2222-3333-4444"]
    assert len(old) == 1 and old[0]["found_by"] == "package_first_seen" and old[0]["package"] == "npm:@proto/sdk"
    assert "npm:@proto/sdk=GHSA-2222-3333-4444+GHSA-f897-62hf-6gxq" in rep["proposed_lines"] or \
           "npm:@proto/sdk=GHSA-f897-62hf-6gxq+GHSA-2222-3333-4444" in rep["proposed_lines"]
    # recent records keep their own label
    assert by(rep, "npm:bad-mcp")[0]["found_by"] == "changed_recently"
