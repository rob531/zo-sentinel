"""Versions section: off by default, claims are the advisory's, no release is called safe."""
import json
import re

import pytest

import version_ratings as VR
from app import version_ratings_page as P

URL = "https://www.npmjs.com/package/demo-mcp"


def entry(version, standing="no_report", *, published="2026-01-02", installable=True, ids=(), reason=None):
    kind = "malicious" if standing == "reported_compromised" else "vulnerability"
    return {"version": version, "published": published, "installable": installable,
            "standing": standing, "reason": reason,
            "advisories": [{"id": i, "kind": kind, "published": "2026-02-03"} for i in ids]}


def record(versions, current="2.0.0", registry_removed=False, package="demo-mcp", checked="2026-12-24"):
    """Shaped as app.version_ratings_store.for_url returns it."""
    return {"current": current, "registry_removed": registry_removed, "versions": versions,
            "registry": "npm", "package": package, "ecosystem": "npm", "checked": checked}


MIXED = [
    entry("2.0.0"),
    entry("1.9.0", "reported_vulnerable", ids=("GHSA-aaaa-bbbb-cccc",)),
    entry("1.8.0", "unclear", ids=("GHSA-dddd-eeee-ffff",), reason="whole_package_claim"),
    entry("1.7.0", "reported_compromised", installable=False, ids=("MAL-2026-1234",)),
    entry("1.6.0", published=None),
]


def view(**kw):
    v = {"server_id": "abc123", "url": URL, "status": "scored", "tier": "MEDIUM", "held_back": False}
    v.update(kw)
    return v


@pytest.fixture
def on(monkeypatch):
    monkeypatch.setenv(VR.ENV_SWITCH, "1")


@pytest.fixture
def held(monkeypatch):
    """Install a record for URL; returns a setter so a test can swap it."""
    box = {"record": record(MIXED)}
    monkeypatch.setattr(P._store, "for_url", lambda url: box["record"] if url == URL else None)
    return lambda rec: box.__setitem__("record", rec)


def rows(html_text):
    return re.findall(r"<tr>(<td.*?)</tr>", html_text, flags=re.S)


def test_off_switch_gives_nothing(monkeypatch, held):
    monkeypatch.delenv(VR.ENV_SWITCH, raising=False)
    assert P.section_html(view()) == ""
    assert P.versions_payload(view()) is None
    monkeypatch.setenv(VR.ENV_SWITCH, "0")
    assert P.section_html(view()) == "" and P.versions_payload(view()) is None


def test_no_record_gives_nothing(on, held):
    other = view(url="https://github.com/demo/server")
    assert P.section_html(other) == "" and P.versions_payload(other) is None
    assert P.section_html(view(url=None)) == "" and P.versions_payload(view(url=None)) is None
    held(record([]))
    assert P.section_html(view()) == ""


def test_section_has_title_lead_columns_and_plain_standings(on, held):
    h = P.section_html(view())
    assert h.startswith("<section") and h.endswith("</section>")
    assert ">Versions</h2>" in h and P.LEAD in h
    for head in ("Version", "Published", "Standing", "Listing rating with advisories", "Advisory"):
        assert f"<th>{head}</th>" in h
    assert '<th class="reg">On the registry when checked (2026-12-24)</th>' in h
    assert "Rating for this version" not in h and "On the registry now" not in h
    assert "Release code is not read" in P.LEAD and "only where a public advisory says so" in P.LEAD
    assert 'class="vr-wrap"' in h and "overflow-x:auto" in h          # readable on a phone
    for words in ("Reported as compromised in a public advisory",
                  "A public advisory reports a vulnerability affecting this version",
                  "A public advisory covers this package as a whole; it does not say whether this "
                  "version is affected",
                  "No public advisory we read names this version"):
        assert words in h
    assert "Not recorded" in h                                        # a release with no date
    assert set(P.STANDING_WORDS) == set(VR.STANDINGS)


def test_no_reassurance_sentence_once_under_the_table(on, held):
    h = P.section_html(view())
    assert P.NOTE == "No public advisory we read names this version. That is not a finding that it is safe."
    assert h.count(P.NOTE) == 1 and h.index(P.NOTE) > h.index("</table>")
    assert h.count("That is not a finding that it is safe") == 1


