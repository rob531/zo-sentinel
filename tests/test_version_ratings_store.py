"""version_ratings store and refresh tool: file-backed, switch-gated, and never a partial record over a good one."""
import io
import json
import zipfile
from pathlib import Path
from urllib.parse import urlsplit

import pytest

import version_ratings as VR
from app import version_ratings_store as S
from tools.evidence import version_ratings_refresh as R

URL = "https://www.npmjs.com/package/@acme/mcp"
ADV = {"id": "MAL-2026-0001", "published": "2026-03-02T10:00:00Z",
       "affected": [{"package": {"name": "@acme/mcp", "ecosystem": "npm"}, "versions": ["1.2.0"]}]}
PY_ADV = {"id": "MAL-2026-0002", "published": "2026-04-01T00:00:00Z",
          "affected": [{"package": {"name": "Acme_MCP", "ecosystem": "PyPI"}, "versions": ["0.3.0"]}]}
HOLDER = {"description": "security holding package", "_npmUser": {"name": "npm"}}
NPM = {"dist-tags": {"latest": "1.3.0"},
       "versions": {"1.0.0": {}, "1.1.0": {}, "1.3.0": {}},
       "time": {"created": "2026-01-01T00:00:00Z", "modified": "2026-03-03T00:00:00Z",
                "1.0.0": "2026-01-01T00:00:00Z", "1.1.0": "2026-02-01T00:00:00Z",
                "1.2.0": "2026-03-01T00:00:00Z", "1.3.0": "2026-03-03T00:00:00Z"}}
PYPI = {"info": {"version": "0.4.0"},
        "releases": {"0.2.0": [{"upload_time": "2026-02-02T01:00:00"}, {"upload_time": "2026-02-01T23:00:00"}],
                     "0.3.0": [{"upload_time": "2026-03-01T00:00:00", "yanked": True}],
                     "0.3.1": [],
                     "0.4.0": [{"upload_time": "2026-04-02T00:00:00"}]}}


def fake_fetch(docs, seen=None):
    """A fetch that answers by exact host and path, records every URL, and 404s the rest."""
    def fetch(url):
        u = urlsplit(url)
        assert u.scheme == "https"
        assert u.hostname in ("registry.npmjs.org", "pypi.org", "osv-vulnerabilities.storage.googleapis.com")
        if seen is not None:
            seen.append(url)
        doc = docs.get((u.hostname, u.path))
        if isinstance(doc, Exception):
            raise doc
        return doc
    return fetch


DOCS = {("registry.npmjs.org", "/@acme%2Fmcp"): NPM,
        ("osv-vulnerabilities.storage.googleapis.com", "/npm/MAL-2026-0001.json"): ADV,
        ("pypi.org", "/pypi/acme-mcp/json"): PYPI,
        ("osv-vulnerabilities.storage.googleapis.com", "/PyPI/MAL-2026-0002.json"): PY_ADV}


GHSA = {"id": "GHSA-aaaa-bbbb-cccc", "aliases": ["CVE-2026-0001"], "published": "2026-02-10T00:00:00Z",
        "affected": [{"package": {"name": "@acme/mcp", "ecosystem": "npm"},
                      "ranges": [{"type": "SEMVER", "events": [{"introduced": "0"}, {"fixed": "1.1.0"}]}]}]}
OTHER = {"id": "MAL-2026-0777", "published": "2026-02-10T00:00:00Z",
         "affected": [{"package": {"name": "@acme/mcp-extra", "ecosystem": "npm"}, "versions": ["1.0.0"]}]}
EXPORT_HOST = "osv-vulnerabilities.storage.googleapis.com"


