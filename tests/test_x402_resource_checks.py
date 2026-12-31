"""Two-pole proof for tools/x402_resource_checks.py (track x402_resource_method_checks).

Each check is shown on one known-good and one known-bad document, so a check that always answers PASS
(or always FAIL) is caught. Hermetic: no network, no database, nothing paid.
"""
import json

from tools import x402_resource_checks as X

BASE_USDC = "0x833589fCD6eDb6E08f4c7C32D4f71b54bdA02913"
SEPOLIA_USDC = "0x036CbD53842c5426634e7929541eC2318f3dCF7e"
PAYEE = "0x38134a7F97636E26365Fb17405566595B917a341"
OTHER = "0x1111111111111111111111111111111111111111"


def good(**kw):
    d = {"x402Version": 1, "payment": {"scheme": "exact", "network": "base", "asset": BASE_USDC,
                                       "decimals": 6, "payTo": PAYEE},
         "accepts": [{"scheme": "exact", "network": "base", "asset": BASE_USDC, "payTo": PAYEE,
                      "maxAmountRequired": "10000"}]}
    d.update(kw)
    return json.dumps(d)


def verdict(text, check):
    return X.run_checks(text)["checks"][check]["result"]


# --- check 1: challenge_parsable ------------------------------------------------------------------
def test_parsable_good_and_bad():
    assert verdict(good(), "challenge_parsable") == X.PASS
    assert verdict(good(x402Version=7), "challenge_parsable") == X.FAIL          # bad version
    no_payee = json.dumps({"x402Version": 2, "accepts": [{"network": "base", "asset": BASE_USDC}]})
    assert verdict(no_payee, "challenge_parsable") == X.FAIL                       # challenge lacks payee


def test_discovery_list_and_cut_off_text_are_unknown_not_fail():
    assert verdict(json.dumps({"version": 1, "resources": ["https://x.example/v1/a"]}), "challenge_parsable") == X.UNKNOWN
    cut = good()[:60]                                                              # not valid JSON
    r = X.run_checks(cut)
    assert r["partial"] and r["checks"]["challenge_parsable"]["result"] != X.PASS


# --- check 2: payee_price_equal -------------------------------------------------------------------
def test_payee_price_good_and_bad():
    assert verdict(good(), "payee_price_equal") == X.PASS
    other_payee = json.loads(good())
    other_payee["accepts"][0]["payTo"] = OTHER                                     # challenge pays someone else
    r = X.run_checks(json.dumps(other_payee))["checks"]["payee_price_equal"]
    assert r["result"] == X.FAIL and "payee differs" in r["why"]
    bad_addr = json.loads(good())
    bad_addr["payment"]["payTo"] = "0x1234"
    assert verdict(json.dumps(bad_addr), "payee_price_equal") == X.FAIL           # malformed payee


def test_price_mismatch_and_case_only_payee_difference():
    d = json.loads(good())
    d["payment"]["price"] = "0.02"                                                 # 20000 atomic vs 10000
    assert verdict(json.dumps(d), "payee_price_equal") == X.FAIL
    d["payment"]["price"] = "$0.01"                                                # 10000 atomic: equal
    assert verdict(json.dumps(d), "payee_price_equal") == X.PASS
    d["accepts"][0]["payTo"] = PAYEE.lower()                                       # checksum casing is not a different payee
    assert verdict(json.dumps(d), "payee_price_equal") == X.PASS


def test_one_source_is_unknown_and_other_network_is_not_compared():
    one = json.dumps({"x402Version": 2, "accepts": [{"network": "eip155:8453", "asset": BASE_USDC, "payTo": PAYEE}]})
    assert verdict(one, "payee_price_equal") == X.UNKNOWN
    multi = json.loads(good())
    multi["accepts"].append({"network": "solana", "asset": X._USDC["solana"], "payTo": "7" * 40,
                             "maxAmountRequired": "10000"})                        # a Solana payee legitimately differs
    assert verdict(json.dumps(multi), "payee_price_equal") == X.PASS


# --- check 3: network_asset_known -----------------------------------------------------------------
def test_network_asset_good_and_bad():
    assert verdict(good(), "network_asset_known") == X.PASS
    caip = json.dumps({"x402Version": 2, "accepts": [{"network": "eip155:8453", "asset": BASE_USDC.lower(), "payTo": PAYEE}]})
    assert verdict(caip, "network_asset_known") == X.PASS                          # v2 CAIP-2 id, any address casing
    wrong_net = json.loads(good())
    wrong_net["accepts"][0]["network"] = "polygon"                                 # Base USDC asked on Polygon
    assert verdict(json.dumps(wrong_net), "network_asset_known") == X.FAIL
    typo = json.loads(good())
    typo["accepts"][0]["asset"] = SEPOLIA_USDC[:20] + "6" + SEPOLIA_USDC[20:]      # the real malformed asset found live
    assert verdict(json.dumps(typo), "network_asset_known") == X.FAIL


def test_unlisted_network_or_symbol_asset_is_unknown_not_fail():
    odd = json.dumps({"x402Version": 2, "accepts": [{"network": "xrpl:0", "asset": "USDC", "payTo": "rPEPPER7kfTD9w2To4CQk6UCfuHM9c6GDY"}]})
    assert verdict(odd, "network_asset_known") == X.UNKNOWN
    sym = json.loads(good())
    sym["payment"]["asset"] = sym["accepts"][0]["asset"] = "USDC"
    assert verdict(json.dumps(sym), "network_asset_known") == X.UNKNOWN


# --- the table: every operator appears, worst verdict wins ----------------------------------------
def test_table_covers_every_operator_and_worst_wins():
    bad = json.loads(good())
    bad["accepts"][0]["payTo"] = OTHER
    rows = [{"operator": "a.example", "origin": "x.a.example", "served_text_first_1500_chars": good()},
            {"operator": "a.example", "origin": "y.a.example", "served_text_first_1500_chars": json.dumps(bad)},
            {"operator": "b.example", "origin": "b.example", "served_text_first_1500_chars": ""}]
    t = X.table(rows)
    assert t["operators"] == 2 and t["documents"] == 3
    by = {r["operator"]: r for r in t["rows"]}
    assert by["a.example"]["verdict"]["payee_price_equal"] == X.FAIL
    assert set(by["b.example"]["verdict"].values()) == {X.UNKNOWN}
    assert t["operators_checked"] == 1


def test_never_raises_on_junk():
    for junk in (None, "", "<html>", "[]", "null", '{"payment": 5}', '{"accepts": "x"}', "\ufeff{}"):
        assert set(X.run_checks(junk)["checks"]) == set(X.CHECKS)