def test_claims_carry_advisory_id_date_and_link(on, held):
    h = P.section_html(view())
    assert ('<a href="https://osv.dev/vulnerability/MAL-2026-1234" rel="nofollow noopener">'
            'MAL-2026-1234</a> <span class="when">2026-02-03</span>') in h
    assert "https://osv.dev/vulnerability/GHSA-aaaa-bbbb-cccc" in h
    assert "Advisories read on 2026-12-24" in h


def test_rating_column_follows_the_standing(on, held):
    by_version = {re.search(r'<span class="c">([^<]+)', r).group(1): r for r in rows(P.section_html(view()))}
    assert "var(--risk-critical)" in by_version["1.7.0"] and ">CRITICAL<" in by_version["1.7.0"]
    assert ">MEDIUM<" in by_version["1.9.0"] and ">MEDIUM<" in by_version["2.0.0"]
    assert "Not settled" in by_version["1.8.0"] and "MEDIUM" not in by_version["1.8.0"]
    assert ">No<" in by_version["1.7.0"] and ">Yes<" in by_version["2.0.0"]


def test_current_release_marked_once(on, held):
    h = P.section_html(view())
    assert h.count("current release when checked</span>") == 1
    current = next(r for r in rows(h) if "current release when checked</span>" in r)
    assert '<span class="c">2.0.0<' in current
    held(record(MIXED, current=None, registry_removed=True))
    h = P.section_html(view())
    assert "current release" not in h
    assert "The registry has replaced this package with a security notice (checked 2026-12-24)." in h


@pytest.mark.parametrize("hidden", [
    {"status": "unassessed", "tier": None}, {"status": "unrated", "tier": None},
    {"held_back": True, "tier": "HIGH"}, {"tier": None}, {"tier": "<b>"},
])
def test_no_tier_when_the_listing_rating_is_not_shown(on, held, hidden):
    v = view(**hidden)
    h = P.section_html(v)
    assert P.RATING_COLUMN not in h and "Not settled" not in h and "norate" not in h.split("</style>")[1]
    for tier in ("LOW", "MEDIUM", "HIGH", "CRITICAL"):
        assert tier not in h
    assert "risk-critical" not in h and P.LEAD not in h
    assert "Reported as compromised in a public advisory" in h        # the standing is still shown
    assert h.count(P.NOTE) == 1
    p = P.versions_payload(v)
    assert p["listing_tier"] is None and all(e["tier"] is None for e in p["versions"])
    assert "CRITICAL" not in json.dumps(p)


def test_twelve_row_cap_with_more_link(on, held):
    many = ([entry(f"3.{i}.0") for i in range(30, 0, -1)]
            + [entry("1.0.2", "unclear", ids=("MAL-2026-0002",), reason="cannot_tell"),
               entry("1.0.1", "reported_vulnerable", ids=("GHSA-aaaa-bbbb-cccc",)),
               entry("1.0.0", "reported_compromised", ids=("MAL-2026-0001",))])
    held(record(many, current="3.30.0"))
    h = P.section_html(view(server_id="io.github/demo server"))
    got = rows(h)
    assert len(got) == P.MAX_ROWS == 12
    # compromised, vulnerable, the current release, the unsettled, then the newest
    assert [re.search(r'<span class="c">([^<]+)', r).group(1) for r in got[:6]] == [
        "1.0.0", "1.0.1", "3.30.0", "1.0.2", "3.29.0", "3.28.0"]
    assert '<span class="c">3.22.0<' in got[11]
    assert '<a href="/versions/io.github%2Fdemo%20server" rel="nofollow">21 more releases in the JSON</a>' in h
    assert len(P.versions_payload(view())["versions"]) == 33          # the JSON holds every release
    held(record(MIXED))
    assert "more release" not in P.section_html(view())
    assert 'href="/versions/abc123"' in P.section_html(view())


