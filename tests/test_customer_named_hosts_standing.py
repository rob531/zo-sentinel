"""A host whose left-most label a cloud customer chose is the customer's, so it carries no publisher
standing. The vendor's own exact host, on any path, and every other vendor host keep theirs."""
import pytest

import served_tier as S
import trust_gating_override as T

LABELS = {"overall_risk": "CRITICAL", "maintainer_trust": "UNKNOWN_AUTHOR"}


def tier(host, path="mcp"):
    return S.published_tier(f"https://{host}/{path}", "x", LABELS)


@pytest.mark.parametrize("host", [
    "madeup.storage.googleapis.com", "madeup.cloudapp.azure.com", "madeup.westeurope.cloudapp.azure.com",
    "madeup.openai.azure.com", "madeup.documents.azure.com", "madeup.vault.azure.net"])
def test_customer_named_host_has_no_publisher_standing(host):
    assert tier(host) == "CRITICAL"
    assert not T.trust_gate(f"https://{host}/mcp", "x", {})["trusted"]


@pytest.mark.parametrize("suffix", T.CUSTOMER_NAMED_SUFFIXES)
def test_the_vendors_exact_host_keeps_standing(suffix):
    assert tier(suffix.lstrip(".")) == "MEDIUM"


def test_the_vendors_hosted_server_on_its_exact_host_keeps_standing():
    g = T.trust_gate("https://storage.googleapis.com/madeup/mcp", "Madeup Storage (official hosted)", LABELS, "curated_hosted")
    assert g["trust_basis"] == "verified_publisher:host" and g["published_overall_risk"] == "MEDIUM"


@pytest.mark.parametrize("host", ["learn.microsoft.com", "management.azure.com", "bigquery.googleapis.com",
                                  "mcp.stripe.com", "docs.databricks.com", "accounts.cloud.databricks.com",
                                  "dev.azure.com", "azure.com", "notstorage.googleapis.com"])
def test_other_vendor_hosts_keep_standing(host):
    assert tier(host) == "MEDIUM"


def test_shared_platform_hosts_are_unchanged():
    assert tier("madeup.workers.dev") == tier("madeup.blob.core.windows.net") == "CRITICAL"
