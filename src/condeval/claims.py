#!/usr/bin/env python3
"""claims.py — cut a produced tree into claims whose evidence can be checked one by one.

Hard rule: **this step calls no model**. It only splits what has already been
written into the smallest units that can each be asked "what makes you say that".

Split (the six kinds fixed on 2026-09-18, see
notes/2026-09-18_core-problem-confidence-calibration.md):
    root form / intermediate forms (each stop on the chain) / sound change /
    semantic change / cognates / borrowing or inheritance
plus two kinds that actually occur in this tree:
    edge (one concrete "from A to B by mechanism M") / hypothesis (carries its
    own falsification condition)

The claim `text` built below is prompt material — it is rendered into the
evidence prompt, so it stays in the project's working language.

Usage:
    python3 src/condeval/claims.py <batch.json>            # print the list
    python3 src/condeval/claims.py <batch.json> --json     # emit JSON
"""
import json
import sys
from pathlib import Path

# claim labels stay in the project's working language: they are injected into the evidence prompt
CLAIM_KINDS = {
    "root": "the root form and its identity",
    "edge": "one step in the chain (A → B, by mechanism M)",
    "sem": "one station of the semantic development",
    "cognate": "the existence and identity of cognates / sister words",
    "borrow": "borrowing or inheritance",
    "hyp": "a hypothesis (with its own falsification condition)",
}


def _s(v, n=400):
    """Flatten any field to one line; truncate if too long."""
    if v is None:
        return ""
    if isinstance(v, (dict, list)):
        v = json.dumps(v, ensure_ascii=False)
    return " ".join(str(v).split())[:n]


def extract(batch: dict) -> list[dict]:
    word = (batch.get("$meta") or {}).get("word") or "?"
    out: list[dict] = []

    # 1) root
    root = (batch.get("reconstruction") or {}).get("root") or {}
    if root.get("present", True) and root.get("form"):
        out.append({
            "id": "C-root",
            "kind": "root",
            "text": f"The root form of this word is {root.get('form')} ({_s(root.get('gloss'), 200)}), "
                    f"and it is the source of {_s(root.get('ancestor_of'), 200)}.",
            "falsification": _s(root.get("falsification"), 600),
            "ref": "reconstruction.root",
        })

    # 2) stops on the chain
    for st in (batch.get("reconstruction") or {}).get("chain") or []:
        tag = st.get("stage", "?")
        out.append({
            "id": f"C-stage{tag}",
            "kind": "edge",
            "text": f"Station {tag}: {st.get('from')} → {st.get('form')}"
                    f" ({_s(st.get('to'), 120)}), by the mechanism: {_s(st.get('mechanism'), 400)}",
            "falsification": "",
            "ref": f"reconstruction.chain[{tag}]",
        })

    # 3) edges on the graph (finer than chain: one per mechanism)
    net = batch.get("network") or {}
    nodes = {n.get("id"): n for n in net.get("nodes") or []}
    for e in net.get("edges") or []:
        src = (nodes.get(e.get("source")) or {}).get("label") or e.get("source")
        dst = (nodes.get(e.get("target")) or {}).get("label") or e.get("target")
        out.append({
            "id": f"C-{e.get('id')}",
            "kind": "edge",
            "text": f"{src} → {dst} (edge type {e.get('type')}), mechanism: {_s(e.get('mechanism'), 400)}."
                    f" Interpretation: {_s(e.get('interpretation'), 300)}",
            "falsification": "",
            "ref": f"network.edges[{e.get('id')}]",
        })

    # 4) semantic change
    for s in (batch.get("semantic_trajectory") or {}).get("stages") or []:
        out.append({
            "id": f"C-{s.get('id')}",
            "kind": "sem",
            "text": f"Semantic station \"{_s(s.get('label'), 160)}\": {_s(s.get('prose'), 400)}",
            "falsification": "",
            "ref": f"semantic_trajectory.stages[{s.get('id')}]",
        })

    # 5) cognates
    for i, m in enumerate((batch.get("collateral_family") or {}).get("members") or [], 1):
        name = m if isinstance(m, str) else _s(m, 160)
        out.append({
            "id": f"C-cog{i}",
            "kind": "cognate",
            "text": f"\"{name}\" is cognate with {word} (or lies in the cognate set; identity as the article states it).",
            "falsification": "",
            "ref": f"collateral_family.members[{i - 1}]",
        })

    # 6) borrowing / inheritance
    bt = batch.get("borrowing_transmission") or {}
    if bt.get("present"):
        out.append({
            "id": "C-borrow",
            "kind": "borrow",
            "text": f"The word's transmission (borrowing or inheritance / single or multiple sources): {_s(bt.get('prose'), 600)}",
            "falsification": "",
            "ref": "borrowing_transmission",
        })

    # 7) hypotheses
    for h in batch.get("hypotheses") or []:
        out.append({
            "id": f"C-{h.get('id')}",
            "kind": "hyp",
            "text": f"Hypothesis \"{_s(h.get('title'), 200)}\": {_s(h.get('prose'), 500)}",
            "falsification": _s(h.get("falsified_by"), 500),
            "ref": f"hypotheses[{h.get('id')}]",
        })

    # 8) sound change (one block; it already lives in phonology_orthography.prose)
    ph = batch.get("phonology_orthography") or {}
    if ph.get("present") and ph.get("prose"):
        out.append({
            "id": "C-phon",
            "kind": "edge",
            "text": f"Sound-change account: {_s(ph.get('prose'), 700)}",
            "falsification": "",
            "ref": "phonology_orthography",
        })

    return out


def main(argv):
    if len(argv) < 2:
        raise SystemExit(__doc__)
    batch = json.loads(Path(argv[1]).read_text(encoding="utf-8"))
    cs = extract(batch)
    if "--json" in argv:
        print(json.dumps(cs, ensure_ascii=False, indent=1))
        return
    from collections import Counter
    c = Counter(x["kind"] for x in cs)
    print(f"{len(cs)} claims：" + " · ".join(f"{CLAIM_KINDS[k]} {v}" for k, v in c.items()))
    for x in cs:
        print(f"\n[{x['id']}] {x['text'][:160]}")


if __name__ == "__main__":
    main(sys.argv)