def test_a_compromised_release_is_never_cut_for_an_unsettled_or_unreported_one(on, held):
    """The fault found in review: one compromised release under 19 unsettled ones was hidden."""
    claim = ("GHSA-wwww-xxxx-yyyy",)
    many = [entry(f"2.{i}.0", "unclear", ids=claim, reason="whole_package_claim") for i in range(19, 0, -1)]
    many.insert(18, entry("1.2.0", "reported_compromised", installable=False, ids=("MAL-2026-0001",)))
    held(record(many, current="2.19.0"))
    h = P.section_html(view())
    got = rows(h)
    assert len(got) == 12 and '<span class="c">1.2.0<' in got[0] and ">CRITICAL<" in got[0]
    assert "current release when checked</span>" in got[1]
    assert "8 more releases in the JSON</a>" in h and "including" not in h


def test_more_line_says_so_when_compromised_releases_are_past_the_cap(on, held):
    many = [entry("9.0.0")] + [entry(f"1.0.{i}", "reported_compromised", ids=("MAL-2026-0001",))
                               for i in range(20, 0, -1)]
    held(record(many, current="9.0.0"))
    h = P.section_html(view())
    got = rows(h)
    assert len(got) == 12 and all("Reported as compromised" in r for r in got)
    assert "9 more releases, including 8 reported as compromised, in the JSON</a>" in h
    # the current release lost its row to a reported one, so the page names it in words
    assert "Current release when checked (2026-12-24): 9.0.0. It is not in the table below" in h
    held(record(many[:14], current="9.0.0"))
    assert "2 more releases, including 1 reported as compromised, in the JSON</a>" in P.section_html(view())
    held(record(many[:13], current="9.0.0"))
    h = P.section_html(view())
    assert "1 more release in the JSON</a>" in h and "including" not in h


UNCLEAR_SENTENCES = {
    "whole_package_claim": "A public advisory covers this package as a whole; it does not say whether "
                           "this version is affected",
    "first_release_named": "A public advisory reports this package&#x27;s first release as compromised; "
                           "it does not say whether this later version is affected",
    "published_after_advisory": "A public advisory reports earlier versions as compromised and gives no "
                                "end; this version was published after it",
    "malware_advisory_without_mal_id": "A public advisory may concern this version; it could not be "
                                       "settled from the advisory",
    "cannot_tell": "A public advisory may concern this version; it could not be settled from the advisory",
    "no_such_version": "A public advisory may concern this version; it could not be settled from the advisory",
    "a_reason_added_later": "A public advisory may concern this version; it could not be settled from "
                            "the advisory",
}


@pytest.mark.parametrize("reason,sentence", sorted(UNCLEAR_SENTENCES.items()))
def test_unsettled_rows_say_what_the_advisory_says_and_cite_it(on, held, reason, sentence):
    held(record([entry("2.0.0"), entry("1.0.0", "unclear", ids=("MAL-2026-0007",), reason=reason)]))
    h = P.section_html(view())
    row = next(r for r in rows(h) if '<span class="c">1.0.0<' in r)
    assert sentence in row and "Not settled" in row and "MEDIUM" not in row
    assert ('<a href="https://osv.dev/vulnerability/MAL-2026-0007" rel="nofollow noopener">MAL-2026-0007</a>'
            ' <span class="when">2026-02-03</span>') in row
    got = next(e for e in P.versions_payload(view())["versions"] if e["version"] == "1.0.0")
    assert got["standing_text"] == sentence.replace("&#x27;", "'") and got["tier"] is None
    assert got["reason"] == reason and got["advisories"][0]["published"] == "2026-02-03"


def test_nothing_reads_as_a_person_reviewing(on, held):
    held(record(MIXED + [entry("1.5.0", "unclear", reason="cannot_tell")]))
    for v in (view(), view(tier=None)):
        both = (P.section_html(v) + json.dumps(P.versions_payload(v))).lower()
        assert "under review" not in both and "under_review" not in both and "reviewing" not in both


