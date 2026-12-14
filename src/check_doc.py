#!/usr/bin/env python3
"""check_doc.py — zero-cost document self-consistency check (2026-11-01)

Why this script exists
======================
A 2026-11-01 audit found "the graph has no actu- node, yet the prose says is built on the stem actu-" —
that class of error is not the model getting a fact wrong, it is **two places in one document contradicting each other**.
Contradictions are machine-checkable: no money spent, no third model needed.

So this file does exactly one thing: **align the JSON and the rendered Markdown item by item**.
It cannot catch "said it wrong" (that needs an evaluation model), but it can catch "not consistent with itself".

What it checks (all deterministic, recomputable)
===============================================
  N1 nodes three ways   §11.1 inventory / §11.3+edge-table endpoints / §11.4 graph / JSON
  E1 edge table         every row of §11.3 == every edge in the JSON
  E2 graph agrees       every arrow of §11.4 == every edge in the JSON, hung under the right target node
  E3 no dangling edges  no edge whose endpoint is absent from the node table (would be dropped silently)
  G1 connectivity       computed component count == the number stated in §11.5
  G2 cut vertices       computed cut-vertex set == the set listed in §11.5 (and load-bearing/terminal groups sum to all)
  G3 degree/betweenness every degree / betweenness in §11.5 == recomputed value (betweenness tolerance 1e-4)
  G4 longest path       §11.5 node chain ↔ edge-id chain aligned hop by hop, same direction, ends match recomputation
  G5 count self-report  the "N nodes / M edges" footnote of §11.4 == computed
  R1 reference integrity every N#/E# appearing in the body really exists (most fragile after renumbering)
  R2 phonology          the IPA of a single word (>5 chars) must also appear among the §11.1 nodes
  R3 version self-report the claim that §11.4/§11.5 are script-produced is present

Usage
=====
    python3 src/check_doc.py spec/smoke/batch_noleak_flash/actually_batch.json \
                             spec/smoke/batch_noleak_flash/actually_batch_rendered.md
    # batch: auto-pair *.json + *_rendered.md in the same directory
    python3 src/check_doc.py --dir spec/smoke/batch_noleak_flash

Exit code: 0 all pass / 1 some FAIL / 2 misuse

⚠️ Boundaries (stated plainly so nobody treats this as a quality certificate)
  · It does not judge whether the content is right, the evidence sufficient, or the confidence sensible.
  · It only guarantees "the document does not fight itself". An error that is consistent throughout gets not one word.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import network_metrics as nm  # noqa: E402

NODE_RE = re.compile(r"^\|\s*(N\d+)\s*\|")
EDGE_ROW_RE = re.compile(r"^\|\s*(E\d+)\s*\|\s*(N\d+)\s*\|\s*(N\d+)\s*\|\s*([^|]*?)\s*\|")
INV_ROW_RE = re.compile(r"^\|\s*(N\d+)\s*\|\s*([^|]*?)\s*\|\s*([^|]*?)\s*\|")
GRAPH_NODE_RE = re.compile(r"^L(\d+)\s+(N\d+)\s*(.*)$")
GRAPH_ARROW_RE = re.compile(r"^\s+←\s*(N\d+)\s*\(([^)]*)\)\s*\[(E\d+)\]")
WORD_IPA_RE = re.compile(r"/([^/\s]{6,30})/")


def section(md: str, tag: str, nxt: list[str]) -> str:
    """Return the body between `### §tag` and the next given heading."""
    start = md.find(f"### §{tag}")
    if start < 0:
        return ""
    end = len(md)
    for t in nxt:
        i = md.find(f"### §{t}", start + 1)
        if i > 0:
            end = min(end, i)
    return md[start:end]


def parse_inventory(sec: str):
    rows = {}
    for line in sec.splitlines():
        m = INV_ROW_RE.match(line)
        if m:
            rows[m.group(1)] = {"label": m.group(2), "type": m.group(3)}
    return rows


def parse_edge_table(sec: str):
    rows = []
    for line in sec.splitlines():
        m = EDGE_ROW_RE.match(line)
        if m:
            rows.append({"id": m.group(1), "source": m.group(2),
                         "target": m.group(3), "type": m.group(4)})
    return rows


def parse_graph(sec: str):
    """Return (node id order, arrow list [(edge id, source, hung under which node)])"""
    nodes, arrows, cur = [], [], None
    for line in sec.splitlines():
        m = GRAPH_NODE_RE.match(line)
        if m:
            cur = m.group(2)
            nodes.append(cur)
            continue
        a = GRAPH_ARROW_RE.match(line)
        if a:
            arrows.append((a.group(3), a.group(1), cur))
    return nodes, arrows


class Report:
    def __init__(self):
        self.rows = []

    def add(self, tag, ok, detail="", warn=False):
        self.rows.append({"tag": tag, "ok": ok, "detail": detail, "warn": warn})

    def fails(self):
        return [r for r in self.rows if not r["ok"] and not r["warn"]]

    def show(self, name=""):
        print(f"\n===== {name} =====")
        for r in self.rows:
            mark = "✅" if r["ok"] else ("⚠️" if r["warn"] else "❌")
            print(f"{mark} {r['tag']:<10} {r['detail']}")
        n_ok = sum(1 for r in self.rows if r["ok"])
        n_warn = sum(1 for r in self.rows if not r["ok"] and r["warn"])
        tail = f" ({n_warn} more item(s) for a human to look at)" if n_warn else ""
        print(f"—— {n_ok}/{len(self.rows)} passed{tail}")
        return not self.fails()


def check(word_json: dict, md: str) -> Report:
    rep = Report()
    net = word_json.get("network") or {}
    jnodes = [n for n in net.get("nodes", []) if n.get("id")]
    jedges = net.get("edges", [])
    jids = [n["id"] for n in jnodes]
    jlabels = {n["id"]: n.get("label", "") for n in jnodes}

    s_inv = section(md, "11.1", ["11.2"])
    s_edge = section(md, "11.3", ["11.4"])
    s_graph = section(md, "11.4", ["11.5"])
    s_met = section(md, "11.5", ["12"])

    inv = parse_inventory(s_inv)
    trows = parse_edge_table(s_edge)
    gnodes, garrows = parse_graph(s_graph)
    m = nm.compute(jnodes, jedges)

    # ── N1 nodes agree in three places ─────────────────────
    problems = []
    if set(inv) != set(jids):
        problems.append(f"§11.1 differs from JSON: extra {sorted(set(inv) - set(jids))} missing {sorted(set(jids) - set(inv))}")
    if set(gnodes) != set(jids):
        problems.append(f"§11.4 differs from JSON: extra {sorted(set(gnodes) - set(jids))} missing {sorted(set(jids) - set(gnodes))}")
    if len(gnodes) != len(set(gnodes)):
        problems.append("§11.4 repeats a node")
    ends = {e.get("source") for e in jedges} | {e.get("target") for e in jedges}
    if not ends <= set(jids):
        problems.append(f"edge-table endpoints not in the node table: {sorted(ends - set(jids))}")
    for nid, row in inv.items():
        if nid in jlabels and row["label"] and row["label"] != jlabels[nid]:
            problems.append(f"{nid} label differs between §11.1 and JSON")
    rep.add("N1 nodes", not problems, f"{len(jids)} nodes agree in three places" if not problems else "; ".join(problems[:4]))

    # ── E1 edge table agrees ───────────────────────────────
    jkey = sorted((e.get("id"), e.get("source"), e.get("target")) for e in jedges)
    tkey = sorted((e["id"], e["source"], e["target"]) for e in trows)
    ok = jkey == tkey
    rep.add("E1 edge table", ok,
            f"{len(trows)} rows == {len(jedges)} edges" if ok
            else f"§11.3 {len(trows)} rows / JSON {len(jedges)} edges, difference "
                 f"{sorted(set(jkey) ^ set(tkey))[:3]}")

    # ── E2 graph agrees ────────────────────────────────────
    etgt = {e.get("id"): e.get("target") for e in jedges}
    esrc = {e.get("id"): e.get("source") for e in jedges}
    bad = []
    seen = []
    for eid, src, under in garrows:
        seen.append(eid)
        if eid not in etgt:
            bad.append(f"{eid} is in the graph but not in the edge table")
        elif (src, under) != (esrc[eid], etgt[eid]):
            bad.append(f"{eid} drawn as {src}→{under}, edge table says {esrc[eid]}→{etgt[eid]}")
    if len(seen) != len(set(seen)):
        dup = sorted({x for x in seen if seen.count(x) > 1})
        bad.append(f"drawn twice: {dup[:3]}")
    missing = set(etgt) - set(seen)
    if missing:
        bad.append(f"in the edge table but not drawn: {sorted(missing)[:4]}")
    rep.add("E2 edge graph", not bad,
            f"{len(garrows)} arrows aligned one by one" if not bad else "; ".join(bad[:4]))

    # ── E3 no dangling edges ───────────────────────────────
    sk = m["skipped_edges"]
    rep.add("E3 dangling edges", not sk,
            "none" if not sk else f"{len(sk)} with a missing endpoint: {[s['edge'] for s in sk][:4]}")

    # ── G1 connectivity ────────────────────────────────────
    line = next((l for l in s_met.splitlines() if l.startswith("- **Connectivity")), "")
    stated = re.search(r"\*\*Connectivity\.\*\*\s*(\d+)\s*connected", line)
    ok = bool(stated) and int(stated.group(1)) == m["components"]
    rep.add("G1 connectivity", ok,
            f"computed {m['components']} component(s), text says {stated.group(1) if stated else 'nothing'}")

    # ── G2 cut vertices ────────────────────────────────────
    aps = set(m["articulation_points"])
    stated_n = re.search(r"\*\*Cut vertices\.\*\*\s*(\d+) of (\d+)", s_met)
    load_leaf = set()
    for l in s_met.splitlines():
        if "*Load-bearing*" in l:
            load_leaf |= set(re.findall(r"\b(N\d+) \(", l))
        if "*Terminal-branch nodes*" in l:
            tail = l.split("：")[-1] if "：" in l else l.split(":")[-1]
            load_leaf |= set(re.findall(r"\b(N\d+)\b", tail))
    bad = []
    if stated_n and int(stated_n.group(1)) != len(aps):
        bad.append(f"states {stated_n.group(1)}, computed {len(aps)}")
    if load_leaf and load_leaf != aps:
        bad.append(f"listed set differs from computed: computed-listed {sorted(aps - load_leaf)} listed-computed {sorted(load_leaf - aps)}")
    if not stated_n:
        bad.append("§11.5 has no cut-vertex conclusion line")
    rep.add("G2 cut vertices", not bad,
            f"{len(aps)}, matches the computation" if not bad else "; ".join(bad[:3]))

    # ── G3 degree / betweenness ────────────────────────────
    bad = []
    bc_exp = {d["id"]: d["score"] for d in m["betweenness"]}
    for nid, val in re.findall(r"(N\d+) \([^;]*?;\s*(0\.\d+)\)", s_met):
        if nid in bc_exp and abs(bc_exp[nid] - float(val)) > 1e-4:
            bad.append(f"{nid} betweenness states {val}, computed {bc_exp[nid]}")
    for nid, val in re.findall(r"(N\d+) \([^;]*?;\s*degree (\d+)\)", s_met):
        if nid in m["degree"] and m["degree"][nid] != int(val):
            bad.append(f"{nid} degree states {val}, computed {m['degree'][nid]}")
    rep.add("G3 degree/betweenness", not bad, "every value matches" if not bad else "; ".join(bad[:4]))

    # ── G4 longest path ────────────────────────────────────
    lp = m["longest_path"]
    taken = re.search(r"(N\d+(?:\s*→\s*N\d+)+)\s*\((\d+) edges, edge ids ([^)]+)\)", s_met)
    bad = []
    if not taken:
        bad.append("§11.5 has no longest-path conclusion")
    else:
        chain = [x.strip() for x in taken.group(1).split("→")]
        eids = [x.strip() for x in taken.group(3).split(",")]
        if int(taken.group(2)) != len(eids):
            bad.append(f"states {taken.group(2)} edges, listed {len(eids)} id(s)")
        if len(eids) != len(chain) - 1:
            bad.append(f"{len(chain)} nodes vs {len(eids)} edges")
        for i, eid in enumerate(eids):
            if eid not in esrc:
                bad.append(f"{eid} does not exist")
            elif (esrc[eid], etgt[eid]) != (chain[i], chain[i + 1]):
                bad.append(f"{eid} is {esrc[eid]}→{etgt[eid]}, the chain walks {chain[i]}→{chain[i + 1]}")
        if chain != lp["nodes"]:
            bad.append("differs from the longest path the script recomputes")
    rep.add("G4 longest path", not bad,
            f"{lp['edge_count']} edges, aligned hop by hop" if not bad else "; ".join(bad[:4]))

    # ── G5 count self-report ───────────────────────────────
    foot = re.search(r"_(\d+) nodes / (\d+) edges", s_graph)
    ok = bool(foot) and (int(foot.group(1)), int(foot.group(2))) == (m["node_count"], m["used_edge_count"])
    rep.add("G5 counts", ok,
            f"{m['node_count']} nodes / {m['used_edge_count']} edges, self-report matches" if ok else "§11.4 footnote numbers do not match the computation")

    # ── R1 reference integrity ─────────────────────────────
    refN = set(re.findall(r"\bN\d+\b", md))
    refE = set(re.findall(r"\bE\d+\b", md))
    eids_all = {e.get("id") for e in jedges}
    bad = []
    if refN - set(jids):
        bad.append(f"references nonexistent nodes {sorted(refN - set(jids))[:5]}")
    if refE - eids_all:
        bad.append(f"references nonexistent edges {sorted(refE - eids_all)[:5]}")
    rep.add("R1 references", not bad, f"{len(refN)} node references / {len(refE)} edge references all exist"
            if not bad else "; ".join(bad))

    # ── R2 phonology ───────────────────────────────────────
    in_labels = set()
    for lab in jlabels.values():
        in_labels |= set(WORD_IPA_RE.findall(lab or ""))
    used = set(WORD_IPA_RE.findall(md))
    orphan = {u for u in used if u not in in_labels}
    rep.add("R2 phonology", not orphan,
            f"{len(used)} whole-word transcriptions all appear in the node table" if not orphan
            else f"in the prose but not in the node table: {sorted(orphan)[:6]} — check whether they are earlier stages of the same word "
                 f"(a legitimate intermediate state) or disagree with the graph nodes", warn=True)

    # ── R3 claim present ───────────────────────────────────
    decl = "computed from the edge list — no model participation" in s_graph
    rep.add("R3 claim", decl, "§11.4/§11.5 are marked as script-computed" if decl else "the 'script-computed' statement is missing")
    return rep


def main(argv):
    pairs = []
    if len(argv) == 3 and argv[1] == "--dir":
        d = Path(argv[2])
        for j in sorted(d.glob("*.json")):
            md = j.with_name(j.stem.replace("_batch", "_batch_rendered") + ".md")
            if not md.exists():
                md = j.with_name(j.stem + "_rendered.md")
            if md.exists():
                pairs.append((j, md))
        if not pairs:
            print("no matchable json + rendered.md pair found")
            return 2
    elif len(argv) == 3:
        pairs = [(Path(argv[1]), Path(argv[2]))]
    else:
        print(__doc__)
        return 2

    all_ok = True
    for jp, mp in pairs:
        word_json = json.loads(jp.read_text(encoding="utf-8"))
        md = mp.read_text(encoding="utf-8")
        all_ok &= check(word_json, md).show(f"{jp.name} ↔ {mp.name}")
    return 0 if all_ok else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
