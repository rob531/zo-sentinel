#!/usr/bin/env python3
"""x402_resource_checks.py -- read a paid (x402) resource's declared payment terms and say what is wrong.

WHY (track x402_resource_method_checks, spawned by v8_lifecycle)
----------------------------------------------------------------
Paid x402 resources are rated, if at all, by the seven-axis method made for MCP listings. Nothing compared
the price, payee address and network a service declares with what its payment challenge asks for. For the
person or agent about to pay, that comparison is the whole risk: a payee that differs between the manifest
and the challenge, a malformed address, or an asset on the wrong network sends money somewhere it was not
meant to go. 0 files in tools/, app/ or harvest/ read a challenge before this one.

WHAT IT DOES -- pure functions over SAVED text. No network, no payment, no database, no rating written.
Three checks, each answering PASS / FAIL / UNKNOWN and never collapsing one into another:

  challenge_parsable   the document declares x402Version 1 or 2 and a payment requirement (a `payment`
                       block, `accepts[]`, or flat payTo/pay_to + network) that names network, payee and,
                       for a challenge, asset too (a missing amount leaves the price UNKNOWN). A document cut off mid-way (the saved copies
                       hold the first 1,500 characters) is read tolerantly and marked `partial`; a bare
                       list of resources carries no terms. Whatever is not shown is UNKNOWN, never PASS.
  payee_price_equal    every pair of requirements that name the SAME network agree on payee and on the
                       price. PASS needs at least one comparable pair; a malformed payee or any
                       disagreement is FAIL; one source only is UNKNOWN (nothing to compare it with).
  network_asset_known  network is one this table knows and the asset is the reference stablecoin for it.
                       A known stablecoin address declared on a different network is FAIL (the amount
                       would be asked in a token that does not exist there). A network or asset outside
                       the table, or an asset named by symbol, is UNKNOWN: other tokens are legitimate, just unchecked.

Per operator the verdict of a check is FAIL if any of its documents FAIL, else PASS if any PASS, else
UNKNOWN. A FAIL is a lead for the rating judge, not a rating: nothing here moves a score.

LIMIT: the checks compare what a service declares with itself. A live 402 challenge is not fetched (that
is contact with the operator); wire it to a recorded challenge by passing it as another document.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any, Iterable

PASS, FAIL, UNKNOWN = "PASS", "FAIL", "UNKNOWN"
CHECKS = ("challenge_parsable", "payee_price_equal", "network_asset_known")

# alias -> canonical key. Both the v1 name and the v2 CAIP-2 id are the same network.
_NETWORKS = {
    "base": "base", "eip155:8453": "base",
    "base-sepolia": "base-sepolia", "eip155:84532": "base-sepolia",
    "polygon": "polygon", "eip155:137": "polygon",
    "avalanche": "avalanche", "eip155:43114": "avalanche",
    "avalanche-fuji": "avalanche-fuji", "eip155:43113": "avalanche-fuji",
    "ethereum": "ethereum", "eip155:1": "ethereum",
    "arbitrum": "arbitrum", "eip155:42161": "arbitrum",
    "optimism": "optimism", "eip155:10": "optimism",
    "solana": "solana", "solana:5eykt4usfv8p8njdtrepy1vzqkqzkvdp": "solana",
    "solana-devnet": "solana-devnet", "solana:etwtrabzayq6imfeykouru166vu2xqa1": "solana-devnet",
}
# Reference USDC per network (lowercase for 0x addresses; base58 is case-sensitive and kept as is).
_USDC = {
    "base": "0x833589fcd6edb6e08f4c7c32d4f71b54bda02913",
    "base-sepolia": "0x036cbd53842c5426634e7929541ec2318f3dcf7e",
    "polygon": "0x3c499c542cef5e3811e1192ce70d8cc03d5c3359",
    "avalanche": "0xb97ef9ef8734c71904d8002f8b6bc66dd9c48a6e",
    "avalanche-fuji": "0x5425890298aed601595a70ab815c96711a31bc65",
    "ethereum": "0xa0b86991c6218b36c1d19d4a2e9eb0ce3606eb48",
    "arbitrum": "0xaf88d065e77c8cc2239327c5edb3a432268e5831",
    "optimism": "0x0b2c639c533813f4aa9d7837caf62653d097ff85",
    "solana": "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v",
    "solana-devnet": "4zMMC9srt5Ri5X14GAgXhaHii3GnPAEERYPJgZJDncDU",
}
_ALL_USDC = {v.lower() if v.startswith("0x") else v: k for k, v in _USDC.items()}
_EVM = re.compile(r"^0x[0-9a-fA-F]{40}$")
_B58 = re.compile(r"^[1-9A-HJ-NP-Za-km-z]{32,44}$")
_KEYS = {"payto": "payee", "pay_to": "payee", "network": "network", "chain": "network", "asset": "asset",
         "maxamountrequired": "atomic", "amount": "atomic", "price": "price", "decimals": "decimals"}


def norm_network(v: Any) -> str | None:
    return _NETWORKS.get(str(v or "").strip().lower()) if v else None


def addr_kind(v: Any) -> str | None:
    s = str(v or "").strip()
    return "evm" if _EVM.match(s) else "base58" if _B58.match(s) else None


def _addr_key(v: Any) -> str:
    s = str(v or "").strip()
    return s.lower() if _EVM.match(s) else s


def _dec(v: Any) -> Decimal | None:
    if isinstance(v, bool) or v is None or isinstance(v, (dict, list)):
        return None
    try:
        d = Decimal(str(v).strip().lstrip("$"))
        return d if d.is_finite() and d >= 0 else None
    except (InvalidOperation, ValueError):
        return None


def _entry(d: dict, source: str) -> dict:
    e: dict = {"source": source}
    for k, v in d.items():
        f = _KEYS.get(str(k).lower())
        if f and not isinstance(v, (dict, list)) and f not in e:
            e[f] = v
    # a v1 price may be an object {amount, asset}; take its leaves without letting it override
    p = d.get("price")
    if isinstance(p, dict):
        for k, v in p.items():
            f = _KEYS.get(str(k).lower())
            if f in ("atomic", "asset") and f not in e and not isinstance(v, (dict, list)):
                e[f] = v
    return e


def _json_entries(j: Any) -> tuple[Any, list[dict]]:
    if not isinstance(j, dict):
        return None, []
    version = j.get("x402Version", j.get("x402_version"))
    out: list[dict] = []
    pay = j.get("payment")
    if isinstance(pay, dict):
        out.append(_entry(pay, "manifest"))
    top = _entry(j, "manifest")
    if "payee" in top:
        out.append(top)
    acc = j.get("accepts")
    for a in acc if isinstance(acc, list) else []:
        if isinstance(a, dict):
            out.append(_entry(a, "challenge"))
    return version, out


def _loose_entry(text: str) -> tuple[Any, list[dict]]:
    """A cut-off document: first value of each key, one entry. Never enough to PASS a comparison."""
    e: dict = {"source": "partial"}
    for m in re.finditer(r'"([A-Za-z_0-9]+)"\s*:\s*("(?:[^"\\]|\\.)*"|-?[0-9.]+)', text):
        f = _KEYS.get(m.group(1).lower())
        if f and f not in e:
            raw = m.group(2)
            e[f] = raw[1:-1] if raw.startswith('"') else raw
    v = re.search(r'"x402Version"\s*:\s*(\d+)', text)
    return (int(v.group(1)) if v else None), ([e] if len(e) > 1 else [])


def parse(text: str | None) -> dict:
    """{'version', 'entries', 'partial', 'x402'}. Reads the document; never raises."""
    t = (text or "").strip().lstrip("\ufeff")
    partial = False
    try:
        version, entries = _json_entries(json.loads(t))
    except (ValueError, TypeError):
        partial = True
        version, entries = _loose_entry(t)
    return {"version": version, "entries": entries, "partial": partial,
            "x402": version is not None or bool(re.search(r"x402|payTo|pay_to", t, re.I))}


_REQUIRED = {"challenge": ("network", "payee", "asset"), "manifest": ("network", "payee")}
_SYMBOL = re.compile(r"^[A-Za-z][A-Za-z0-9 ._-]{1,20}$")


def check_parsable(doc: dict) -> tuple[str, str]:
    """FAIL only on what a complete document gets wrong; a list of resources or a cut-off text is UNKNOWN,
    because the payment terms then live in the 402 challenge, which this check never fetches."""
    if doc["version"] is not None and str(doc["version"]) not in ("1", "2"):
        return FAIL, "x402Version %r is not 1 or 2" % (doc["version"],)
    if not doc["entries"]:
        return UNKNOWN, ("x402Version %s declared; " % doc["version"] if doc["version"] is not None else "") + \
            "no payment requirement in the saved text (discovery list or cut-off): the terms are in the 402 challenge"
    if not doc["partial"]:
        for e in doc["entries"]:
            miss = [k for k in _REQUIRED.get(e["source"], ()) if e.get(k) in (None, "")]
            if miss:
                return FAIL, "%s requirement lacks %s" % (e["source"], ", ".join(miss))
    if doc["version"] is None:
        return UNKNOWN, "payment terms present but no x402Version shown"
    return PASS, "x402Version %s, %d requirement(s)%s" % (doc["version"], len(doc["entries"]), " (partial text)" if doc["partial"] else "")


def _atomic(e: dict) -> Decimal | None:
    """The price in the token's smallest unit, from whichever field the entry gives."""
    a = _dec(e.get("atomic"))
    if a is not None:
        return a
    p = _dec(e.get("price"))
    if p is None:
        return None
    dec = _dec(e.get("decimals"))
    if dec is None and str(e.get("asset") or "").lower() in {x.lower() for x in _USDC.values()}:
        dec = Decimal(6)
    return p * (Decimal(10) ** int(dec)) if dec is not None else None


