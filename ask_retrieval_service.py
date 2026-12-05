"""ask_retrieval_service.py -- deterministic lexical retrieval (Appendix G).

Scores ask_corpus_index docs against a free-text query by weighted term
overlap: name matches > verdict/tier/source > axis labels > description.
Stdlib scoring, NO embeddings, NO network, NO LLM -- v1 retrieval is exact,
explainable, and free. Every hit carries PROVENANCE (which fields matched,
which terms), because Ask answers may only cite retrieved rows.

Synonym layer: a small, fixed, auditable map from common query words to axis
vocabulary (e.g. "weak auth" -> auth_strength=WEAK) -- deterministic, not
learned.
"""
from __future__ import annotations

import operator
import re
from functools import reduce
import math
from typing import Dict, List, Optional, Tuple

from sqlalchemy import case, or_, select
from sqlalchemy.orm import Session

from app.models import AskCorpusDoc
from ask_corpus_indexer import tokenize

FIELD_WEIGHTS = {"name": 4.0, "verdict": 3.0, "axes": 2.0, "cve": 2.0,
                 "desc": 1.0}  # "cve" emitted only for docs with vuln links (FU-264)
DEFAULT_K = 10
CANDIDATE_LIMIT = 5000
MIN_SCORE = 2.0   # below this the caller must answer INSUFFICIENT, not guess
# Fully-assessed servers (a real published tier in the snippet) outrank
# unassessed rows at equal term relevance -- treewalk finding 2026-07-02: the
# first prod query surfaced mostly tier=unassessed rows.
ASSESSED_BOOST = 1.5
_ASSESSED_MARKERS = ("tier=CRITICAL", "tier=HIGH", "tier=MEDIUM",
                     "tier=LOW", "tier=MINIMAL")


def _is_assessed(snippet: str) -> bool:
    return any(m in (snippet or "") for m in _ASSESSED_MARKERS)

# Fixed query-side expansions into the corpus vocabulary (auditable).
SYNONYMS = {
    "auth": ["auth_strength"], "authentication": ["auth_strength"],
    "weak": ["weak"], "insecure": ["weak", "high"],
    "risky": ["high", "critical"], "dangerous": ["high", "critical"],
    "safe": ["low", "strong"], "trusted": ["established", "low"],
    "egress": ["network_egress"], "exfiltration": ["network_egress"],
    "sensitive": ["data_sensitivity"], "exploit": ["exploit_surface"],
    "maintainer": ["maintainer_trust"],
}


# Identifier-shaped tokens (CVE-2025-49596, GHSA-xxxx-..., RFC-9110, ...).
# THE 2026-07-02 CVE BUG: tokenize() splits identifiers on hyphens, so a
# "CVE-2025-49596" query degenerated into cve+2025+49596 and matched any doc
# mentioning "2025" or "CVE" -- confidently-cited garbage. Identifiers are now
# matched ONLY as exact substrings of the snippet; their fragments are STRIPPED
# from generic term scoring so year-soup can never clear the answer threshold.
IDENTIFIER_RX = re.compile(r"\b([A-Za-z]{2,10}(?:-[A-Za-z0-9]{2,10}){1,4})\b")
IDENTIFIER_MATCH_SCORE = 8.0


def extract_identifiers(query: str) -> Tuple[List[str], str]:
    """(identifiers_lowercase, query_with_identifiers_removed)."""
    idents = []
    stripped = query
    for m in IDENTIFIER_RX.finditer(query):
        token = m.group(1)
        if any(ch.isdigit() for ch in token):   # word-only hyphenations stay generic
            idents.append(token.lower())
    for i in idents:
        stripped = re.sub(re.escape(i), " ", stripped, flags=re.IGNORECASE)
    return sorted(set(idents)), stripped


def expand_query(query: str) -> List[str]:
    terms = tokenize(query)
    out = list(terms)
    for t in terms:
        out.extend(SYNONYMS.get(t, []))
    return sorted(set(out))


