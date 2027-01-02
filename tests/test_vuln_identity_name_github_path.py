import pytest
from vuln_identity import server_identities


@pytest.mark.parametrize("name,key", [
    ("github.com/o/r", "repo:github.com/o/r"),
    ("https://github.com/o/r", "repo:github.com/o/r"),
    ("o/r", "repo:github.com/o/r"),
    # a path prefix before an exact github.com segment keys the real repo (regressed in #22463)
    ("mcp/github.com/owner/repo", "repo:github.com/owner/repo"),
    ("a/b/GitHub.com/Owner/Repo", "repo:github.com/owner/repo"),
    ("mcp/www.github.com/owner/repo", "repo:github.com/owner/repo"),
    ("  o/r  ", "repo:github.com/o/r"),
    # github.com inside a repo name is not a host (the #22463 fix, kept)
    ("alice/github.com-mcp", "repo:github.com/alice/github.com-mcp"),
])
def test_name_repo_key(name, key):
    assert key in server_identities(None, name)


def test_path_prefixed_name_has_no_wrong_key():
    assert "repo:github.com/mcp/github.com" not in server_identities(None, "mcp/github.com/owner/repo")


def test_lookalike_segment_is_not_a_host():
    ids = server_identities(None, "x/evil-github.com/owner/repo")
    assert "repo:github.com/owner/repo" not in ids
