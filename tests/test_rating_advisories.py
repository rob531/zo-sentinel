"""rating_advisories.py: public advisories that keep a thin rating showing, and its builder.
Undo: delete this file, rating_advisories.py/.json and tools/evidence/build_rating_advisories.py."""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools" / "evidence"))

import pytest  # noqa: E402

import build_rating_advisories as B  # noqa: E402
import rating_advisories as RA  # noqa: E402


def _hit(sid, *whose):
    return json.dumps({"server_id": sid, "advisories": [
        {"advisory_id": f"GHSA-{i}", "aliases": ["CVE-1"], "severity": "HIGH", "kind": "vulnerability",
         "ecosystem": "npm", "package": "p", "fixed_in_current": [True, False, None][i % 3],
         "sources": ["osv_package"], "whose": w} for i, w in enumerate(whose)]})


@pytest.fixture()
def data(tmp_path, monkeypatch):
    def write(doc):
        p = tmp_path / "rating_advisories.json"
        p.write_text(doc if isinstance(doc, str) else json.dumps(doc), encoding="utf-8")
        monkeypatch.setattr(RA, "DATA", p)
        RA.reset()
    yield write
    RA.reset()


def test_classes_the_judge_ruled_keep_or_do_not(data):
    lines = [_hit("own", "own_package"), _hit("repo", "own_repository"), _hit("removed", "name_only_unproven"),
             _hit("copy", "other_package_same_repository"), _hit("clash", "name_coincidence"),
             _hit("both", "other_package_same_repository", "own_package")]
    status = [json.dumps({"server_id": "clean", "status": "none_found"}),
              json.dumps({"server_id": "gone", "status": "could_not_look_up"}),
              json.dumps({"server_id": "own", "status": "hit"})]
    doc = B.build(lines, "2026-12-31T16:07Z", status)
    data(doc)
    for sid in ("own", "repo", "removed", "both"):
        assert RA.keeps_rating([sid]) and RA.keeps_rating(["other", sid])
    for sid in ("copy", "clash", "clean", "gone", "never-asked"):
        assert not RA.keeps_rating([sid])
    assert [a["whose"] for a in RA.related(["copy"])] == ["other_package_same_repository"]
    assert len(RA.related(["both"])) == 1 and len(RA.keeping(["both"])) == 1
    # fixed or not is recorded, and never decides
    assert RA.keeping(["own"])[0]["fixed_in_current"] is True
    assert {RA.lookup_status([s]) for s in ("own", "copy")} == {"hit"}
    assert RA.lookup_status(["clean"]) == "none_found"
    assert RA.lookup_status(["gone"]) == "could_not_look_up"
    assert RA.lookup_status(["never-asked"]) == "not_asked"
    assert RA.lookup_status(["gone", "clean"]) == "none_found"
    assert B.build(lines, "x", status) == B.build(list(reversed(lines)), "x", status)   # same input, same file


@pytest.mark.parametrize("doc", ["", "not json", {"schema": "other/1", "records": {"a": {"keeps_rating": [{"id": "x"}]}}},
                                 {"schema": RA.SCHEMA, "records": []},
                                 {"schema": RA.SCHEMA, "records": {"a": "junk", "b": {"keeps_rating": ["junk", {}]}}}])
def test_a_broken_or_absent_file_keeps_nothing_and_never_raises(data, doc, tmp_path, monkeypatch):
    data(doc)
    assert not RA.keeps_rating(["a", "b"]) and RA.lookup_status(["a"]) == "not_asked"
    monkeypatch.setattr(RA, "DATA", tmp_path / "absent.json")
    RA.reset()
    assert RA.load() == {"records": {}, "lookup": {}}


def test_shipped_file_is_sound_and_in_the_image():
    RA.reset()
    d = RA.load()
    raw = json.loads(RA.DATA.read_text(encoding="utf-8"))
    assert raw["schema"] == RA.SCHEMA and len(d["records"]) == len(raw["records"])
    for rec in d["records"].values():
        assert all(a["whose"] in RA.KEEPS for a in rec["keeps_rating"])
        assert all(a["whose"] not in RA.KEEPS for a in rec["related"])
    assert not set(d["records"]) & set(d["lookup"])
    docker = (ROOT / "Dockerfile").read_text(encoding="utf-8")
    assert "rating_advisories.py" in docker and "rating_advisories.json" in docker


def test_the_page_rule_and_the_sync_both_read_it(data, monkeypatch):
    """known_record (page) returns True before any query; on_file (sync) names the reason."""
    monkeypatch.setenv("DATABASE_URL", "sqlite://")
    data(B.build([_hit("s1", "own_repository"), _hit("s2", "name_coincidence")], "x"))
    from app import identity, rating_view as RV
    monkeypatch.setattr(identity, "identity_ids", lambda db, sid: [sid])
    assert RV.known_record(object(), "s1") is True          # object() has no .execute: no query was made
    sys.path.insert(0, str(ROOT / "tools" / "rescore"))
    import apply_risk_tier_backfill as BF

    class Cur:
        def __init__(self):
            self.q = None
        def execute(self, q, args=None):
            self.q = q
        def fetchall(self):
            if self.q is BF._LISTINGS_SQL:
                return [("s1", "s1", "https://example.org/a", "a", "d"), ("s2", "s2", "https://example.org/b", "b", "d")]
            return []
    why = BF.on_file(Cur(), ["s1", "s2"])
    assert why.get("s1") == ["public_advisory"] and "s2" not in why


def test_a_removed_package_name_looked_at_and_not_tied_is_a_name_clash(data):
    line = json.dumps({"server_id": "tmpl", "advisories": [
        {"advisory_id": next(iter(B.SETTLED_AS_NAME_CLASH)), "whose": "name_only_unproven", "package": "p"}]})
    other = json.dumps({"server_id": "open", "advisories": [
        {"advisory_id": "MAL-0000-1", "whose": "name_only_unproven", "package": "q"}]})
    data(B.build([line, other], "x"))
    assert not RA.keeps_rating(["tmpl"]) and RA.related(["tmpl"])[0]["whose"] == "name_coincidence"
    assert RA.keeps_rating(["open"])          # not looked at yet: still held