def check_payee_price(doc: dict) -> tuple[str, str]:
    es = doc["entries"]
    bad = [str(e["payee"]) for e in es if "payee" in e and addr_kind(e["payee"]) is None]
    if bad:
        return FAIL, "payee %s is not a well-formed EVM or Solana address" % bad[0][:60]
    if not any("payee" in e for e in es):
        return UNKNOWN, "no payee shown%s" % (" (text cut off)" if doc["partial"] else "")
    compared, why = 0, ""
    for i, a in enumerate(es):
        for b in es[i + 1:]:
            na, nb = norm_network(a.get("network")), norm_network(b.get("network"))
            if "partial" in (a["source"], b["source"]) or "payee" not in a or "payee" not in b:
                continue
            if na is None or na != nb:
                continue
            compared += 1
            if _addr_key(a["payee"]) != _addr_key(b["payee"]):
                return FAIL, "payee differs on %s: %s (%s) vs %s (%s)" % (
                    na, a["payee"], a["source"], b["payee"], b["source"])
            pa, pb = _atomic(a), _atomic(b)
            if pa is not None and pb is not None and pa != pb:
                return FAIL, "price differs on %s: %s (%s) vs %s (%s)" % (na, pa, a["source"], pb, b["source"])
    if compared:
        return PASS, "%d same-network pair(s) agree on payee and price" % compared
    return UNKNOWN, "one source per network: nothing to compare the payee with"


