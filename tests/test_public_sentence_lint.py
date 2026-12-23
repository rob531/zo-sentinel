"""Tests for tools/public_sentence_lint.py (report-only wording lint; T-056, T-024, I-042).

Offline, deterministic, fixtures built inline or in tmp_path. The repo run asserts only that the tool
runs and writes a well-formed report, never that the repo's wording raises no flags.
Undo: delete this file and tools/public_sentence_lint.py.
"""
import importlib.util
import json
import pathlib

ROOT = pathlib.Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location("public_sentence_lint", ROOT / "tools" / "public_sentence_lint.py")
L = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(L)


def kinds(sentence):
    return sorted(f["kind"] for f in L.lint_sentence(sentence)[1])


def run_on(tmp_path, name, body):
    p = tmp_path / name
    if isinstance(body, bytes):
        p.write_bytes(body)
    else:
        p.write_text(body, encoding="utf-8")
    return L.run([str(p)], today="2026-12-23")


# ---- sentences that must trigger

def test_verdict_word_in_our_voice_is_flagged():
    cls, flags = L.lint_sentence("This server is malicious.")
    assert cls == "unclassified"
    assert {"verdict_word", "no_class", "undated_claim"} <= {f["kind"] for f in flags}
    assert flags[0]["word"] == "malicious" and flags[0]["direction"] == "accusing"


def test_all_clear_direction_is_flagged_too():
    assert "verdict_word" in kinds("The package is safe to install.")
    assert "all_clear_phrase" in kinds("Nothing found in this release.")


def test_undated_opinion_is_flagged_but_keeps_its_class():
    cls, flags = L.lint_sentence("AssayMark rated this server HIGH from its public listing.")
    assert cls == "stated_opinion"
    assert [f["kind"] for f in flags] == ["undated_claim"]


def test_attribution_does_not_excuse_a_verdict_word():
    cls, flags = L.lint_sentence("According to a vendor blog on 2026-11-02, the package is malicious.")
    assert cls == "attributed_report"
    assert [f["kind"] for f in flags] == ["verdict_word"]


def test_negated_verdict_word_gets_its_own_kind():
    assert kinds("A higher label does not mean the server is malicious.") .count("verdict_word_after_negation") == 1


def test_unnamed_placeholder_is_date_not_visible():
    assert "date_not_visible" in kinds("The server was observed with %s tools.")


def test_danger_class_in_template_is_flagged(tmp_path):
    r = run_on(tmp_path, "page.html", '<p class="badge badge-danger">Rated HIGH on 2026-12-01 from its listing; '
                                      'the server was not connected to.</p>')
    assert r["flags_by_kind"] == {"danger_styling": 1}


# ---- negative controls: must NOT trigger

def test_dated_observation_raises_nothing():
    cls, flags = L.lint_sentence("Observed on 2026-12-20: the server's tool list contained 14 tools.")
    assert (cls, flags) == ("dated_observation", [])


def test_attributed_dated_report_raises_nothing():
    cls, flags = L.lint_sentence("The registry stated on 3 December 2026 that version 1.4.2 of the package "
                                 "was withdrawn.")
    assert (cls, flags) == ("attributed_report", [])


def test_dated_opinion_with_placeholder_date_raises_nothing():
    cls, flags = L.lint_sentence("As of {scored_at}, AssayMark rated {name} {tier} from its public listing; "
                                 "its code was not read and it was not connected to.")
    assert (cls, flags) == ("stated_opinion", [])


def test_verdict_word_inside_quote_marks_is_not_flagged():
    cls, flags = L.lint_sentence('The listing says: "A safe and trusted server for reading your mail every day".')
    assert (cls, flags) == ("quote", [])


def test_interface_text_and_questions_are_not_claims():
    for s in ("Search by name or paste a repository link.", "Is this server listed?", "Copy link", "Sign in"):
        assert L.lint_sentence(s) == (None, [])


def test_words_inside_paths_and_identifiers_do_not_trigger():
    assert L.lint_sentence("See /threat-intel and https://example.org/safe/clean for the page list.") == (None, [])
    assert L.lint_sentence("The value of {trusted_cap} is shown beside the label.") == (None, [])


def test_python_logs_docstrings_and_regex_sources_are_skipped(tmp_path):
    src = '''"""This server is malicious and unsafe."""
import logging, re
log = logging.getLogger(__name__)
PAT = re.compile("the server is dangerous and fake")

def f(x):
    """The package is a scam."""
    log.warning("the server is malicious and that is bad")
    return x
'''
    r = run_on(tmp_path, "mod.py", src)
    assert r["status"] == "no_flags_in_what_was_read" and r["totals"]["flags"] == 0
    assert r["files"][0]["strings_skipped"] == {"docstring": 2, "log_call": 1, "regex_source": 1}