def test_an_unsettled_or_reported_row_with_no_advisory_says_none_could_be_cited(on, held):
    held(record([entry("2.0.0"), entry("1.1.0", "unclear", reason="whole_package_claim"),
                 entry("1.0.0", "reported_compromised")]))
    h = P.section_html(view())
    for version in ("1.1.0", "1.0.0"):
        row = next(r for r in rows(h) if f'<span class="c">{version}<' in r)
        assert "no advisory could be cited" in row and "Not settled" in row
        assert "A public advisory covers" not in row and "Reported as compromised" not in row
        assert "CRITICAL" not in row and "MEDIUM" not in row
    p = {e["version"]: e for e in P.versions_payload(view())["versions"]}
    assert (p["1.0.0"]["standing"], p["1.0.0"]["tier"], p["1.0.0"]["standing_text"]) == (
        "unclear", None, P.NOT_CITED)


def test_no_current_release_is_said_plainly_and_dated(on, held):
    gone = [entry("1.2.0", installable=False), entry("1.1.0", installable=False),
            entry("1.0.0", "reported_compromised", installable=False, ids=("MAL-2026-0001",))]
    held(record(gone, current=None))
    h = P.section_html(view())
    assert "No release of this package could be installed from npm when we checked on 2026-12-24." in h
    assert "security notice" not in h and "current release" not in h
    by = {re.search(r'<span class="c">([^<]+)', r).group(1): r for r in rows(h)}
    for version in ("1.2.0", "1.1.0"):
        assert "No longer on the registry; no public advisory we read names this version" in by[version]
        assert "MEDIUM" not in by[version] and 'class="rate norate"' in by[version] and "&ndash;" in by[version]
    assert ">CRITICAL<" in by["1.0.0"]                  # the advisory's report still stands
    assert h.count(P.NOTE) == 1
    p = P.versions_payload(view())
    assert p["current"] is None and p["registry_removed"] is False
    assert p["registry_note"] == ("No release of this package could be installed from npm when we "
                                  "checked on 2026-12-24.")
    assert {e["version"]: e["tier"] for e in p["versions"]} == {
        "1.2.0": None, "1.1.0": None, "1.0.0": "CRITICAL"}
    assert p["versions"][0]["standing_text"] == P.GONE_WORDS

    held(record(gone, current=None, registry_removed=True))
    h = P.section_html(view())
    assert "The registry has replaced this package with a security notice (checked 2026-12-24)." in h
    assert "could be installed" not in h and h.count(P.GONE_WORDS) == 2 and "MEDIUM" not in h
    p = P.versions_payload(view())
    assert [e["tier"] for e in p["versions"]] == [None, None, "CRITICAL"]
    assert p["registry_note"].startswith("The registry has replaced this package with a security notice")


def test_a_withdrawn_release_no_advisory_names_gets_no_rating_even_with_a_current_one(on, held):
    held(record([entry("2.0.0"), entry("1.0.0", installable=False)]))
    by = {re.search(r'<span class="c">([^<]+)', r).group(1): r for r in rows(P.section_html(view()))}
    assert ">MEDIUM<" in by["2.0.0"] and "No longer on the registry" not in by["2.0.0"]
    assert "MEDIUM" not in by["1.0.0"] and "No longer on the registry; no public advisory" in by["1.0.0"]
    p = P.versions_payload(view())
    assert [e["tier"] for e in p["versions"]] == ["MEDIUM", None] and p["registry_note"] is None


@pytest.mark.parametrize("bad", ["2026-12-24\n", "2026-12-24 <b>", "24/12/2026", "", None, 20261224, "yesterday"])
def test_a_checked_date_that_is_not_a_date_is_never_shown(on, held, bad):
    held(record(MIXED, checked=bad))
    h = P.section_html(view())
    assert '<th class="reg">On the registry when checked (date not recorded)</th>' in h
    assert "Advisories read on" not in h and "<b>" not in h and "24/12" not in h and "yesterday" not in h
    assert P.versions_payload(view())["checked"] is None
    held(record(MIXED, current=None, checked=bad))
    assert "could be installed from npm when we checked (date not recorded)." in P.section_html(view())
    held(record(MIXED, current=None, registry_removed=True, checked=bad))
    assert "with a security notice (date not recorded)." in P.section_html(view())


