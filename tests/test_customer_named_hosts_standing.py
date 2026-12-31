"""A host name a cloud customer picks shows who hosts the server, not who publishes it, so it carries no
publisher standing. The vendor's own hosts keep theirs."""
import pytest

import served_tier as S
import trust_gating_override as T
import verified_host_suffix_ratchet as ratchet

LABELS = {"overall_risk": "CRITICAL", "maintainer_trust": "UNKNOWN_AUTHOR"}


def tier(host):
    return S.published_tier(f"https://{host}/mcp", "x", LABELS)


@pytest.mark.parametrize("host", [
    "madeup.storage.googleapis.com", "storage.googleapis.com", "madeup.cloudapp.azure.com",
    "madeup.westeurope.cloudapp.azure.com", "madeup.openai.azure.com", "madeup.documents.azure.com",
    "madeup.vault.azure.net", "madeup.cloud.databricks.com", "prod-1.westus.logic.azure.com",
    "madeup.cognitiveservices.azure.com"])
def test_customer_named_host_has_no_publisher_standing(host):
    assert tier(host) == "CRITICAL"
    assert not T.trust_gate(f"https://{host}/mcp", "x", {})["trusted"]


@pytest.mark.parametrize("host", ["learn.microsoft.com", "management.azure.com", "bigquery.googleapis.com",
                                  "mcp.stripe.com", "docs.databricks.com", "azure.com", "notstorage.googleapis.com"])
def test_vendor_hosts_keep_standing(host):
    assert tier(host) == "MEDIUM"


def test_shared_platform_host_is_unchanged():
    assert tier("madeup.workers.dev") == "CRITICAL"


def test_no_known_customer_namespace_is_verified():
    for namespace in ratchet.KNOWN_TENANT_PROVISIONABLE:
        assert not T._host_verified("madeup." + namespace), namespace
