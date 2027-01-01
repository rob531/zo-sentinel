"""Read-only 5% sample of served ratings, for the "unrated" count. Writes nothing to the database.
Run from a zo-sentinel checkout at origin/main:  python evidence_sample.py --repo <checkout> --dsn-file <path> --out <dir>"""
import argparse, collections, gzip, json, os, sys, time
ap = argparse.ArgumentParser()
ap.add_argument("--repo", required=True); ap.add_argument("--dsn-file", required=True); ap.add_argument("--out", required=True)
ap.add_argument("--host", default="127.0.0.1"); ap.add_argument("--port", type=int, default=15432)
ap.add_argument("--pct", type=float, default=5.0)
a = ap.parse_args(); a.apply = False
sys.path[:0] = [a.repo, os.path.join(a.repo, "tools", "rescore")]
import apply_risk_tier_backfill as B
import served_tier as ST
from app import axis_evidence as AE
allow = B._allowlist()
conn = B._connect(a)                       # _connect sets the session READ ONLY when apply is False
cur = conn.cursor(); cur.execute("SET statement_timeout='60s'"); conn.commit()
cur.execute("SELECT server_id,name,registry_source,url,description,metadata,risk_tier,first_seen::text,confidence "
            f"FROM mcp_server_registry TABLESAMPLE SYSTEM ({a.pct}) REPEATABLE (20261222)")
regs = cur.fetchall(); conn.commit()
cur.execute("SELECT reltuples::bigint FROM pg_class WHERE relname='mcp_server_registry'"); total = cur.fetchone()[0]
def q(sql, ids):
    cur.execute(sql, (ids,)); r = cur.fetchall(); conn.commit(); return r
out = gzip.open(os.path.join(a.out, "sample.jsonl.gz"), "wt", encoding="utf-8")
J = collections.Counter(); st = collections.Counter()
UNK = {"auth_strength": "UNKNOWN", "capability_breadth": "UNKNOWN", "data_sensitivity": "UNKNOWN",
       "network_egress": "UNKNOWN", "maintainer_trust": "UNKNOWN_AUTHOR", "exploit_surface": "UNKNOWN"}
KNOWN = collections.Counter()
for i in range(0, len(regs), 1000):
    part = regs[i:i+1000]; ids = [r[0] for r in part]
    alias = {r[0] for r in q("SELECT server_id FROM server_identity WHERE server_id=ANY(%s) AND canonical_server_id<>server_id", ids)}
    ax = collections.defaultdict(list)
    for r in q("SELECT server_id,model_version,axis_name,label,p_top,scored_at FROM mcp_llm_axis_scores WHERE server_id=ANY(%s)", ids):
        if not allow or r[1] in allow: ax[r[0]].append(r)
    obs = {r[0]: r[1:] for r in q("SELECT server_id,outcome,pkce_s256,observed_at FROM mcp_auth_observations WHERE server_id=ANY(%s)", ids)}
    una = dict(q("SELECT server_id,unauth_access FROM mcp_unauth_access WHERE server_id=ANY(%s)", ids))
    vul = collections.defaultdict(list)
    for s, sev, c, basis in q("SELECT l.server_id,v.severity,l.match_confidence,l.match_basis FROM vuln_links l JOIN vuln_advisories v ON v.id=l.advisory_id WHERE l.server_id=ANY(%s)", ids):
        vul[s].append((sev, c, basis))
    for sid, name, src, url, desc, meta, tier, fs, conf in part:
        st["rows"] += 1
        if sid in alias: st["alias"] += 1; continue
        st["servers"] += 1
        rs = ax.get(sid)
        if not rs: st["unscored"] += 1; continue
        mv = max(rs, key=lambda r: (r[5] is not None, str(r[5] or ""), r[1]))[1]
        cur_rows = {r[2]: (r[3], r[4]) for r in rs if r[1] == mv}
        lab = {k: v[0] for k, v in cur_rows.items() if v[0]}
        if ST.is_hidden(name, desc, url, mv): st["held_back"] += 1; continue
        g = ST.gate(url, name, lab, source=src); pub = ST.published_tier(url, name, lab, g)
        if not pub: st["no_tier"] += 1; continue
        st["rated"] += 1
        known = [k for k, u in UNK.items() if (lab.get(k) or u).upper() != u]
        for k in known: KNOWN[k] += 1
        o = AE.auth_from_observation(*obs[sid]) if sid in obs else None
        m = AE.maintainer_from_registry(src, name)
        observed = int(bool(o)) + int(bool(m) or bool(g.get("trusted")))
        filled = len(set(known) | ({"auth_strength"} if o else set()) | ({"maintainer_trust"} if (m or g.get("trusted")) else set()))
        d = len((desc or "").strip()); db = 0 if d == 0 else 1 if d < 20 else 2 if d < 40 else 3 if d < 80 else 4 if d < 160 else 5
        sev = max([{"CRITICAL": 2, "HIGH": 1}.get((x[0] or "").upper(), 0) for x in vul.get(sid, [])], default=0)
        p = (cur_rows.get("overall_risk") or (None, None))[1]
        pb = -1 if p is None else int(min(p, .999) * 10)
        J[(pub, filled, len(known), observed, db, sev, una.get(sid) == "OPEN_EXEC", pb)] += 1
        out.write(json.dumps(dict(id=sid, name=name, src=src, url=url, desc=desc, meta=(meta or "")[:4000], tier=pub, reg=tier, mv=mv,
            ax=cur_rows, obs=bool(o), dom=bool(m), trusted=bool(g.get("trusted")), una=una.get(sid), vul=vul.get(sid, [])[:20], conf=conf), default=str) + "\n")
    time.sleep(0.3)
out.close(); conn.close()
res = dict(registry_estimate=total, pct=a.pct, stats=st, known=KNOWN,
           cols=["tier", "filled", "known", "observed", "desc_bucket", "vuln_sev", "open_exec", "p_top_decile"], joint=[list(k) + [n] for k, n in J.items()])
json.dump(res, open(os.path.join(a.out, "joint.json"), "w"))
def pct(n): return f"{n} ({100*n/max(1,st['rated']):.1f}%)"
print("stats", dict(st), "registry_estimate", total); print("known per axis", {k: pct(v) for k, v in KNOWN.items()})
T = ("LOW", "MEDIUM", "HIGH", "CRITICAL")
for nm, i in (("filled axes of 6", 1), ("description bucket", 4), ("p_top decile", 7), ("observed facts", 3), ("vuln sev", 5), ("open_exec", 6)):
    c = collections.Counter()
    for k, n in J.items(): c[(k[i], k[0])] += n
    print("==", nm)
    for v in sorted({x[0] for x in c}): print("  ", v, {t: c[(v, t)] for t in T}, pct(sum(c[(v, t)] for t in T)))
print("== filled x desc bucket"); c = collections.Counter()
for k, n in J.items(): c[(k[1], k[4])] += n
for v in range(7): print("  ", v, [c[(v, b)] for b in range(6)])