def test_validators_do_not_let_a_trailing_newline_through():
    assert P.day("2026-12-24") == "2026-12-24"
    for bad in ("2026-12-24\n", "\n2026-12-24", "2026-12-24x", " 2026-12-24"):
        assert P.day(bad) is None
    e = entry("1.0.0", "unclear", ids=("MAL-2026-0001",), reason="cannot_tell\n")
    e["published"] = "2026-01-02\n"
    e["advisories"][0]["published"] = "2026-02-03\n"
    got = P._shown(record([e]), "LOW")[0]
    assert (got["published"], got["reason"], got["advisories"][0]["published"]) == (None, None, None)


def test_json_is_capped_and_every_reported_release_is_kept(on, held):
    many = ([entry(f"5.{i}.0") for i in range(400, 0, -1)]
            + [entry("1.0.3", "unclear", ids=("MAL-2026-0002",), reason="cannot_tell"),
               entry("1.0.2", "reported_vulnerable", ids=("GHSA-aaaa-bbbb-cccc",)),
               entry("1.0.1", "reported_compromised", ids=("MAL-2026-0001",)),
               entry("1.0.0")])
    held(record(many, current="1.0.0"))
    p = P.versions_payload(view())
    assert P.MAX_JSON_VERSIONS == 200 and len(p["versions"]) == 200
    assert p["truncated"] is True and p["versions_total"] == 404
    got = [e["version"] for e in p["versions"]]
    assert got[:2] == ["5.400.0", "5.399.0"]                          # still newest first
    assert got[-4:] == ["1.0.3", "1.0.2", "1.0.1", "1.0.0"]           # reported, current, unsettled kept
    assert "5.205.0" in got and "5.204.0" not in got
    h = P.section_html(view())
    assert "188 more releases in the JSON</a>" in h                   # counts what the JSON really holds
    held(record(MIXED))
    p = P.versions_payload(view())
    assert p["truncated"] is False and p["versions_total"] == 5

    reported = [entry(f"1.0.{i}", "reported_compromised", ids=("MAL-2026-0001",)) for i in range(250, 0, -1)]
    held(record([entry("2.0.0")] + reported + [entry("0.9.0")], current="2.0.0"))
    p = P.versions_payload(view())
    assert sum(e["standing"] == "reported_compromised" for e in p["versions"]) == 250
    assert p["truncated"] is True and p["versions_total"] == 252 and len(p["versions"]) == 250


def test_hostile_strings_are_escaped(on, held):
    bad = '1.0"><script>alert(1)</script>'
    hostile = [entry(bad, "reported_compromised", ids=('MAL-1"><img src=x onerror=1>',)),
               entry("2.0.0", published="<i>today</i>")]
    hostile[0]["advisories"][0]["published"] = "<b>2026</b>"
    rec = record(hostile, current=bad, package='demo"><script>alert(2)</script>')
    rec.update(registry="<npm>", checked="<svg onload=1>")
    held(rec)
    h = P.section_html(view(server_id='x"><script>alert(3)</script>'))
    for raw in ("<script", "<img", "<i>", "<b>", "<npm>", "<svg", 'alert(3)<'):
        assert raw not in h
    assert "1.0&quot;&gt;&lt;script&gt;alert(1)&lt;/script&gt;" in h
    assert "demo&quot;&gt;&lt;script&gt;" in h
    assert "MAL-1&quot;&gt;&lt;img" in h and "osv.dev" not in h       # an odd id is shown, never linked
    assert "Not recorded" in h and "Advisories read on" not in h      # an odd date is not echoed
    assert "/versions/x%22%3E%3Cscript%3Ealert%283%29%3C%2Fscript%3E" in h
    p = P.versions_payload(view())
    assert p["versions"][0]["advisories"][0] == {"id": 'MAL-1"><img src=x onerror=1>',
                                                 "kind": "compromise_report", "published": None, "url": None}