def check_network_asset(doc: dict) -> tuple[str, str]:
    seen = False
    unk = ""
    for e in doc["entries"]:
        raw_net, asset = e.get("network"), e.get("asset")
        if raw_net is None and asset is None:
            continue
        seen = True
        net = norm_network(raw_net)
        if raw_net is not None and net is None:
            unk = "network %r is outside the reference table" % str(raw_net)[:40]
            continue
        if asset is None or net is None:
            unk = "network or asset not shown"
            continue
        if _SYMBOL.match(str(asset)) and addr_kind(asset) is None:
            unk = "asset named by symbol %r, not by address" % str(asset)[:20]
            continue
        if addr_kind(asset) is None:
            return FAIL, "asset %s is not a well-formed token address" % str(asset)[:60]
        key = str(asset).lower() if str(asset).startswith("0x") else str(asset)
        home = _ALL_USDC.get(key)
        if home is not None and home != net:
            return FAIL, "asset %s is the %s USDC but the network is %s" % (str(asset)[:12], home, net)
        if home is None:
            unk = "asset %s on %s is outside the reference table" % (str(asset)[:12], net)
    if not seen:
        return UNKNOWN, "no network or asset shown%s" % (" (text cut off)" if doc["partial"] else "")
    return (UNKNOWN, unk) if unk else (PASS, "network and asset are the reference pair")


def run_checks(text: str | None) -> dict:
    """All three checks over one saved document: {'checks': {name: {result, why}}, 'partial': bool}."""
    doc = parse(text)
    fns = (check_parsable, check_payee_price, check_network_asset)
    out = {}
    for name, fn in zip(CHECKS, fns):
        r, why = fn(doc)
        out[name] = {"result": r, "why": why}
    return {"checks": out, "partial": doc["partial"], "x402": doc["x402"]}


def _worst(results: Iterable[str]) -> str:
    rs = list(results)
    return FAIL if FAIL in rs else PASS if PASS in rs else UNKNOWN


def table(rows: list[dict]) -> dict:
    """One verdict per operator per check. Every operator in the input appears in the output."""
    ops: dict[str, list[dict]] = {}
    for r in rows:
        ops.setdefault(str(r.get("operator") or r.get("origin") or "?"), []).append(
            {"origin": r.get("origin"), **run_checks(r.get("served_text_first_1500_chars"))})
    result = []
    for op, docs in sorted(ops.items()):
        verdict = {c: _worst(d["checks"][c]["result"] for d in docs) for c in CHECKS}
        # the reason is the first document that decided the verdict
        why = {c: next((d["checks"][c]["why"] for d in docs if d["checks"][c]["result"] == verdict[c]), "") for c in CHECKS}
        result.append({"operator": op, "documents": len(docs), "verdict": verdict, "why": why})
    return {"operators": len(result), "documents": len(rows),
            "operators_checked": sum(1 for o in result if any(v != UNKNOWN for v in o["verdict"].values())),
            "by_check": {c: {k: sum(1 for o in result if o["verdict"][c] == k) for k in (PASS, FAIL, UNKNOWN)} for c in CHECKS},
            "rows": result}


def load_jsonl(path: Path) -> list[dict]:
    return [json.loads(x) for x in Path(path).read_text(encoding="utf-8-sig").splitlines() if x.strip()]


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--input", required=True, help="jsonl of saved documents (operator, origin, served_text_first_1500_chars)")
    ap.add_argument("--out", help="write the result table here (JSON)")
    a = ap.parse_args(argv)
    t = table(load_jsonl(Path(a.input)))
    if a.out:
        Path(a.out).write_text(json.dumps(t, indent=1, sort_keys=True), encoding="utf-8")
    print(json.dumps({k: t[k] for k in ("operators", "documents", "operators_checked", "by_check")}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
