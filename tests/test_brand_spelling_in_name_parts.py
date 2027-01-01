"""The look-alike spelling check reads each part of a hyphenated owner or host label, as well as the whole."""
import pytest

import served_tier as S
import trust_gating_override as T

ESTABLISHED = {"overall_risk": "CRITICAL", "maintainer_trust": "ESTABLISHED"}


@pytest.mark.parametrize("url", ["https://github.com/micr0soft-tools/x", "https://g00gle-cloud.example.org/mcp",
                                 "https://github.com/my-paypa1/x", "https://my_paypa1.example.org/mcp"])
def test_a_part_spelled_like_a_brand_is_flagged(url):
    assert T.is_masquerade(url, "x")
    g = T.trust_gate(url, "x", ESTABLISHED)
    assert g["masquerade_flag"] and not g["trusted"]
    assert S.published_tier(url, "x", ESTABLISHED) == "CRITICAL"


@pytest.mark.parametrize("url", ["https://github.com/micr0soft/x", "https://github.com/micr0-soft/x"])
def test_the_whole_label_is_still_read(url):
    assert T.is_masquerade(url, "x")


@pytest.mark.parametrize("url", ["https://github.com/madeup-owner/x", "https://github.com/redis-tools/x",
                                 "https://github.com/google-maps-helper/x", "https://github.com/tools-4-u/x",
                                 "https://github.com/web3-tools/x", "https://slack-mcp.example.org/mcp",
                                 "https://github.com/some-owner/micr0soft-tools"])
def test_real_words_and_ordinary_names_are_not_flagged(url):
    assert not T.is_masquerade(url, "x")
