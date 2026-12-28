"""Split the evidence count by kind of server, from the sample evidence_sample.py saved. Prints totals only.

The sample did not keep each handshake's raw outcome, so --dsn-file reads it back for the sampled ids
(READ ONLY, one small table).  python tools/evidence/evidence_by_kind.py --sample <sample.jsonl.gz> --dsn-file <path>"""
import argparse, collections, gzip, json, os, re, sys
from urllib.parse import urlsplit
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path[:0] = [ROOT, os.path.join(ROOT, "tools", "rescore")]
import rating_evidence as R
import served_tier as ST
ap = argparse.ArgumentParser()
ap.add_argument("--sample", required=True); ap.add_argument("--dsn-file", required=True)
ap.add_argument("--host", default="127.0.0.1"); ap.add_argument("--port", type=int, default=15432)
a = ap.parse_args(); a.apply = False
rows = [json.loads(l) for l in gzip.open(a.sample, "rt", encoding="utf-8")]
import apply_risk_tier_backfill as B
conn = B._connect(a); cur = conn.cursor(); cur.execute("SET statement_timeout='30s'")
outcome = {}
ids = [r["id"] for r in rows]
for i in range(0, len(ids), 2000):
    cur.execute("SELECT server_id,outcome FROM mcp_auth_observations WHERE server_id=ANY(%s)", (ids[i:i+2000],))
    outcome.update(cur.fetchall())
conn.close()
REMOTES = re.compile(r'"remotes"\s*:\s*\[(.*?)\]', re.S)
URL = re.compile(r'"url"\s*:\s*"([^"]+)"')
T = ("LOW", "MEDIUM", "HIGH", "CRITICAL")
single, fair, total = (collections.defaultdict(collections.Counter) for _ in range(3))
hosts, src, una, out, trust, why, dist = (collections.Counter() for _ in range(7))
one_way = collections.Counter(); own_any = collections.Counter()
for r in rows:
    m = REMOTES.search(r["meta"] or "")
    eps = [r["url"]] + (URL.findall(m.group(1)) if m else [])
    o = outcome.get(r["id"])
    k = R.kind_of(eps, o, r["una"])
    lab = {x: v[0] for x, v in r["ax"].items() if v[0]}
    g = ST.gate(r["url"], r["name"], lab)
    listed = str(g.get("trust_basis") or "")
    publisher = r["dom"] or (r["trusted"] and (lab.get("maintainer_trust") or "").upper() not in ("ESTABLISHED", "VERIFIED"))
    own = (["auth_strength"] if r["obs"] else []) + (["maintainer_trust"] if publisher else [])
    quiet = ["auth_strength"] if o == "unclear" else []
    f = R.assess(lab, r["desc"], r["name"], k, own, quiet)
    s = R.assess(lab, r["desc"], r["name"], R.UNCONFIRMED, own, quiet)
    total[k][r["tier"]] += 1; own_any[(k, bool(own))] += 1
    single[k][r["tier"]] += s["too_thin"]; fair[k][r["tier"]] += f["too_thin"]
    one_way[(s["too_thin"], f["too_thin"])] += 1
    dist[(k, f["count"], f["of"])] += 1; src[(k, r["src"])] += 1; una[r["una"]] += 1; out[o] += 1
    if r["trusted"]: trust[listed[:40]] += 1
    if f["too_thin"]:
        for x, w in f["missing"].items(): why[(k, x, w)] += 1
    if k == R.UNCONFIRMED:
        try: hosts[urlsplit(eps[-1] or "").hostname] += 1
        except ValueError: hosts["bad"] += 1
n = len(rows); print("rated in sample", n)
for k in R.KIND_PHRASES:
    print(f"{k:12} rated {sum(total[k].values()):6} {dict(total[k])}\n   single bar unrated {sum(single[k].values()):5} {[single[k][t] for t in T]}\n   by-kind    unrated {sum(fair[k].values()):5} {[fair[k][t] for t in T]}  own-check {own_any[(k, True)]}")
print("(single, by-kind) too thin:", dict(one_way))
print("checked/applicable by kind", sorted(dist.items()))
print("why, among by-kind unrated", why.most_common(40))
print("source by kind", src.most_common(40)); print("exposure", dict(una)); print("handshake", dict(out)); print("trust basis", trust.most_common(8))
print("top hosts in unconfirmed", hosts.most_common(40))