# ---- file reading

def test_python_fstring_and_concatenation_are_read_as_one_sentence(tmp_path):
    src = ('def page(view):\n'
           '    a = f"As of {view.scored_at}, AssayMark rated {view.name} {view.tier} from its public listing."\n'
           '    b = "<p>The server " + view.name + " is unsafe to use today.</p>"\n'
           '    return a + b\n')
    r = run_on(tmp_path, "render.py", src)
    assert r["server_claims_by_class"]["stated_opinion"] == 1
    assert r["flags_by_kind"] == {"no_class": 1, "undated_claim": 1, "verdict_word": 1}
    assert {f["line"] for f in r["flags"]} == {3}
    assert r["status"] == "flags_raised"


def test_html_skips_script_and_reads_jinja_dates(tmp_path):
    body = ('<html><script>var s = "this server is malicious";</script>'
            '<p>Seen on {{ row.observed_at }}: the listing for {{ row.name }} contained a tool named '
            '<code>send</code>.</p>{% if x %}<p>The server is trusted.</p>{% endif %}</html>')
    r = run_on(tmp_path, "t.html", body)
    assert r["server_claims_by_class"]["dated_observation"] == 1
    assert [f["word"] for f in r["flags"] if f["kind"] == "verdict_word"] == ["trusted"]


# ---- broken input lands on incomplete, never on the no-flags status

def test_broken_inputs_are_incomplete(tmp_path):
    (tmp_path / "broken.py").write_text("def f(:\n    return 'the server is malicious'\n", encoding="utf-8")
    (tmp_path / "broken.json").write_text('{"a": "the server is', encoding="utf-8")
    (tmp_path / "binary.html").write_bytes(b"\xff\xfe\x00\x01<p>the server is fine</p>")
    (tmp_path / "empty.txt").write_bytes(b"")
    (tmp_path / "page.js").write_text("var a = 1;", encoding="utf-8")
    r = L.run([str(tmp_path), str(tmp_path / "missing.html")], today="2026-12-23")
    by = {pathlib.Path(f["path"]).name: f["status"] for f in r["files"]}
    assert by == {"broken.py": "incomplete", "broken.json": "incomplete", "binary.html": "incomplete",
                  "empty.txt": "incomplete", "page.js": "not_read", "missing.html": "incomplete"}
    assert r["status"] == "incomplete" and r["totals"]["files_read"] == 0
    assert len(r["not_read"]) == 6


def test_one_unread_file_keeps_the_whole_run_incomplete(tmp_path):
    (tmp_path / "ok.txt").write_text("Observed on 2026-12-20: the server listed 3 tools.", encoding="utf-8")
    (tmp_path / "bad.py").write_text("x = (", encoding="utf-8")
    r = L.run([str(tmp_path)], today="2026-12-23")
    assert r["totals"]["flags"] == 0 and r["status"] == "incomplete"


def test_no_flags_report_never_reads_as_all_clear(tmp_path):
    r = run_on(tmp_path, "ok.txt", "Observed on 2026-12-20: the server listed 3 tools.")
    assert r["status"] == "no_flags_in_what_was_read"
    assert "not an all-clear" in r["status_note"] and r["limits"]
    blob = json.dumps({k: r[k] for k in ("status", "status_note", "what_this_is")}).lower()
    for word in ("pass", "clean", "safe", "compliant"):
        assert word not in blob


def test_flag_cap_counts_everything(tmp_path):
    p = tmp_path / "many.txt"
    p.write_text("\n\n".join("The server is unsafe." for _ in range(10)), encoding="utf-8")
    r = L.run([str(p)], today="2026-12-23", max_flags=4)
    assert r["totals"]["flags"] == 30 and r["totals"]["flags_listed"] == 4
    assert r["totals"]["flags_not_listed_over_cap"] == 26


# ---- the tool runs on this repo (no claim about what it finds)

def test_cli_runs_on_the_repo_and_writes_a_report(tmp_path, capsys):
    out = tmp_path / "sub" / "report.json"
    targets = [str(ROOT / "app" / "public_pages.py"), str(ROOT / "app" / "static" / "landing.html")]
    assert L.main(targets + ["--out", str(out), "--date", "2026-12-23"]) == 0
    r = json.loads(out.read_text(encoding="utf-8"))
    assert r["tool"] == "public_sentence_lint" and r["run_on"] == "2026-12-23"
    assert r["status"] in ("incomplete", "flags_raised", "no_flags_in_what_was_read")
    assert r["totals"]["files_named"] == 2 and r["totals"]["sentences_read"] > 0
    assert sum(r["flags_by_kind"].values()) == r["totals"]["flags"]
    assert "status=" in capsys.readouterr().out
