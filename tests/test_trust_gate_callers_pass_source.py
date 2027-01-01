"""Every product caller of the trust gate passes the listing's registry_source, so all surfaces give one answer."""
import ast
import pathlib

ROOT = pathlib.Path(__file__).resolve().parents[1]
NO_LINK = {"tier_promotion_candidate_consumer.py"}      # passes no link, so no organisation can match


def _calls(path):
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Call):
            f = node.func
            name = f.id if isinstance(f, ast.Name) else f.attr if isinstance(f, ast.Attribute) else ""
            owner = getattr(getattr(f, "value", None), "id", "")
            yield name, owner, node


def test_every_caller_passes_the_source():
    files = [*ROOT.glob("*.py"), *ROOT.glob("app/**/*.py"), *ROOT.glob("services/active/**/*.py")]
    missing, seen = [], 0
    for p in files:
        text = p.read_text(encoding="utf-8")
        if p.name in NO_LINK | {"trust_gating_override.py"} or \
                not ("trust_gating_override" in text or "served_tier" in text):
            continue
        for name, owner, node in _calls(p):
            has_source = any(k.arg == "source" for k in node.keywords)
            if len(node.args) < 3:                          # not this gate's signature
                continue
            if name == "trust_gate" or (name == "gate" and owner in ("_served", "served_tier", "ST", "S")):
                ok = has_source or len(node.args) >= 4
            elif name == "published_tier":
                ok = has_source or len(node.args) >= 4        # an existing gate result is passed fourth
            else:
                continue
            seen += 1
            if not ok:
                missing.append(f"{p.relative_to(ROOT)}:{node.lineno}")
    assert seen > 30 and missing == []
