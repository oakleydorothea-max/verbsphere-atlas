"""Machine-side form checks for a single etymology tree.

Purpose
-------
Catch *formal* defects that need no world knowledge and no model call:

  1. date inversion   — the chain walks backwards in time
  2. form break       — a stage's form cannot be derived from the previous
                        stage's form by any recognisable addition/truncation
  3. graph/text clash — the graph says "genetic" while the prose says
                        "no relation" about a node that has G edges
  4. broken references — an edge points at a node id that does not exist

This is a *candidate generator*, not a judge. Every hit must be read by a
human before it is called a real error.

Usage
-----
    python3 src/checks/form_errors.py spec/smoke/batch_noleak_flash/actually_batch.json
    python3 src/checks/form_errors.py --batch spec/smoke/batch_noleak_flash
    python3 src/checks/form_errors.py --batch DIR --json out.json

Exit code is 0 whether or not hits were found; this tool reports, it does
not gate a pipeline.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import unicodedata
from pathlib import Path

PROJ = Path(__file__).resolve().parents[2]

# ---------------------------------------------------------------- periods
# Coarse rank of a named period/language. Higher = later. Only the gaps of
# two or more ranks are treated as a candidate inversion, so neighbouring
# languages of the same era (Latin / Old English / Old French) never fire.
PERIOD_RANK = [
    (r"\b(?:proto-indo-european|pie)\b", 0),
    (r"\b(?:proto-germanic|proto-italic|proto-celtic|proto-slavic|proto-greek)\b", 1),
    (r"\b(?:ancient greek|classical greek|sanskrit|old irish|hittite)\b", 2),
    (r"\b(?:latin|old english|old french|old norse|anglo-norman|old high german)\b", 3),
    (r"\b(?:medieval latin|vulgar latin|middle french|middle english)\b", 5),
    (r"\b(?:early modern english)\b", 7),
    (r"\b(?:modern english|present-day english|contemporary english)\b", 8),
    (r"\benglish\b", 8),
]

# Words that name a period/language and must be stripped before we compare
# two forms ("Latin act-" vs "act-").
PERIOD_WORDS = re.compile(
    r"\b(proto-indo-european|pie|proto-germanic|proto-italic|proto-celtic|"
    r"proto-slavic|proto-greek|ancient greek|classical greek|sanskrit|"
    r"old irish|hittite|latin|vulgar latin|medieval latin|late latin|"
    r"old english|middle english|early modern english|modern english|"
    r"present-day english|english|old french|middle french|anglo-norman|"
    r"old norse|old high german|french|german|greek|italian|spanish|"
    r"dutch|germanic|italic|celtic|slavic)\b",
    re.I,
)

NEGATION = re.compile(
    r"\b(no cognate|not cognate|not a cognate|no genetic|not genetically|"
    r"not related|unrelated|no relation|no shared origin|"
    r"not etymologically related)\b",
    re.I,
)

# Suffixes that legitimately appear as the extra material of a derived form.
SUFFIXES = {
    "s", "es", "ed", "d", "ing", "ion", "tion", "ation", "ition", "ment",
    "al", "alis", "ale", "ic", "ical", "ous", "ious", "ive", "ity", "ate",
    "atus", "ata", "atum", "us", "um", "am", "ae", "is", "os", "a", "o",
    "i", "e", "en", "er", "est", "ly", "ness", "ful", "less", "ish",
    "able", "ible", "ary", "ory", "ance", "ence", "ant", "ent", "ure",
    "ade", "age", "ery", "ism", "ist", "ize", "ise", "y", "an", "ian",
    "ese", "id", "ine", "oid", "ure",
}


def _norm(form: str) -> str:
    """Lowercase, strip diacritics and non-letters, for substring tests."""
    if not form:
        return ""
    s = unicodedata.normalize("NFD", form)
    s = "".join(ch for ch in s if not unicodedata.combining(ch))
    s = s.replace("₂", "2").replace("₁", "1").replace("₃", "3")
    s = s.lower()
    return re.sub(r"[^a-z0-9]", "", s)


def _period_rank(label: str):
    if not label:
        return None
    low = label.lower()
    for pat, rank in PERIOD_RANK:
        if re.search(pat, low):
            return rank
    return None


def _strip_period(text: str) -> str:
    if not text:
        return ""
    return PERIOD_WORDS.sub(" ", text).strip()


def _sentences(*texts):
    for t in texts:
        if not t:
            continue
        for s in re.split(r"(?<=[.!?])\s+", str(t)):
            s = s.strip()
            if s:
                yield s


def _walk_strings(obj, key=None):
    if isinstance(obj, str):
        yield key, obj
    elif isinstance(obj, dict):
        for k, v in obj.items():
            yield from _walk_strings(v, k)
    elif isinstance(obj, list):
        for v in obj:
            yield from _walk_strings(v, key)


def _lcs_len(a: str, b: str) -> int:
    """Length of the longest common *contiguous* substring."""
    if not a or not b:
        return 0
    best = 0
    prev_row = [0] * (len(b) + 1)
    for ca in a:
        cur = [0] * (len(b) + 1)
        for j, cb in enumerate(b, 1):
            if ca == cb:
                cur[j] = prev_row[j - 1] + 1
                if cur[j] > best:
                    best = cur[j]
        prev_row = cur
    return best


def check_chain(tree: dict) -> list[dict]:
    hits: list[dict] = []
    chain = (tree.get("reconstruction") or {}).get("chain") or []
    prev = None
    for i, st in enumerate(chain):
        stage = st.get("stage", i + 1)
        # -- stage numbering
        if i and stage != chain[i - 1].get("stage", i) + 1:
            hits.append({
                "check": "stage_number", "severity": "error", "stage": stage,
                "detail": f"stage numbers are not consecutive: {chain[i-1].get('stage')} → {stage}",
            })
        form = (st.get("form") or "").strip()
        if not form:
            hits.append({"check": "empty_form", "severity": "error", "stage": stage,
                         "detail": "this stage has no form"})
        mech = (st.get("mechanism") or "").lower()
        not_chronological = bool(re.search(
            r"translat|calque|loan[ -]?translation|borrow|render|gloss|"
            r"semantic|metonym|specializ|broadening|narrowing|reinterpret|"
            r"scriptural|exegetical|taboo|euphemis",
            mech,
        ))
        if prev is not None:
            # Only compare stages that actually continue each other. A chain
            # may list cognates of other languages or a translation lineage;
            # those jumps are branches, not steps.
            continues = _norm(prev.get("to", ""))[:0] == "" and (
                _norm(prev.get("to", "")) and _norm(prev.get("to", "")) in _norm(st.get("from", ""))
            )
            # -- date inversion
            r0 = _period_rank(prev.get("to", ""))
            r1 = _period_rank(st.get("to", ""))
            if continues and r0 is not None and r1 is not None and r1 + 2 <= r0:
                hits.append({
                    "check": "date_inversion", "severity": "error", "stage": stage,
                    "detail": f"'{prev.get('to')}' → '{st.get('to')}' looks like it walks backwards",
                })
            # -- form continuity
            # A purely formal comparison cannot judge reconstructed material
            # or morphological derivation, so those stages are skipped and
            # only the orthographic/lexical steps are tested.
            skip = (
                "*" in (prev.get("form") or "")
                or "*" in form
                or "*" in mech
                or not_chronological
                or re.search(
                    r"ablaut|zero-grade|zero grade|particip|suffix|derivation|"
                    r"compound|clipping|back-formation|analog|metathes|"
                    r"assimilation|dissimilation|umlaut",
                    mech,
                )
            )
            variants = [v for v in re.split(r"[/;]|\bor\b", form) if _norm(v)]
            prev_variants = [v for v in re.split(r"[/;]|\bor\b", prev.get("form") or "") if _norm(v)]
            if continues and not skip and variants and prev_variants:
                best = 0
                best_pair = ("", "")
                for pv in prev_variants:
                    for cv in variants:
                        n = _lcs_len(_norm(pv), _norm(cv))
                        if n > best:
                            best, best_pair = n, (pv, cv)
                if best < 2:
                    hits.append({
                        "check": "form_break", "severity": "error", "stage": stage,
                        "detail": f"'{prev.get('form')}' → '{form}' do not join up (only {best} letter(s) in common)",
                    })
                elif best < 3:
                    hits.append({
                        "check": "form_weak_link", "severity": "observe", "stage": stage,
                        "detail": f"'{best_pair[0]}' → '{best_pair[1]}' share only {best} letter(s)",
                    })
        prev = st
    return hits


def check_network(tree: dict) -> tuple[list[dict], dict]:
    hits: list[dict] = []
    net = tree.get("network") or {}
    nodes = {n.get("id"): n for n in net.get("nodes") or []}
    edges = net.get("edges") or []
    g_nodes = set()
    for e in edges:
        for end in ("source", "target"):
            if e.get(end) not in nodes:
                hits.append({
                    "check": "broken_edge", "severity": "error", "edge": e.get("id"),
                    "detail": f"edge {e.get('id')} points at a node that does not exist {e.get(end)!r}",
                })
        if e.get("type") == "G":
            g_nodes.add(e.get("source"))
            g_nodes.add(e.get("target"))
    # -- connectivity: every listed node must be reachable through the edge list
    ids = [nid for nid in nodes]
    parent = {nid: nid for nid in ids}

    def find(a):
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a

    for e in edges:
        s_, t_ = e.get("source"), e.get("target")
        if s_ in parent and t_ in parent:
            parent[find(s_)] = find(t_)
    comps = {}
    for nid in ids:
        comps.setdefault(find(nid), []).append(nid)
    if len(comps) > 1:
        groups = sorted(comps.values(), key=len, reverse=True)
        sizes = " | ".join(f"{len(g)}" for g in groups)
        stray = [x for g in groups[1:] for x in g]
        hits.append({
            "check": "disconnected", "severity": "error",
            "detail": f"graph split into {len(groups)} piece(s) ({sizes}); nodes not wired into the history: {', '.join(stray[:8])}",
        })
    return hits, {"nodes": nodes, "edges": edges, "g_nodes": g_nodes}


def check_text_vs_graph(tree: dict, net: dict) -> list[dict]:
    hits: list[dict] = []
    labels = []
    for nid, node in net["nodes"].items():
        lab = (node.get("label") or "").strip()
        # "Latin agere" -> "agere"
        short = _strip_period(lab)
        if len(_norm(short)) >= 4:
            labels.append((nid, lab, short))
    for _, text in _walk_strings(tree):
        if len(text) < 40 or not NEGATION.search(text):
            continue
        for sent in _sentences(text):
            if not NEGATION.search(sent):
                continue
            for nid, lab, short in labels:
                if short and short.lower() in sent.lower():
                    if nid in net["g_nodes"]:
                        hits.append({
                            "check": "text_vs_graph", "severity": "observe", "node": nid,
                            "detail": f"this sentence says 'no relation', but node {lab} is wired to G (genetic) edges in the graph: {sent[:160]}",
                        })
                    break
    return hits


def check_tree(tree: dict, prose: bool = False) -> dict:
    """Run the machine checks. `prose=True` adds the text-vs-graph channel,
    which on 5 real hits was wrong 5/5 times (see notes), so it is off by
    default."""
    hits = check_chain(tree)
    net_hits, net = check_network(tree)
    hits += net_hits
    if prose:
        hits += check_text_vs_graph(tree, net)
    for h in hits:
        # de-duplicate the same sentence reported for several nodes
        pass
    return {
        "word": (tree.get("$meta") or {}).get("word"),
        "errors": [h for h in hits if h["severity"] == "error"],
        "observations": [h for h in hits if h["severity"] != "error"],
    }


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="machine-side form checks for etymology trees")
    ap.add_argument("files", nargs="*", help="one or more *_batch.json files")
    ap.add_argument("--batch", default="", help="directory of *_batch.json files")
    ap.add_argument("--json", default="", help="write the full report here")
    ap.add_argument("--with-prose", action="store_true",
                    help="also run the prose-vs-graph channel (noisy; off by default)")
    args = ap.parse_args(argv)

    paths = [Path(p) for p in args.files]
    if args.batch:
        paths += sorted(Path(args.batch).glob("*_batch.json"))
    if not paths:
        ap.error("give at least one file, or --batch DIR")

    reports = []
    for p in paths:
        try:
            tree = json.loads(p.read_text(encoding="utf-8"))
        except Exception as exc:  # noqa: BLE001
            print(f"[skip] {p}: {exc}")
            continue
        rep = check_tree(tree, prose=args.with_prose)
        rep["file"] = str(p)
        reports.append(rep)
        n_e, n_o = len(rep["errors"]), len(rep["observations"])
        print(f"{rep['word'] or p.name:<12} errors={n_e} observe={n_o}  {p}")
        for h in rep["errors"] + rep["observations"]:
            print(f"   - [{h['severity']}] {h['check']}: {h['detail']}")

    total_e = sum(len(r["errors"]) for r in reports)
    total_o = sum(len(r["observations"]) for r in reports)
    print(f"\ntotal: {len(reports)} trees / errors={total_e} / observe={total_o}")

    if args.json:
        Path(args.json).write_text(json.dumps(reports, ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"report written to {args.json}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
