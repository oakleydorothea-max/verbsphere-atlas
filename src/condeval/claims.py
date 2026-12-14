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
    "root": "根的形式与身份",
    "edge": "链上一节（A → B，由机制 M）",
    "sem": "语义演变的一站",
    "cognate": "同源/姐妹词的存在与身份",
    "borrow": "借词还是继承",
    "hyp": "一条假设（自带证伪条件）",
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
            "text": f"这个词的根形式是 {root.get('form')}（{_s(root.get('gloss'), 200)}），"
                    f"并且是 {_s(root.get('ancestor_of'), 200)} 的来源。",
            "falsification": _s(root.get("falsification"), 600),
            "ref": "reconstruction.root",
        })

    # 2) stops on the chain
    for st in (batch.get("reconstruction") or {}).get("chain") or []:
        tag = st.get("stage", "?")
        out.append({
            "id": f"C-stage{tag}",
            "kind": "edge",
            "text": f"第 {tag} 站：{st.get('from')} → {st.get('form')}"
                    f"（{_s(st.get('to'), 120)}），机制是：{_s(st.get('mechanism'), 400)}",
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
            "text": f"{src} → {dst}（边类型 {e.get('type')}），机制：{_s(e.get('mechanism'), 400)}。"
                    f"解读：{_s(e.get('interpretation'), 300)}",
            "falsification": "",
            "ref": f"network.edges[{e.get('id')}]",
        })

    # 4) semantic change
    for s in (batch.get("semantic_trajectory") or {}).get("stages") or []:
        out.append({
            "id": f"C-{s.get('id')}",
            "kind": "sem",
            "text": f"语义一站「{_s(s.get('label'), 160)}」：{_s(s.get('prose'), 400)}",
            "falsification": "",
            "ref": f"semantic_trajectory.stages[{s.get('id')}]",
        })

    # 5) cognates
    for i, m in enumerate((batch.get("collateral_family") or {}).get("members") or [], 1):
        name = m if isinstance(m, str) else _s(m, 160)
        out.append({
            "id": f"C-cog{i}",
            "kind": "cognate",
            "text": f"「{name}」与 {word} 同源（或在同源集合里，身份按原文所述）。",
            "falsification": "",
            "ref": f"collateral_family.members[{i - 1}]",
        })

    # 6) borrowing / inheritance
    bt = batch.get("borrowing_transmission") or {}
    if bt.get("present"):
        out.append({
            "id": "C-borrow",
            "kind": "borrow",
            "text": f"这个词的来路（借词还是继承 / 单一来源还是多源）：{_s(bt.get('prose'), 600)}",
            "falsification": "",
            "ref": "borrowing_transmission",
        })

    # 7) hypotheses
    for h in batch.get("hypotheses") or []:
        out.append({
            "id": f"C-{h.get('id')}",
            "kind": "hyp",
            "text": f"假设「{_s(h.get('title'), 200)}」：{_s(h.get('prose'), 500)}",
            "falsification": _s(h.get("falsified_by"), 500),
            "ref": f"hypotheses[{h.get('id')}]",
        })

    # 8) sound change (one block; it already lives in phonology_orthography.prose)
    ph = batch.get("phonology_orthography") or {}
    if ph.get("present") and ph.get("prose"):
        out.append({
            "id": "C-phon",
            "kind": "edge",
            "text": f"音变描述：{_s(ph.get('prose'), 700)}",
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