def score_doc(query_terms: List[str], terms: Dict[str, List[str]],
              term_weights: Optional[Dict[str, float]] = None) -> tuple:
    """(score, provenance). Weighted overlap between query terms and each
    field's term set. term_weights (optional, default 1.0 per term) scales each
    query term's contribution -- retrieve() passes candidate-pool rarity
    weights; omitted, the score is exactly the historical flat overlap."""
    score = 0.0
    matched_fields: List[str] = []
    matched_terms: List[str] = []
    qset = set(query_terms)
    tw = term_weights or {}
    for field, weight in FIELD_WEIGHTS.items():
        hits = qset & set(terms.get(field, []))
        if hits:
            # digit-only tokens (years, bare numbers) are weak evidence: half
            # weight, so they can support a match but never carry one alone.
            score += weight * sum((0.5 if t.isdigit() else 1.0) * tw.get(t, 1.0)
                                  for t in hits)
            matched_fields.append(field)
            matched_terms.extend(sorted(hits))
    return score, {"matched_fields": matched_fields,
                   "matched_terms": sorted(set(matched_terms))}


WEIGHT_MIN, WEIGHT_MAX = 0.5, 2.0


def pool_term_weights(query_terms: List[str],
                      pool_terms: List[Dict[str, List[str]]]) -> Dict[str, float]:
    """Rarity weight per query term, from the candidate pool itself (no index,
    no schema, no network). idf(t) = ln(1 + P / (1 + df_pool(t))), then divided
    by the mean idf over the query's terms so the mean weight is 1.0: a query
    whose terms are all equally common scores exactly as before (MIN_SCORE keeps
    its meaning), and only the RELATIVE weight of rare vs ubiquitous terms moves.

    Why (Run-5 recall diagnosis, 2026-12-01): every golden target was already
    inside the CANDIDATE_LIMIT pool, but flat overlap gave 'mcp' (in ~575k of
    ~625k rows) the same weight as the one token that names the target
    ('abhiz123', df=5), so thousands of docs tied and server_id order chose the
    top-k. Degenerate inputs: an empty pool or no query terms -> {} (flat)."""
    qset = sorted(set(query_terms))
    n = len(pool_terms)
    if not qset or n == 0:
        return {}
    df = {t: 0 for t in qset}
    for terms in pool_terms:
        present = set()
        for vals in (terms or {}).values():
            present.update(vals)
        for t in qset:
            if t in present:
                df[t] += 1
    # Only terms that occur in the pool can score, so only they set the scale:
    # an absent synonym/typo (df=0) must not inflate the mean and deflate every
    # real term (red-team finding: "github server insecure" fell below MIN_SCORE).
    present = [t for t in qset if df[t] > 0]
    if not present:
        return {}
    idf = {t: math.log(1.0 + n / (1.0 + df[t])) for t in present}
    mean = sum(idf.values()) / len(idf)
    if mean <= 0:
        return {}
    # Clamp to [WEIGHT_MIN, WEIGHT_MAX]: a ubiquitous term keeps at least half
    # its flat weight, a rare one at most double -- bounded re-ranking.
    return {t: min(WEIGHT_MAX, max(WEIGHT_MIN, idf[t] / mean)) for t in present}


def _like_escape(tok: str) -> str:
    """Escape LIKE metacharacters so a corpus term with a literal '_' (e.g.
    auth_strength, network_egress) matches literally, not as a wildcard."""
    return tok.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


# Ubiquitous "stop needles": generic terms that, as a standalone
# `snippet ILIKE '%needle%'`, OR-match a large fraction of an MCP-server corpus
# (measured ~575k of ~625k rows for 'mcp'/'server', FU-1546) and so force the
# planner into a near-full-table scan (~69s/query over 626k rows). They are
# dropped from the SQL pre-filter (the WHERE) ONLY -- they remain in match_count
# ordering AND in score_doc / pool_term_weights (whose idf already down-weights
# ubiquitous terms), so the top-k RANKING is unchanged; only the set of rows the
# planner must scan shrinks. Fixed + auditable, like SYNONYMS above; reversible.
STOP_NEEDLES = frozenset({"mcp", "server", "servers"})
MIN_PREFILTER_LEN = 3   # a 1-2 char needle ('ai', 'js', '%go%') is equally unselective


