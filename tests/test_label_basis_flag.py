"""LABEL_BASIS: what each axis label rests on. Off by default; switching it on changes no label or tier."""
from datetime import datetime, timedelta, timezone

from app import mcp_endpoint as M, public_pages as P


def _view(**kw):
    v = {"server_id": "abc", "name": "demo", "url": None, "source": "github", "description": "A demo server that lists files.",
         "status": "scored", "tier": "HIGH", "evidence": 0.61,
         "axes": {"overall_risk": "HIGH", "auth_strength": "STRONG", "capability_breadth": "UNKNOWN",
                  "maintainer_trust": "UNKNOWN_AUTHOR"},
         "axis_evidence": {"auth_strength": "Observed on 2026-12-20: the endpoint asks for OAuth sign-in (passive check, no login attempted)"},
         "scored_at": datetime.now(timezone.utc) - timedelta(days=3), "model_version": "v5",
         "trusted_cap": False, "held_back": False}
    v.update(kw)
    return v


def test_off_by_default_page_and_answer_are_untouched(monkeypatch):
    monkeypatch.delenv("LABEL_BASIS", raising=False)
    assert P.axis_basis(_view()) == {}
    page, ans = P.render_page(_view()), M.assessment_payload(_view())
    assert "Rests on:" not in page and "No answer held:" not in page and "axis_basis" not in ans
    for off in ("0", "", "true", "yes", "on"):      # only the exact value 1 switches it on
        monkeypatch.setenv("LABEL_BASIS", off)
        assert P.axis_basis(_view()) == {}


def test_on_adds_lines_and_changes_no_label(monkeypatch):
    v = _view()
    monkeypatch.delenv("LABEL_BASIS", raising=False)
    before_page, before = P.render_page(v), M.assessment_payload(v)
    monkeypatch.setenv("LABEL_BASIS", "1")
    page, ans = P.render_page(v), M.assessment_payload(v)
    b = P.axis_basis(v)
    assert b["auth_strength"]["basis"] == "OBSERVED" and "our own passive check" in b["auth_strength"]["line"]
    assert b["capability_breadth"]["basis"] == "NOT_SEEN"
    assert b["capability_breadth"]["unknown_reason"] in ("COULD_NOT_SEE", "LOOKED_AND_ABSENT", "NOT_APPLICABLE", "NOT_YET_EXPECTED")
    assert b["maintainer_trust"]["line"].startswith("No answer held:")
    assert "overall_risk" not in b                    # the six rated axes only
    assert "Rests on: seen by our own passive check." in page and "No answer held:" in page
    # every existing answer field is identical; only axis_basis is new
    assert {k: x for k, x in ans.items() if k != "axis_basis"} == before
    assert ans["tier"] == before["tier"] and ans["axes"] == before["axes"]
    # the new line carries the read date; the older "Observed on ...: read from the public listing"
    # line is gone from the six rated rows while the switch is on, and back when it is off
    day = v["scored_at"].strftime("%Y-%m-%d")
    assert "No answer held: " in page and f" Read {day}.</div>" in page
    old_line = f"Observed on {day}: read from the public listing."
    assert before_page.count(old_line) == 3 and page.count(old_line) == 1    # only the Overall row keeps it
    import re
    strip = lambda h: re.sub(r'<div class="help">(Rests on|No answer held|Observed on)[^<]*</div>', "", h)
    assert strip(page) == strip(before_page)


def test_older_line_never_sits_beside_our_own_check_or_a_registry_proof():
    from datetime import datetime, timezone
    from app import rating_explain as X
    ts = datetime(2026, 12, 20, tzinfo=timezone.utc)
    assert X.observed_line(ts, "Observed: the endpoint asks for sign-in (passive check, no login attempted)") == ""
    assert X.observed_line(ts, "Observed on 2026-12-19: the endpoint asks for sign-in") == ""
    assert X.observed_line(ts, "Publisher proved control of example.com to list in the official MCP Registry") == ""
    # controls: listing-derived labels keep their dated line
    assert X.observed_line(ts, "From the listing's stated sign-in method: oauth") == "Observed on 2026-12-20: read from the public listing."
    assert X.observed_line(ts, None) == "Observed on 2026-12-20: read from the public listing."


def test_on_but_nothing_to_say_for_hidden_or_unassessed(monkeypatch):
    monkeypatch.setenv("LABEL_BASIS", "1")
    for v in (_view(held_back=True), _view(status="pending"), _view(axes={})):
        assert P.axis_basis(v) == {}
        P.render_page(v)
        assert "axis_basis" not in M.assessment_payload(v)
    # broken evidence shapes never raise and never read as an answer
    b = P.axis_basis(_view(axis_evidence="junk", rating_evidence=[1, 2], scored_at=None))
    assert b["capability_breadth"]["basis"] == "NOT_SEEN"