def test_payload_shape_and_tiers_follow_version_tier(on, held):
    p = P.versions_payload(view(tier="HIGH"))
    assert list(p) == ["schema", "package", "registry", "checked", "current", "registry_removed",
                       "registry_note", "listing_tier", "versions", "truncated", "versions_total",
                       "note", "method"]
    assert list(p["versions"][0]) == ["version", "published", "installable", "current", "standing",
                                      "standing_text", "reason", "tier", "advisories"]
    assert (p["schema"], p["package"], p["registry"], p["checked"]) == (
        "version_ratings/1", "demo-mcp", "npm", "2026-12-24")
    assert p["current"] == "2.0.0" and p["registry_removed"] is False and p["listing_tier"] == "HIGH"
    assert p["note"] == P.NOTE
    assert p["method"] == ("The listing's rating plus what public advisories say about each release. "
                           "Release code is not read, so two releases differ here only where a public "
                           "advisory says so.")
    assert [e["version"] for e in p["versions"]] == [e["version"] for e in MIXED]
    for got, src in zip(p["versions"], MIXED):
        assert got["tier"] == VR.version_tier(src["standing"], "HIGH")
        assert got["standing"] == src["standing"] and got["installable"] is src["installable"]
    assert [e["standing_text"] for e in p["versions"]] == [
        "No public advisory we read names this version",
        "A public advisory reports a vulnerability affecting this version",
        "A public advisory covers this package as a whole; it does not say whether this version is affected",
        "Reported as compromised in a public advisory",
        "No public advisory we read names this version"]
    assert {e["version"]: e["tier"] for e in p["versions"]} == {
        "2.0.0": "HIGH", "1.9.0": "HIGH", "1.8.0": None, "1.7.0": "CRITICAL", "1.6.0": "HIGH"}
    assert [e["current"] for e in p["versions"]] == [True, False, False, False, False]
    assert p["versions"][3]["advisories"] == [{
        "id": "MAL-2026-1234", "kind": "compromise_report", "published": "2026-02-03",
        "url": "https://osv.dev/vulnerability/MAL-2026-1234"}]
    assert p["versions"][2]["reason"] == "whole_package_claim"
    json.dumps(p)                                                     # plain JSON types only


def test_page_and_payload_agree_on_every_shown_tier(on, held):
    for tier in ("LOW", "MEDIUM", "HIGH", "CRITICAL"):
        p = {e["version"]: e["tier"] for e in P.versions_payload(view(tier=tier))["versions"]}
        for r in rows(P.section_html(view(tier=tier))):
            version = re.search(r'<span class="c">([^<]+)', r).group(1)
            shown = re.search(r"</span>(LOW|MEDIUM|HIGH|CRITICAL|Not settled)</span>", r).group(1)
            assert shown == (p[version] or "Not settled")


def test_none_of_the_words_public_pages_bans(on, held):
    texts = []
    for v in (view(), view(tier="CRITICAL"), view(status="unassessed", tier=None), view(held_back=True)):
        texts.append(P.section_html(v).lower())
        texts.append(json.dumps(P.versions_payload(v)).lower())
    held(record(MIXED, current=None, registry_removed=True))
    texts.append(P.section_html(view()).lower())
    for t in texts:
        assert t
        # the list tests/test_public_pages.py checks the whole page against, plus the bare word
        for w in ("known_threat", "untrusted", "malicious ", " unsafe", "certified", "guaranteed", "malicious"):
            assert w not in t


def test_section_sits_inside_the_real_page_without_breaking_its_bans(on, held):
    public = pytest.importorskip("app.public_pages")
    from datetime import datetime, timezone
    page = public.render_page({
        "server_id": "abc123", "name": "demo/server", "url": URL, "source": "npm",
        "description": "Reads your files.", "status": "scored", "tier": "CRITICAL", "evidence": 0.71,
        "axes": {"overall_risk": "CRITICAL"}, "scored_at": datetime.now(timezone.utc),
        "model_version": "v5", "trusted_cap": False, "held_back": False})
    whole = page.replace("</main>", P.section_html(view(tier="CRITICAL")) + "</main>").lower()
    for w in ("known_threat", "untrusted", "malicious ", " unsafe", "certified", "guaranteed"):
        assert w not in whole.replace("does not mean it is malicious", "")