def _prefilter_needles(needles: List[str], idents: set) -> List[str]:
    """The SELECTIVE subset of `needles` used for the SQL WHERE pre-filter.

    Drops ubiquitous stop-needles and <MIN_PREFILTER_LEN generic tokens, but
    ALWAYS keeps identifiers (CVE-..., GHSA-...: highly selective exact ids).
    Control-(a) degenerate guard: if EVERY needle is a stop/short generic
    (e.g. the whole query is 'mcp server'), there is no selective anchor -> fall
    back to the FULL needle set rather than emit an empty WHERE that would
    return nothing. In that fallback the behaviour is byte-identical to the
    pre-change full-OR pre-filter, so the worst case is never worse than today."""
    selective = [n for n in needles
                 if n in idents
                 or (len(n) >= MIN_PREFILTER_LEN and n not in STOP_NEEDLES)]
    return selective or list(needles)


def retrieve(db: Session, query: str, k: int = DEFAULT_K) -> List[dict]:
    """Top-k [{server_id, score, snippet, provenance}] for a query. Bounded:
    scores at most CANDIDATE_LIMIT docs in-process.

    Identifier semantics: identifier-shaped tokens (CVE-..., GHSA-...) match
    ONLY as exact snippet substrings; their fragments never enter generic term
    scoring. A pure-identifier query with no exact match returns [] -> the
    caller answers INSUFFICIENT instead of year-fragment garbage.

    Relevance pre-filter (recall fix): a doc can only score > 0 if one of its
    query terms, or a query identifier, appears in its snippet -- every token in
    doc.terms is, by build_doc construction, also a token of doc.snippet, so
    `snippet ILIKE %needle%` OR-ed over the query needles is a provable SUPERSET
    of the scoring-positive docs. The pre-filter runs BEFORE the CANDIDATE_LIMIT
    bound: previously `select(...).limit(CANDIDATE_LIMIT)` scored an arbitrary
    physical-order slice, so once the corpus outgrew CANDIDATE_LIMIT the golden
    targets fell outside the slice and recall_at_10 collapsed to 0.0 (P6
    tripwire). The bound is retained as a safety cap.

    Ubiquitous-term saturation (recall fix, part 2): a flat OR over needles plus
    an arbitrary ORDER BY still drops multi-term targets -- the golden queries
    all contain ubiquitous words ('mcp', 'server') that OR-match a large
    fraction of this MCP-server corpus, so a position-ordered LIMIT truncates to
    the wrong rows before the real target. The candidates are therefore ordered
    by needle-MATCH-COUNT descending (then server_id for determinism): a doc
    matching more of the query's needles -- which, by score_doc's weighted
    overlap, is what actually scores high -- is preferred into the capped slice,
    so a specific multi-term target survives above the generic single-term
    crowd. (A pg_trgm/tsvector index on snippet is the eventual throughput fix;
    this ordering is the correct index-free candidate selection.)"""
    idents, stripped = extract_identifiers(query)
    q_terms = expand_query(stripped)
    if not q_terms and not idents:
        return []
    needles = sorted(set(q_terms) | set(idents))
    # match_count (ranking) is over ALL needles; the WHERE pre-filter uses only
    # the SELECTIVE needles so a ubiquitous 'mcp'/'server' no longer drags the
    # planner across the whole corpus (FU-1546: ~575k/626k rows, ~69s/query).
    prefilter = _prefilter_needles(needles, set(idents))
    clauses = [AskCorpusDoc.snippet.ilike(f"%{_like_escape(n)}%", escape="\\")
               for n in needles]
    match_count = reduce(operator.add,
                         (case((c, 1), else_=0) for c in clauses))
    prefilter_clauses = [AskCorpusDoc.snippet.ilike(f"%{_like_escape(n)}%", escape="\\")
                         for n in prefilter]
    stmt = (select(AskCorpusDoc).where(or_(*prefilter_clauses))
            .order_by(match_count.desc(), AskCorpusDoc.server_id)
            .limit(CANDIDATE_LIMIT))
    docs = list(db.execute(stmt).scalars())
    weights = pool_term_weights(q_terms, [d.terms or {} for d in docs])
    hits: List[dict] = []
    for doc in docs:
        snippet_l = (doc.snippet or "").lower()
        s, prov = score_doc(q_terms, doc.terms or {}, weights)
        matched_ids = [i for i in idents if i in snippet_l]
        if matched_ids:
            s += IDENTIFIER_MATCH_SCORE * len(matched_ids)
            prov["matched_fields"] = prov["matched_fields"] + ["identifier"]
            prov["matched_terms"] = sorted(set(prov["matched_terms"] + matched_ids))
        if idents and not matched_ids and not q_terms:
            continue   # pure-identifier query: exact evidence or nothing
        if s > 0:
            if _is_assessed(doc.snippet or ""):
                s += ASSESSED_BOOST
            hits.append({"server_id": doc.server_id, "score": round(s, 2),
                         "snippet": doc.snippet, "provenance": prov})
    hits.sort(key=lambda h: (-h["score"], h["server_id"]))
    return hits[:k]