def test_a_label_read_from_a_bare_name_is_not_presented_as_a_check(monkeypatch):
    """The lines say the same as the evidence count, with the Unrated display on or off."""
    import rating_evidence as R
    monkeypatch.setenv("LABEL_BASIS", "1")
    labels = {"overall_risk": "MEDIUM", "auth_strength": "UNKNOWN", "capability_breadth": "BROAD",
              "data_sensitivity": "SENSITIVE", "maintainer_trust": "UNKNOWN_AUTHOR"}
    bare = R.assess(labels, "demo", "demo", R.PACKAGE)
    said = R.assess(labels, "Places trades in a brokerage account.", "demo", R.PACKAGE)
    assert bare["count"] == 0 and said["count"] == 2
    for key in ("rating_evidence", "basis_evidence"):
        b = P.axis_basis(_view(axes=labels, tier="MEDIUM", axis_evidence={}, **{key: bare}))
        for axis in ("capability_breadth", "data_sensitivity"):
            assert b[axis]["line"].startswith("Read from the listing's name alone") and "Rests on" not in b[axis]["line"]
        assert b["maintainer_trust"]["line"].startswith("No answer held:")
        b = P.axis_basis(_view(axes=labels, tier="MEDIUM", axis_evidence={}, **{key: said}))
        assert b["capability_breadth"]["line"].startswith("Rests on: read from the public listing text")
    page = P.render_page(_view(axes=labels, tier="MEDIUM", axis_evidence={}, basis_evidence=bare))
    assert "Read from the listing&#x27;s name alone" in page or "Read from the listing's name alone" in page


def test_a_listed_publisher_counted_as_checked_does_not_read_as_no_answer(monkeypatch):
    """rating_view.evidence_from counts the maintainer axis for a publisher on our list; the page
    line must say the same, and nothing changes for any other listing."""
    monkeypatch.setenv("LABEL_BASIS", "1")
    labels = {"overall_risk": "MEDIUM", "auth_strength": "UNKNOWN", "capability_breadth": "BROAD",
              "data_sensitivity": "SENSITIVE", "maintainer_trust": "UNKNOWN_AUTHOR"}
    b = P.axis_basis(_view(axes=labels, tier="MEDIUM", axis_evidence={}, cap_basis="publisher"))
    assert b["maintainer_trust"]["line"].startswith("Counted as checked: the publisher is on our list")
    assert b["auth_strength"]["line"].startswith("No answer held:")
    for basis in (None, "model_estimate"):
        b = P.axis_basis(_view(axes=labels, tier="MEDIUM", axis_evidence={}, cap_basis=basis))
        assert b["maintainer_trust"]["line"].startswith("No answer held:")
    answered = dict(labels, maintainer_trust="ESTABLISHED")
    b = P.axis_basis(_view(axes=answered, tier="MEDIUM", axis_evidence={}, cap_basis="publisher"))
    assert b["maintainer_trust"]["line"].startswith("Rests on:")


def test_a_label_read_from_a_few_words_does_not_claim_to_rest_on_the_listing_text(monkeypatch):
    """Only the line changes: the label, the basis value and the evidence count stay as they were."""
    import rating_evidence as R
    monkeypatch.setenv("LABEL_BASIS", "1")
    labels = {"overall_risk": "LOW", "auth_strength": "STRONG", "capability_breadth": "NARROW",
              "data_sensitivity": "PUBLIC", "maintainer_trust": "UNKNOWN_AUTHOR"}
    seen = {"auth_strength": "Observed on 2026-12-20: the endpoint asks for OAuth sign-in (passive check, no login attempted)"}

    def view(desc):
        return _view(axes=labels, tier="LOW", description=desc, axis_evidence=seen,
                     rating_evidence=R.assess(labels, desc, "demo", R.OPEN, own_checks=["auth_strength"]))
    full, thin = view("Reads the weather forecast for a city."), view("MCP server")
    a, b = P.axis_basis(full), P.axis_basis(thin)
    for axis in ("capability_breadth", "data_sensitivity"):
        assert a[axis]["line"].startswith("Rests on: read from the public listing text")
        assert b[axis]["line"].startswith("Read from a listing text of only a few words")
        assert "do not count" not in b[axis]["line"]        # the page counts this axis as checked
        assert (b[axis]["basis"], b[axis]["unknown_reason"]) == (a[axis]["basis"], a[axis]["unknown_reason"])
    assert b["auth_strength"] == a["auth_strength"]         # our own check does not rest on the text
    assert b["maintainer_trust"] == a["maintainer_trust"]   # no answer held, as before
    assert thin["rating_evidence"] == full["rating_evidence"]
    x, y = M.assessment_payload(full), M.assessment_payload(thin)
    assert x["tier"] == y["tier"] and x["axes"] == y["axes"]
    assert "Rests on: read from the public listing text" not in P.render_page(thin)


def test_which_descriptions_are_thin():
    for d in ("MCP server", "Bluebeam MCP releases", "https://tiny-ser-mcp.deno.dev/sse"):
        assert P.thin_description(d), d
    for d in ("", None, "Monte Carlo Path Tracer", "Reads the weather forecast for a city.",
              "\u901a\u8fc7\u56fe\u50cf\u63a2\u7d22\u5185\u5fc3\u4e16\u754c"):
        assert not P.thin_description(d), d