def zipped(*docs, extra=None):
    """An OSV all.zip in memory: one <id>.json member per record."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for doc in docs:
            z.writestr(f"{doc['id']}.json", json.dumps(doc))
        for name, raw in (extra or {}).items():
            z.writestr(name, raw)
    buf.seek(0)
    return buf


@pytest.fixture(autouse=True)
def export(monkeypatch):
    """No test downloads anything: the export is a small zip in memory, served by exact host and path.

    Returns {"npm": [records], "PyPI": [records], "calls": [...], "folders": [...]}; put an
    Exception under an ecosystem to make its download fail."""
    state = {"npm": [ADV], "PyPI": [PY_ADV], "calls": [], "folders": []}
    repo = Path(R.ROOT).resolve()

    def download(url, dest):
        u = urlsplit(url)
        assert u.scheme == "https" and u.hostname == EXPORT_HOST
        eco = {"/npm/all.zip": "npm", "/PyPI/all.zip": "PyPI"}[u.path]
        dest = Path(dest).resolve()
        assert repo != dest and repo not in dest.parents, "the download must land outside the checkout"
        state["calls"].append(eco)
        state["folders"].append(dest.parent)
        if isinstance(state[eco], Exception):
            raise state[eco]
        dest.write_bytes(zipped(*state[eco]).getvalue())

    monkeypatch.setattr(R, "download", download)
    return state


@pytest.fixture
def net(monkeypatch):
    docs, seen = dict(DOCS), []
    monkeypatch.setattr(R, "fetch", fake_fetch(docs, seen))
    docs["seen"] = seen
    return docs


@pytest.fixture
def data(tmp_path, monkeypatch):
    """Point the store at a file in tmp_path; returns a writer."""
    path = tmp_path / "version_ratings.json"
    monkeypatch.setattr(S, "DATA", path)
    S.reset()

    def put(packages, schema=S.SCHEMA, checked="2026-12-24"):
        path.write_text(R.render(packages, checked).replace(R.SCHEMA, schema), encoding="utf-8")
        S.reset()
    yield put
    S.reset()


@pytest.fixture
def on(monkeypatch):
    monkeypatch.setenv(VR.ENV_SWITCH, "1")


def by_version(record):
    return {v["version"]: v for v in record["versions"]}


# ------------------------------------------------------------------------------------------ tool
def test_npm_history_keeps_removed_versions_and_their_dates(net):
    h = R.npm_history("@acme/mcp")
    rel = {r["version"]: r for r in h["releases"]}
    assert h["current"] == "1.3.0" and h["registry_removed"] is False
    assert set(rel) == {"1.0.0", "1.1.0", "1.2.0", "1.3.0"}
    assert rel["1.2.0"] == {"version": "1.2.0", "published": "2026-03-01", "installable": False}
    assert rel["1.3.0"]["installable"] is True


def test_npm_holding_releases_are_not_releases_of_the_package(net):
    net[("registry.npmjs.org", "/@acme%2Fmcp")] = {
        "dist-tags": {"latest": "0.0.1-security"}, "versions": {"0.0.1-security": HOLDER},
        "time": {"1.2.0": "2026-03-01T00:00:00Z", "0.0.0-stage": "2026-03-04T00:00:00Z",
                 "0.0.1-security": "2026-03-05T00:00:00Z"}}
    h = R.npm_history("@acme/mcp")
    assert h["current"] is None and h["registry_removed"] is True
    assert h["releases"] == [{"version": "1.2.0", "published": "2026-03-01", "installable": False}]


def test_npm_package_unpublished_in_full_has_no_current_release(net):
    net[("registry.npmjs.org", "/@acme%2Fmcp")] = {
        "time": {"created": "2026-01-01T00:00:00Z", "1.2.0": "2026-03-01T00:00:00Z",
                 "unpublished": {"time": "2026-03-09T00:00:00Z", "versions": ["1.2.0"]}}}
    h = R.npm_history("@acme/mcp")
    assert h == {"current": None, "registry_removed": False,
                 "releases": [{"version": "1.2.0", "published": "2026-03-01", "installable": False}]}


def test_pypi_history_yanked_installs_and_fileless_does_not(net):
    h = R.pypi_history("acme-mcp")
    rel = {r["version"]: r for r in h["releases"]}
    assert h["current"] == "0.4.0" and h["registry_removed"] is False
    assert rel["0.2.0"]["published"] == "2026-02-01"                  # the first file uploaded
    assert rel["0.3.0"]["installable"] is True                        # yanked still installs when pinned
    assert rel["0.3.1"] == {"version": "0.3.1", "published": None, "installable": False}


def test_build_gives_a_sound_record_with_each_standing(net):
    rec = R.build("npm:@acme/mcp", ["MAL-2026-0001"])
    assert VR.sound(rec) and rec["current"] == "1.3.0"
    v = by_version(rec)
    assert v["1.2.0"]["standing"] == "reported_compromised" and v["1.2.0"]["installable"] is False
    assert v["1.2.0"]["advisories"] == [{"id": "MAL-2026-0001", "kind": "malicious", "published": "2026-03-02"}]
    assert v["1.3.0"]["standing"] == "no_report" and v["1.3.0"]["advisories"] == []
    assert [e["version"] for e in rec["versions"]] == ["1.3.0", "1.2.0", "1.1.0", "1.0.0"]


def test_build_reads_pypi_by_its_normalised_name(net):
    rec = R.build("pypi:acme-mcp", ["MAL-2026-0002"])
    assert VR.sound(rec)
    assert by_version(rec)["0.3.0"]["standing"] == "reported_compromised"
    assert by_version(rec)["0.4.0"]["standing"] == "no_report"


@pytest.mark.parametrize("break_it,why", [
    (lambda d: d.pop(("osv-vulnerabilities.storage.googleapis.com", "/npm/MAL-2026-0001.json")), "not in the OSV"),
    (lambda d: d.pop(("registry.npmjs.org", "/@acme%2Fmcp")), "no record"),
    (lambda d: d.update({("registry.npmjs.org", "/@acme%2Fmcp"): OSError("down")}), "fetch failed"),
    (lambda d: d.update({("registry.npmjs.org", "/@acme%2Fmcp"): {"time": {}, "versions": {}}}), "no release"),
])
def test_a_package_that_cannot_be_read_in_full_is_skipped_with_a_reason(net, break_it, why):
    break_it(net)
    with pytest.raises(R.Skip, match=why):
        R.build("npm:@acme/mcp", ["MAL-2026-0001"])


def test_build_needs_an_advisory_id_and_asks_nothing_without_one(net):
    with pytest.raises(R.Skip, match="no advisory id"):
        R.build("npm:@acme/mcp", [])
    assert net["seen"] == []


def test_a_failed_package_keeps_its_previous_entry_and_never_gets_a_partial_one(net):
    good = R.build("npm:@acme/mcp", ["MAL-2026-0001"])
    net[("registry.npmjs.org", "/@acme%2Fmcp")] = OSError("down")
    want = {"npm:@acme/mcp": ["MAL-2026-0001"], "pypi:acme-mcp": ["MAL-2026-0002"]}
    packages, skipped = R.refresh(want, {"npm:@acme/mcp": good})
    assert packages["npm:@acme/mcp"] == good and list(skipped) == ["npm:@acme/mcp"]
    assert VR.sound(packages["pypi:acme-mcp"])
    packages, skipped = R.refresh(want, {"npm:@acme/mcp": {"current": "1.0.0"}})    # an unsound old entry
    assert "npm:@acme/mcp" not in packages and "npm:@acme/mcp" in skipped


@pytest.mark.parametrize("line,want", [
    ("npm:@Acme/MCP=MAL-2026-0001+MAL-2026-0003@abc123,def456", ("npm:@acme/mcp", ["MAL-2026-0001", "MAL-2026-0003"])),
    ("pypi:Acme_MCP=MAL-2026-0002", ("pypi:acme-mcp", ["MAL-2026-0002"])),
    ("npm:plain=GHSA-aaaa-bbbb-cccc,MAL-2026-0009  # note", ("npm:plain", ["GHSA-aaaa-bbbb-cccc", "MAL-2026-0009"])),
    ("npm:no-ids", ("npm:no-ids", [])),
    ("   # only a comment", None), ("", None),
])
def test_parse_line(line, want):
    assert R.parse_line(line) == want


@pytest.mark.parametrize("line", ["cargo:thing=MAL-2026-0001", "npm:bad name=MAL-2026-0001", "npm:ok=../x"])
def test_parse_line_refuses_what_it_cannot_read(line):
    with pytest.raises(ValueError):
        R.parse_line(line)


def test_wanted_merges_both_inputs_without_repeating_an_id(tmp_path):
    comp = tmp_path / "c.json"
    comp.write_text(json.dumps({"packages": {"npm:@acme/mcp": {
        "advisory": "MAL-2026-0001", "other_advisories": ["GHSA-aaaa-bbbb-cccc"]}}}))
    more = tmp_path / "more.txt"
    more.write_text("npm:@acme/mcp=MAL-2026-0001+MAL-2026-0005@srv\npypi:Acme.MCP=MAL-2026-0002\n")
    assert R.wanted(comp, more) == {
        "npm:@acme/mcp": ["MAL-2026-0001", "GHSA-aaaa-bbbb-cccc", "MAL-2026-0005"],
        "pypi:acme-mcp": ["MAL-2026-0002"]}
    third = tmp_path / "third.txt"
    third.write_text("npm:third=MAL-2026-0009\n")
    assert list(R.wanted(comp, None, more, third)) == ["npm:@acme/mcp", "pypi:acme-mcp", "npm:third"]


def run(tmp_path, *extra):
    comp = tmp_path / "c.json"
    comp.write_text(json.dumps({"packages": {
        "npm:@acme/mcp": {"advisory": "MAL-2026-0001", "other_advisories": []},
        "pypi:acme-mcp": {"advisory": "MAL-2026-0002", "other_advisories": []}}}))
    out = tmp_path / "out.json"
    args = ["--compromised", str(comp), "--out", str(out), *extra]
    if "--list" not in extra:
        args += ["--list", str(tmp_path / "no-list.txt")]
    return out, R.main(args)


def test_dry_run_writes_nothing_and_write_is_deterministic(net, tmp_path, capsys):
    out, code = run(tmp_path)
    assert code == 0 and not out.exists()
    assert "dry run" in capsys.readouterr().out
    out, code = run(tmp_path, "--write")
    first = out.read_text()
    assert code == 0 and first.endswith("}\n") and first.startswith('{\n "checked"')
    doc = json.loads(first)
    assert doc["schema"] == "version_ratings/1" and sorted(doc["packages"]) == ["npm:@acme/mcp", "pypi:acme-mcp"]
    assert all(VR.sound(r) for r in doc["packages"].values())
    run(tmp_path, "--write")
    assert out.read_text() == first
    assert not list(tmp_path.glob("*.tmp"))


def test_a_run_where_a_package_fails_keeps_the_old_entry_in_the_file_and_exits_1(net, tmp_path, capsys):
    out, _ = run(tmp_path, "--write")
    before = json.loads(out.read_text())["packages"]["npm:@acme/mcp"]
    net[("registry.npmjs.org", "/@acme%2Fmcp")] = OSError("down")
    out, code = run(tmp_path, "--write")
    assert code == 1
    assert json.loads(out.read_text())["packages"]["npm:@acme/mcp"] == before
    assert "SKIPPED npm:@acme/mcp: fetch failed: OSError (previous entry kept)" in capsys.readouterr().out


def test_a_run_where_every_package_is_skipped_writes_nothing_and_exits_1(net, tmp_path, capsys, monkeypatch):
    out, _ = run(tmp_path, "--write")
    before = out.read_text()
    for key in list(net):
        if key != "seen":
            net[key] = OSError("down")
    monkeypatch.setattr(R, "write", lambda *a: pytest.fail("nothing may be written"))
    _, code = run(tmp_path, "--write")                            # every previous entry could be kept
    assert code == 1 and out.read_text() == before
    assert "no package could be read" in capsys.readouterr().out
    out.write_text(before.replace(R.SCHEMA, "other/9"))           # no previous entry can be read back
    kept = out.read_text()
    _, code = run(tmp_path, "--write")
    assert code == 1 and out.read_text() == kept


def test_summary_calls_out_a_current_release_that_is_reported_or_unclear(net, capsys):
    net[("registry.npmjs.org", "/@acme%2Fmcp")] = {**NPM, "dist-tags": {"latest": "1.2.0"},
                                                    "versions": {**NPM["versions"], "1.2.0": {}}}
    packages, skipped = R.refresh({"npm:@acme/mcp": ["MAL-2026-0001"]}, {})
    s = R.summary(packages, skipped, {"npm:gone": {}})
    assert s["watch"] == [{"key": "npm:@acme/mcp", "version": "1.2.0", "standing": "reported_compromised",
                           "reason": None}]
    assert s["totals"] == {"reported_compromised": 1, "reported_vulnerable": 0, "unclear": 0, "no_report": 3}
    assert s["dropped"] == ["npm:gone"] and s["rows"][0]["state"] == "new"
    assert s["notes"] == {}
    R.print_summary(s, 123)
    out = capsys.readouterr().out
    assert "LOOK    npm:@acme/mcp: the current release 1.2.0 reads reported_compromised" in out
    assert "DROPPED npm:gone" in out


def test_requests_carry_no_personal_detail():
    assert set(R.VSR.UA) == {"User-Agent"} and "@" not in R.VSR.UA["User-Agent"]


# ------------------------------------------------------------------------------ dates per package
def test_each_record_is_dated_only_when_it_was_read_again(net, tmp_path, monkeypatch):
    class Day(R.dt.datetime):
        today = "2026-12-01"

        @classmethod
        def now(cls, tz=None):
            return cls.fromisoformat(cls.today + "T12:00:00+00:00")
    monkeypatch.setattr(R.dt, "datetime", Day)
    out, code = run(tmp_path, "--write")
    doc = json.loads(out.read_text())
    assert code == 0 and doc["checked"] == "2026-12-01"
    assert {k: r["checked"] for k, r in doc["packages"].items()} == {
        "npm:@acme/mcp": "2026-12-01", "pypi:acme-mcp": "2026-12-01"}
    Day.today = "2026-12-09"
    net[("registry.npmjs.org", "/@acme%2Fmcp")] = OSError("down")
    out, code = run(tmp_path, "--write")
    later = json.loads(out.read_text())
    assert code == 1 and later["checked"] == "2026-12-09"                    # the day of the run
    assert later["packages"]["npm:@acme/mcp"] == doc["packages"]["npm:@acme/mcp"]     # kept, old date
    assert later["packages"]["npm:@acme/mcp"]["checked"] == "2026-12-01"
    assert later["packages"]["pypi:acme-mcp"]["checked"] == "2026-12-09"     # read again
    assert all(VR.sound(r) for r in later["packages"].values())


def test_a_new_day_alone_is_not_reported_as_a_change(net):
    old, _ = R.refresh({"npm:@acme/mcp": ["MAL-2026-0001"]}, {}, checked="2026-12-01")
    new, skipped = R.refresh({"npm:@acme/mcp": ["MAL-2026-0001"]}, old, checked="2026-12-09")
    assert new["npm:@acme/mcp"]["checked"] == "2026-12-09"
    assert R.summary(new, skipped, old)["rows"][0]["state"] == "same"


# ---------------------------------------------------------------------------- the list in the repo
def test_the_package_list_in_the_repo_is_a_default_input_and_reads_clean():
    lines = [ln for ln in R.PACKAGES.read_text(encoding="utf-8").splitlines() if ln.split("#", 1)[0].strip()]
    assert R.PACKAGES.parent == Path(R.__file__).resolve().parent and lines
    assert lines == sorted(set(lines), key=lines.index), "a package is listed twice"
    for line in lines:
        key, ids = R.parse_line(line)
        assert ids and "@" not in line.split("=", 1)[1], line            # no server ids in the repo
    assert set(R.wanted(None, R.PACKAGES)) <= set(R.wanted(R.COMPROMISED, R.PACKAGES))
    assert R.main.__defaults__ == (None,)


def test_main_reads_the_list_file_by_default_argument(net, tmp_path):
    listed = tmp_path / "list.txt"
    listed.write_text("# header\npypi:Acme_MCP=MAL-2026-0002\n")
    comp = tmp_path / "c.json"
    comp.write_text(json.dumps({"packages": {"npm:@acme/mcp": {"advisory": "MAL-2026-0001"}}}))
    out = tmp_path / "out.json"
    assert R.main(["--compromised", str(comp), "--list", str(listed), "--out", str(out), "--write"]) == 0
    assert sorted(json.loads(out.read_text())["packages"]) == ["npm:@acme/mcp", "pypi:acme-mcp"]


def test_a_run_that_would_drop_a_package_refuses_to_write_unless_allowed(net, tmp_path, capsys):
    out, _ = run(tmp_path, "--write")
    before = out.read_text()
    only = tmp_path / "only.json"
    only.write_text(json.dumps({"packages": {"npm:@acme/mcp": {"advisory": "MAL-2026-0001"}}}))
    args = ["--compromised", str(only), "--out", str(out), "--list", str(tmp_path / "none.txt"), "--write"]
    assert R.main(args) == 1 and out.read_text() == before
    printed = capsys.readouterr().out
    assert "DROPPED pypi:acme-mcp" in printed and "refusing to write" in printed and "--allow-drop" in printed
    assert R.main(args + ["--allow-drop"]) == 0
    assert sorted(json.loads(out.read_text())["packages"]) == ["npm:@acme/mcp"]


# ------------------------------------------------------------------------------- the export scan
def test_scan_zip_finds_records_by_package_and_ecosystem():
    py_other = {"id": "PYSEC-2026-1", "affected": [{"package": {"name": "acme.mcp", "ecosystem": "PyPI"}}]}
    wrong_eco = {"id": "GHSA-wwww-wwww-wwww", "affected": [{"package": {"name": "@acme/mcp", "ecosystem": "PyPI"}}]}
    mention = {"id": "GHSA-mmmm-mmmm-mmmm", "details": "unlike @acme/mcp, this one is affected",
               "affected": [{"package": {"name": "@acme/mcp-extra", "ecosystem": "npm"}}]}
    both = {"id": "GHSA-zzzz-zzzz-zzzz", "affected": [{"package": {"name": "@acme/mcp-extra", "ecosystem": "npm"}},
                                                      {"package": {"name": "@acme/mcp", "ecosystem": "npm"}}]}
    src = zipped(both, ADV, GHSA, OTHER, wrong_eco, mention, extra={"notes.txt": "@acme/mcp", "sub/": ""})
    got = R.scan_zip(src, "npm", {"@acme/mcp", "absent"})
    assert [d["id"] for d in got["@acme/mcp"]] == ["GHSA-aaaa-bbbb-cccc", "GHSA-zzzz-zzzz-zzzz", "MAL-2026-0001"]
    assert got["absent"] == [] and set(got) == {"@acme/mcp", "absent"}
    got = R.scan_zip(zipped(PY_ADV, py_other, wrong_eco, ADV), "pypi", {"acme-mcp"})     # PEP 503 spellings
    assert [d["id"] for d in got["acme-mcp"]] == ["MAL-2026-0002", "PYSEC-2026-1"]
    assert R.scan_zip(zipped(ADV), "npm", set()) == {}


def test_scan_zip_does_not_pass_a_broken_member_off_as_no_advisory():
    with pytest.raises(ValueError):
        R.scan_zip(zipped(extra={"X.json": '{"affected": [{"package": {"name": "@acme/mcp"'}), "npm", {"@acme/mcp"})


def test_scan_downloads_each_ecosystem_once_and_deletes_the_download(export):
    export["npm"] = [ADV, GHSA, OTHER]
    found, failed = R.scan(["npm:@acme/mcp", "npm:absent", "pypi:acme-mcp"])
    assert failed == {} and sorted(export["calls"]) == ["PyPI", "npm"]
    assert [d["id"] for d in found["npm:@acme/mcp"]] == ["GHSA-aaaa-bbbb-cccc", "MAL-2026-0001"]
    assert found["npm:absent"] == [] and [d["id"] for d in found["pypi:acme-mcp"]] == ["MAL-2026-0002"]
    assert export["folders"] and not any(f.exists() for f in export["folders"])


def test_a_failed_download_is_cleaned_up_and_skips_that_ecosystem_only(net, export, tmp_path, capsys):
    out, _ = run(tmp_path, "--write")
    before = json.loads(out.read_text())["packages"]
    export["npm"] = OSError("cut off")
    out, code = run(tmp_path, "--write")
    assert code == 1 and not any(f.exists() for f in export["folders"])
    assert json.loads(out.read_text())["packages"]["npm:@acme/mcp"] == before["npm:@acme/mcp"]
    assert "SKIPPED npm:@acme/mcp: the advisory export could not be scanned: OSError" in capsys.readouterr().out


def test_the_scan_finds_an_advisory_nobody_fed_in_by_hand(net, export, tmp_path):
    out, _ = run(tmp_path, "--write", "--no-scan")
    v = by_version(json.loads(out.read_text())["packages"]["npm:@acme/mcp"])
    assert v["1.0.0"]["standing"] == "no_report" and export["calls"] == []       # --no-scan downloads nothing
    export["npm"] = [ADV, GHSA, OTHER]
    out, code = run(tmp_path, "--write")
    v = by_version(json.loads(out.read_text())["packages"]["npm:@acme/mcp"])
    assert code == 0 and sorted(export["calls"]) == ["PyPI", "npm"]
    assert v["1.0.0"]["standing"] == "reported_vulnerable"
    assert v["1.0.0"]["advisories"] == [{"id": "GHSA-aaaa-bbbb-cccc", "kind": "vulnerability",
                                         "published": "2026-02-10"}]
    assert v["1.1.0"]["standing"] == "no_report" and v["1.2.0"]["standing"] == "reported_compromised"


def test_a_quick_run_reads_again_the_ids_the_file_already_holds(net, export, tmp_path):
    export["npm"] = [ADV, GHSA]
    out, _ = run(tmp_path, "--write")
    full = out.read_text()
    export["calls"].clear()
    net[(EXPORT_HOST, "/npm/GHSA-aaaa-bbbb-cccc.json")] = GHSA
    out, code = run(tmp_path, "--write", "--no-scan")
    assert code == 0 and export["calls"] == [] and out.read_text() == full       # same file, no download
    del net[(EXPORT_HOST, "/npm/GHSA-aaaa-bbbb-cccc.json")]                       # a held id that cannot be read
    out, code = run(tmp_path, "--write", "--no-scan")
    assert code == 1 and out.read_text() == full                                 # the entry is kept whole


def test_an_id_given_by_hand_must_still_be_found_when_the_scan_ran(net, export):
    del net[(EXPORT_HOST, "/npm/MAL-2026-0001.json")]
    with pytest.raises(R.Skip, match="MAL-2026-0001 is not in the OSV export"):
        R.build("npm:@acme/mcp", ["MAL-2026-0001"], found=[GHSA])
    seen_before = len(net["seen"])
    rec = R.build("npm:@acme/mcp", ["MAL-2026-0001"], found=[ADV, GHSA])          # the scan's copy is used
    assert VR.sound(rec) and not [u for u in net["seen"][seen_before:] if "MAL-2026-0001" in urlsplit(u).path]


def test_with_a_scan_a_package_needs_no_id_given_by_hand(net):
    rec = R.build("npm:@acme/mcp", [], found=[])
    assert VR.sound(rec) and {v["standing"] for v in rec["versions"]} == {"no_report"}


# --------------------------------------------------------------------------- wrong-package guard
@pytest.mark.parametrize("served,why", [
    (OTHER, "another id"),                                                        # answers to another id
    ({**OTHER, "id": "MAL-2026-0001"}, "does not name this package"),             # right id, other package
    ({**ADV, "affected": [{"package": {"name": "@acme/mcp", "ecosystem": "PyPI"}, "versions": ["1.2.0"]}]},
     "does not name this package"),                                               # right name, other ecosystem
    ({**ADV, "affected": [{"package": {"name": "@acme/mcp-extra", "ecosystem": "npm"}, "versions": ["1.2.0"]}]},
     "does not name this package"),                                               # a longer name is another package
    ({**ADV, "affected": []}, "does not name this package"),
])
def test_an_advisory_that_is_not_about_the_package_skips_it_and_keeps_the_old_entry(net, served, why):
    good = R.build("npm:@acme/mcp", ["MAL-2026-0001"], checked="2026-12-01")
    net[(EXPORT_HOST, "/npm/MAL-2026-0001.json")] = served
    with pytest.raises(R.Skip, match=why):
        R.build("npm:@acme/mcp", ["MAL-2026-0001"])
    packages, skipped = R.refresh({"npm:@acme/mcp": ["MAL-2026-0001"]}, {"npm:@acme/mcp": good}, checked="2026-12-09")
    assert packages == {"npm:@acme/mcp": good} and why in skipped["npm:@acme/mcp"]


def test_an_advisory_may_answer_to_the_id_asked_for_by_an_alias(net):
    net[(EXPORT_HOST, "/npm/CVE-2026-0001.json")] = GHSA
    rec = R.build("npm:@acme/mcp", ["MAL-2026-0001", "CVE-2026-0001"])
    assert by_version(rec)["1.0.0"]["advisories"][0]["id"] == "GHSA-aaaa-bbbb-cccc"


# ------------------------------------------------------------------- what the summary tells a person
def test_an_unsound_record_says_which_versions_caused_it(net, monkeypatch):
    real = VR.package_record

    def spoiled(*a, **kw):
        rec = real(*a, **kw)
        rec["versions"][1]["version"] = "1.2 <b>"
        rec["versions"][2]["standing"] = "fine"
        return rec
    monkeypatch.setattr(R.VR, "package_record", spoiled)
    with pytest.raises(R.Skip) as why:
        R.build("npm:@acme/mcp", ["MAL-2026-0001"])
    assert "shape check" in str(why.value) and "'1.2 <b>'" in str(why.value) and "'1.1.0'" in str(why.value)
    assert "'1.3.0'" not in str(why.value)
    _, skipped = R.refresh({"npm:@acme/mcp": ["MAL-2026-0001"]}, {})
    assert "'1.2 <b>'" in skipped["npm:@acme/mcp"]


def test_versions_the_rules_left_out_are_printed_and_not_stored(net, monkeypatch, capsys):
    real = VR.package_record

    def leaving(*a, **kw):
        return {**real(*a, **kw), "left_out": ["1.0 <b>", "weird version"]}
    monkeypatch.setattr(R.VR, "package_record", leaving)
    notes: dict = {}
    packages, skipped = R.refresh({"npm:@acme/mcp": ["MAL-2026-0001"]}, {}, notes=notes)
    assert not skipped and "left_out" not in packages["npm:@acme/mcp"]
    R.print_summary(R.summary(packages, skipped, {}, notes), 1)
    assert "NOTE    npm:@acme/mcp: left out, not a version string we can show: '1.0 <b>', 'weird version'" \
        in capsys.readouterr().out


def test_a_version_an_advisory_names_that_was_never_published_is_a_warning_not_a_failure(net, tmp_path, capsys):
    net[(EXPORT_HOST, "/npm/MAL-2026-0001.json")] = {
        **ADV, "affected": [{"package": {"name": "@acme/mcp", "ecosystem": "npm"}, "versions": ["1.2.0", "9.9.9"]},
                            {"package": {"name": "@acme/other", "ecosystem": "npm"}, "versions": ["7.7.7"]}]}
    out, code = run(tmp_path, "--write", "--no-scan")
    printed = capsys.readouterr().out
    assert code == 0 and out.exists()
    assert "NOTE    npm:@acme/mcp: MAL-2026-0001 names version '9.9.9', which the registry never listed" in printed
    assert "7.7.7" not in printed and "'1.2.0'" not in printed


def test_the_source_line_does_not_use_the_word_a_page_must_not_echo(net, tmp_path):
    out, _ = run(tmp_path, "--write")
    doc = json.loads(out.read_text())
    assert doc["source"] == "OSV advisories (including OpenSSF package reports), npm, PyPI"
    assert "malicious" not in doc["source"].lower() and "malicious" not in R.SOURCE.lower()


# ----------------------------------------------------------------------------------------- store
def test_off_by_default(net, data, monkeypatch):
    monkeypatch.delenv(VR.ENV_SWITCH, raising=False)
    data({"npm:@acme/mcp": R.build("npm:@acme/mcp", ["MAL-2026-0001"])})
    assert S.for_url(URL) is None


def test_for_url_returns_the_record_with_its_registry_and_date(net, data, on):
    rec = R.build("npm:@acme/mcp", ["MAL-2026-0001"])
    data({"npm:@acme/mcp": rec, "pypi:acme-mcp": R.build("pypi:acme-mcp", ["MAL-2026-0002"])})
    got = S.for_url(URL)
    assert got == {**rec, "registry": "npm", "package": "@acme/mcp", "ecosystem": "npm", "checked": "2026-12-24"}
    py = S.for_url("https://pypi.org/project/Acme_MCP/")
    assert (py["registry"], py["package"], py["ecosystem"]) == ("PyPI", "acme-mcp", "pypi")
    got["versions"].clear()                                           # a caller cannot spoil the cache
    assert S.for_url(URL)["current"] == "1.3.0"


@pytest.mark.parametrize("url", [
    None, "", "not a url", "http://www.npmjs.com/package/@acme/mcp", "https://www.npmjs.com/package/@acme/mcp?x=1",
    "https://www.npmjs.com/package/@acme/mcp/v/1.2.0", "https://www.npmjs.com.evil.example/package/@acme/mcp",
    "https://github.com/acme/mcp", "https://www.npmjs.com/package/@acme/other",
])
def test_only_an_exact_package_page_we_hold_gets_a_record(net, data, on, url):
    data({"npm:@acme/mcp": R.build("npm:@acme/mcp", ["MAL-2026-0001"])})
    assert S.for_url(url) is None


def test_an_unsound_record_is_not_returned(net, data, on):
    rec = R.build("npm:@acme/mcp", ["MAL-2026-0001"])
    rec["versions"][0]["standing"] = "fine"
    data({"npm:@acme/mcp": rec})
    assert S.for_url(URL) is None


def test_a_missing_or_malformed_file_reads_as_empty(net, data, on, tmp_path):
    empty = {"checked": "", "packages": {}}
    assert S.load() == empty and S.for_url(URL) is None               # no file
    data({"npm:@acme/mcp": R.build("npm:@acme/mcp", ["MAL-2026-0001"])}, schema="version_ratings/9")
    assert S.load() == empty
    for text in ("{", "[]", '{"schema": "version_ratings/1", "checked": "x", "packages": []}'):
        S.DATA.write_text(text)
        S.reset()
        assert S.load() == empty and S.for_url(URL) is None


def test_for_url_gives_each_package_its_own_date_and_falls_back_for_old_files(net, data, on):
    dated = R.build("npm:@acme/mcp", ["MAL-2026-0001"], checked="2026-11-30")
    undated = R.build("pypi:acme-mcp", ["MAL-2026-0002"])
    assert "checked" not in undated
    data({"npm:@acme/mcp": dated, "pypi:acme-mcp": undated}, checked="2026-12-24")
    assert S.for_url(URL)["checked"] == "2026-11-30"                  # when that package was last read
    assert S.for_url("https://pypi.org/project/acme-mcp/")["checked"] == "2026-12-24"   # an older file
    assert S.load()["checked"] == "2026-12-24"


def test_the_file_is_checked_once_when_loaded_not_on_every_lookup(net, data, on, monkeypatch):
    good = R.build("npm:@acme/mcp", ["MAL-2026-0001"], checked="2026-12-01")
    bad = R.build("pypi:acme-mcp", ["MAL-2026-0002"], checked="2026-12-01")
    bad["versions"][0]["standing"] = "fine"
    baddate = {**good, "checked": "yesterday"}
    data({"npm:@acme/mcp": good, "pypi:acme-mcp": bad, "npm:baddate": baddate, "npm:notadict": [], "NPM:Odd Key": good})
    calls = []
    real = VR.sound
    monkeypatch.setattr(VR, "sound", lambda rec, *a, **kw: calls.append(1) or real(rec, *a, **kw))
    assert sorted(S.load()["packages"]) == ["npm:@acme/mcp"]          # unsound records are dropped here
    checked_at_load = len(calls)
    assert checked_at_load >= 1
    for _ in range(5):
        assert S.for_url(URL)["current"] == "1.3.0"
        assert S.for_url("https://pypi.org/project/acme-mcp/") is None
    assert len(calls) == checked_at_load                              # no shape check per lookup


def test_a_file_whose_run_date_is_not_a_date_reads_as_empty(net, data, on):
    data({"npm:@acme/mcp": R.build("npm:@acme/mcp", ["MAL-2026-0001"])}, checked="24/12/2026")
    assert S.load() == {"checked": "", "packages": {}} and S.for_url(URL) is None


def test_a_caller_gets_a_copy_of_one_record_and_cannot_change_what_is_held(net, data, on, monkeypatch):
    data({"npm:@acme/mcp": R.build("npm:@acme/mcp", ["MAL-2026-0001"]),
          "pypi:acme-mcp": R.build("pypi:acme-mcp", ["MAL-2026-0002"])})
    copied = []
    real = S.copy.deepcopy
    monkeypatch.setattr(S.copy, "deepcopy", lambda x, *a: copied.append(x) or real(x, *a))
    got = S.for_url(URL)
    assert len(copied) == 1 and "packages" not in copied[0] and copied[0]["current"] == "1.3.0"
    got["versions"][0]["advisories"].append("x")
    got["versions"].clear()
    got["current"] = "0"
    again = S.for_url(URL)
    assert again["current"] == "1.3.0" and len(again["versions"]) == 4
    assert all(isinstance(a, dict) for v in again["versions"] for a in v["advisories"])
    S.reset()
    assert S.load.cache_info().currsize == 0


def test_the_shipped_file_is_sound():
    """The file in the image: every record passes the shape check and matches its own key."""
    S.reset()
    d = S.load()
    raw = json.loads(S.DATA.read_text(encoding="utf-8"))
    assert d["packages"], "app/version_ratings.json is missing or unreadable"
    assert sorted(d["packages"]) == sorted(raw["packages"]), "load() left a shipped record out"
    assert raw["source"] == R.SOURCE and "malicious" not in raw["source"].lower()
    for key, rec in raw["packages"].items():       # dated on its own; an entry kept from an older file has none
        assert "checked" not in rec or (S._DAY.match(rec["checked"]) and rec["checked"] <= raw["checked"]), key
    assert sum("checked" in rec for rec in raw["packages"].values()) > len(raw["packages"]) // 2
    assert set(raw["packages"]) >= set(R.wanted(R.COMPROMISED, R.PACKAGES)), "a listed package has no record"
    assert R.KEY.match(next(iter(d["packages"])))
    for key, rec in d["packages"].items():
        assert R.norm_key(key) == key and VR.sound(rec), key
        assert rec["current"] is None or any(v["version"] == rec["current"] and v["installable"]
                                             for v in rec["versions"]), key
    assert S.DATA.stat().st_size < 400_000