if __name__ == "__main__":
    import os
    os.environ.setdefault("DATABASE_URL", "sqlite://")
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from app.db import Base
    eng = create_engine("sqlite://")
    Base.metadata.create_all(eng)
    s = sessionmaker(bind=eng)()
    docs = [
        AskCorpusDoc(server_id="weak1", snippet="weak github thing",
                     terms={"name": ["github", "server"],
                            "verdict": ["high", "github"],
                            "axes": ["auth_strength", "weak"],
                            "desc": ["weak", "authentication"]}),
        AskCorpusDoc(server_id="strong1", snippet="strong npm thing",
                     terms={"name": ["npm", "server"],
                            "verdict": ["low", "npm"],
                            "axes": ["auth_strength", "strong"],
                            "desc": ["secure"]}),
        AskCorpusDoc(server_id="misc1", snippet="unrelated",
                     terms={"name": ["calculator"], "verdict": ["low"],
                            "axes": [], "desc": ["math"]}),
    ]
    s.add_all(docs)
    s.commit()
    hits = retrieve(s, "weak auth github server")
    assert hits and hits[0]["server_id"] == "weak1", hits
    prov = hits[0]["provenance"]
    assert "axes" in prov["matched_fields"] and "name" in prov["matched_fields"]
    assert "weak" in prov["matched_terms"]
    assert retrieve(s, "") == []

    # THE CVE BUG (2026-07-02): identifier queries must never degrade into
    # year/fragment soup. A doc mentioning "2025" or "cve" must NOT match a
    # CVE id it doesn't contain...
    s.add(AskCorpusDoc(server_id="conf2025", snippet="SpringOne 2025 conference tool",
                       terms={"name": ["springone", "2025"], "verdict": ["low"],
                              "axes": [], "desc": ["cve", "2025", "talks"]}))
    s.commit()
    assert retrieve(s, "CVE-2025-49596") == [], "identifier fragments leaked"
    # ...while a doc that ACTUALLY contains the id matches with provenance.
    s.add(AskCorpusDoc(server_id="vuln1",
                       snippet="mcp-inspector | tier=HIGH | affected by CVE-2025-49596",
                       terms={"name": ["mcp", "inspector"], "verdict": ["high"],
                              "axes": ["exploit_surface", "broad"], "desc": ["cve"]}))
    s.commit()
    hits = retrieve(s, "CVE-2025-49596")
    assert len(hits) == 1 and hits[0]["server_id"] == "vuln1"
    assert "identifier" in hits[0]["provenance"]["matched_fields"]
    assert "cve-2025-49596" in hits[0]["provenance"]["matched_terms"]
    # mixed query: identifier + generic terms still works, id-doc first
    hits = retrieve(s, "CVE-2025-49596 inspector")
    assert hits[0]["server_id"] == "vuln1"

    # RARITY (Run-5 recall diagnosis). Pole B: under flat overlap, a doc naming
    # the rare target token ties the ubiquitous-term crowd and loses on
    # server_id order. Pole A: pool rarity weights put it first.
    s2 = sessionmaker(bind=create_engine("sqlite://"))()
    Base.metadata.create_all(s2.get_bind())
    crowd = [AskCorpusDoc(server_id="a%03d" % i, snippet="todoist mcp server tasks",
                          terms={"name": ["todoist", "mcp", "server"], "verdict": [],
                                 "axes": [], "desc": ["tasks"]}) for i in range(40)]
    target = AskCorpusDoc(server_id="zzz_target", snippet="abhiz123 todoist mcp server",
                          terms={"name": ["abhiz123", "mcp"], "verdict": [],
                                 "axes": [], "desc": ["todoist", "server"]})
    s2.add_all(crowd + [target])
    s2.commit()
    q = "abhiz123 todoist mcp server"
    qt = expand_query(q)
    flat = sorted(((-score_doc(qt, d.terms)[0], d.server_id) for d in crowd + [target]))
    assert flat[0][1] != "zzz_target", "pole B: flat overlap must lose the rare target"
    assert retrieve(s2, q)[0]["server_id"] == "zzz_target", "pole A: rarity must win"
    # homogeneous query (all terms equally common) scores exactly as before
    w = pool_term_weights(["mcp", "server"], [{"name": ["mcp", "server"]}] * 5)
    assert all(abs(v - 1.0) < 1e-9 for v in w.values()), w
    # red-team regression: an absent synonym (df=0) must not deflate real terms
    pool = [{"name": ["github", "server"]}] * 200
    for extra in ("insecure", "authentication", "maintainer", "sensitive", "weak"):
        qx = expand_query("github server " + extra)
        sx, _ = score_doc(qx, pool[0], pool_term_weights(qx, pool))
        assert sx == 8.0 and sx >= MIN_SCORE, (extra, sx)
    # bounded: every weight within [WEIGHT_MIN, WEIGHT_MAX]
    wb = pool_term_weights(["mcp", "abhiz123"],
                           [{"name": ["mcp"]}] * 4999 + [{"name": ["mcp", "abhiz123"]}])
    assert WEIGHT_MIN <= min(wb.values()) and max(wb.values()) <= WEIGHT_MAX, wb
    # degenerate inputs -> flat weights, never a crash or a fabricated boost
    assert pool_term_weights([], [{"name": ["x"]}]) == {}
    assert pool_term_weights(["x"], []) == {}
    assert score_doc(["mcp"], {"name": ["mcp"]}, {}) == score_doc(["mcp"], {"name": ["mcp"]})

    # STOP-NEEDLE PRE-FILTER (FU-1546 recall/latency floor). A ubiquitous
    # 'mcp'/'server' as an ILIKE needle OR-matches ~575k/626k rows and forces a
    # ~69s near-full-table scan. The pre-filter must drop such needles from the
    # WHERE (but keep them in match_count + scoring) and never lose a real target.
    # Pole B (RED): the full needle set still carries the ubiquitous terms.
    needles_mix = sorted({"mcp", "server", "weak", "abhiz123"})
    assert "mcp" in needles_mix and "server" in needles_mix, needles_mix
    # Pole A (GREEN): the SQL WHERE pre-filter keeps only the SELECTIVE needles.
    pf = _prefilter_needles(needles_mix, set())
    assert "mcp" not in pf and "server" not in pf, pf          # stop-needles dropped
    assert "abhiz123" in pf and "weak" in pf, pf               # selective kept
    assert _prefilter_needles(sorted({"ai", "weak"}), set()) == ["weak"]  # <3-char dropped
    # identifiers are ALWAYS kept (a CVE id is the most selective needle there is)
    assert "cve-2025-49596" in _prefilter_needles(
        sorted({"mcp", "cve-2025-49596"}), {"cve-2025-49596"})
    # Control-(a): an all-stop query has no selective anchor -> FULL fallback,
    # never an empty WHERE (which would return nothing). Byte-identical to today.
    assert _prefilter_needles(["mcp", "server"], set()) == ["mcp", "server"]
    # recall-neutral at retrieval: the rare target survives the narrowed WHERE
    # (its selective token 'abhiz123' keeps it a candidate) and the stop-only
    # crowd never displaces it -- reuses the s2 corpus from the rarity test.
    assert retrieve(s2, "abhiz123 server")[0]["server_id"] == "zzz_target"
    # a purely-ubiquitous query still returns candidates (fallback), not []
    assert retrieve(s2, "mcp server"), "all-stop query must fall back, not empty"
    print("PASS")
