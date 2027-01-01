import pytest
from url_host_match import host_is, hostname_of


@pytest.mark.parametrize("url,dom", [
    ("https://github.com/o/n", "github.com"),
    ("https://www.github.com/o/n", "github.com"),
    ("github.com/o/n", "github.com"),
    ("https://www.npmjs.com/package/x", "npmjs.com"),
    ("https://registry.npmjs.org/x", "npmjs.org"),
    ("https://pypi.org/project/x", "pypi.org"),
])
def test_legit_hosts_accepted(url, dom):
    assert host_is(url, dom)


@pytest.mark.parametrize("url,dom", [
    ("https://evil-github.com/o/n", "github.com"),
    ("https://github.com.evil.io/o/n", "github.com"),
    ("https://evil.io/github.com/o/n", "github.com"),
    ("https://evil.io/?u=npmjs.com", "npmjs.com"),
    ("https://notnpmjs.org/x", "npmjs.org"),
    ("", "github.com"),
    (None, "github.com"),
])
def test_lookalikes_rejected(url, dom):
    assert not host_is(url, dom)


def test_hostname_of_bad_input():
    assert hostname_of("http://[bad") == ""
