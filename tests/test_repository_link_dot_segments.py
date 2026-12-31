"""A repository link's owner is read only from a plain path. A path with a dot segment opens a different
page from the one its first part names, so it names no owner."""
import pytest

import served_tier as S
import trust_gating_override as T

LABELS = {"overall_risk": "CRITICAL", "maintainer_trust": "UNKNOWN_AUTHOR"}


@pytest.mark.parametrize("url", [
    "https://github.com/microsoft/../madeup-owner/tool", "https://github.com/microsoft/%2e%2e/madeup-owner/tool",
    "https://github.com/microsoft/.%2E/madeup-owner/tool", "https://github.com/microsoft/x/../../madeup-owner/tool",
    "https://github.com/microsoft/..\\madeup-owner/tool", "github.com/microsoft/../madeup-owner/tool",
    "https://github.com/microsoft/./tool"])
def test_path_with_a_dot_segment_names_no_owner(url):
    assert T.github_org(url) is None
    assert S.published_tier(url, "tool", LABELS) == "CRITICAL"
    assert not T.trust_gate(url, "tool", {})["trusted"]


@pytest.mark.parametrize("url", ["https://github.com/microsoft/tool", "https://github.com/microsoft/tool.git",
                                 "https://github.com/microsoft/.github", "https://github.com/microsoft/a..b",
                                 "https://github.com/microsoft/tool/tree/main/src?x=../y"])
def test_plain_paths_are_unchanged(url):
    assert T.github_org(url) == "microsoft"
    assert S.published_tier(url, "tool", LABELS) == "MEDIUM"


def test_ordinary_owner_is_unchanged():
    assert S.published_tier("https://github.com/madeup-owner/tool", "tool", LABELS) == "CRITICAL"


def test_look_alike_owner_stays_flagged_when_the_path_has_a_dot_segment():
    assert T.is_masquerade("https://github.com/micr0soft/./tool", "tool")
    assert T.is_masquerade("https://github.com/madeup-owner/../micr0soft/tool", "tool")
    assert not T.is_masquerade("https://github.com/micr0soft/../madeup-owner/tool", "tool")
