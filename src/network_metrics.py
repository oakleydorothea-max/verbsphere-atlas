#!/usr/bin/env python3
"""network_metrics.py — compute structural quantities from an edge list, for §11.4 / §11.5 rendering.

Why this file exists (2026-10-30)
---------------------------------
From v0.3 on the prompt said "graph metrics are computed by a script from your edge list", but **that script was never written**,
and the renderer had no §11.4 / §11.5 sections either → the model was forbidden to compute them and nobody downstream did,
so both sections were silently dropped. This file pays that debt: zero tokens, deterministic, recomputable.

Conventions (stated plainly, so they are not treated as "close enough" later)
---------------------------------------------------------------------------
- The graph is read as **directed** (source → target), but **centrality / cut vertices are computed on the undirected version**:
  in an etymology graph "which two traditions does this connect" is an undirected question; direction only serves longest paths and levels.
  Both sets of numbers are printed, so the difference is never hidden.
- betweenness = Brandes (undirected, unweighted), normalised to [0,1] (divided by (n-1)(n-2)/2).
- cut vertices = Tarjan (undirected).
- longest path = first break cycles by finding back edges with DFS to get a DAG, then longest path in topological order;
  **the number of broken cycles must be printed too** — a cycle means the tree contains a two-way/looping relation and the reader deserves to know.
- path count = DP counting on the **cycle-broken DAG** (capped at 999, above that reported as "999+").

Usage
-----
    python3 src/network_metrics.py --selftest
    from network_metrics import compute, render_graph_block, render_metrics_block
"""
from __future__ import annotations

import json
from collections import defaultdict, deque

PATH_CAP = 999


# ── graph construction ────────────────────────────────────
def _build(nodes, edges):
    ids = [n.get("id") for n in nodes if n.get("id")]
    index = {nid: i for i, nid in enumerate(ids)}
    adj_out = defaultdict(list)   # i -> [(j, edge)]
    adj_in = defaultdict(list)
    undirected = defaultdict(set)
    skipped = []
    for e in edges:
        s, t = e.get("source"), e.get("target")
        if s not in index or t not in index:
            skipped.append({"edge": e.get("id"), "source": s, "target": t,
                            "why": "endpoint not in node list"})
            continue
        i, j = index[s], index[t]
        adj_out[i].append((j, e))
        adj_in[j].append((i, e))
        if i != j:
            undirected[i].add(j)
            undirected[j].add(i)
    return ids, index, adj_out, adj_in, undirected, skipped


# ── undirected: cut vertices (Tarjan) ──────────────────────
def _articulation_points(n, undirected):
    disc = [-1] * n
    low = [0] * n
    parent = [-1] * n
    aps = set()
    timer = [0]
    for root in range(n):
        if disc[root] != -1:
            continue
        stack = [(root, iter(sorted(undirected.get(root, ()))))]
        disc[root] = low[root] = timer[0]
        timer[0] += 1
        children = 0
        while stack:
            u, it = stack[-1]
            advanced = False
            for v in it:
                if disc[v] == -1:
                    parent[v] = u
                    disc[v] = low[v] = timer[0]
                    timer[0] += 1
                    if u == root:
                        children += 1
                    stack.append((v, iter(sorted(undirected.get(v, ())))))
                    advanced = True
                    break
                if v != parent[u]:
                    low[u] = min(low[u], disc[v])
            if not advanced:
                stack.pop()
                if stack:
                    p = stack[-1][0]
                    low[p] = min(low[p], low[u])
                    if p != root and low[u] >= disc[p]:
                        aps.add(p)
        if children > 1:
            aps.add(root)
    return aps


# ── undirected: components / what is left after deleting a node ──
def _components(n, undirected, removed=frozenset()):
    """Return the component list of the undirected graph with the nodes in removed taken out; each component is a set of node indices."""
    seen = set(removed)
    comps = []
    for s in range(n):
        if s in seen:
            continue
        seen.add(s)
        comp = {s}
        q = deque([s])
        while q:
            u = q.popleft()
            for v in sorted(undirected.get(u, ())):
                if v not in seen:
                    seen.add(v)
                    comp.add(v)
                    q.append(v)
        comps.append(comp)
    return comps


def _detach(n, undirected, victim):
    """Sizes of the components after deleting victim (descending) — symmetric on both sides, the big remaining piece gets no favour."""
    comps = _components(n, undirected, removed={victim})
    return sorted((len(c) for c in comps), reverse=True)


# ── undirected: betweenness (Brandes) ──────────────────────
def _betweenness(n, undirected):
    bc = [0.0] * n
    for s in range(n):
        stack, preds = [], defaultdict(list)
        sigma = [0] * n
        dist = [-1] * n
        sigma[s] = 1
        dist[s] = 0
        q = deque([s])
        while q:
            v = q.popleft()
            stack.append(v)
            for w in sorted(undirected.get(v, ())):
                if dist[w] == -1:
                    dist[w] = dist[v] + 1
                    q.append(w)
                if dist[w] == dist[v] + 1:
                    sigma[w] += sigma[v]
                    preds[w].append(v)
        delta = [0.0] * n
        while stack:
            w = stack.pop()
            for v in preds[w]:
                if sigma[w]:
                    delta[v] += (sigma[v] / sigma[w]) * (1 + delta[w])
            if w != s:
                bc[w] += delta[w]
    for i in range(n):
        bc[i] /= 2.0          # every path is counted twice in an undirected graph
    norm = (n - 1) * (n - 2) / 2.0 if n > 2 else 1.0
    return [b / norm if norm else 0.0 for b in bc]


# ── directed: break cycles → DAG → longest path + path count ──
def _break_cycles(n, adj_out):
    """DFS for back edges; returns (dag_adj, back_edges). Deterministic order: nodes by id, adjacency sorted by target."""
    WHITE, GRAY, BLACK = 0, 1, 2
    color = [WHITE] * n
    back = []
    dag = defaultdict(list)
    for root in range(n):
        if color[root] != WHITE:
            continue
        stack = [(root, iter(sorted(adj_out.get(root, []))))]
        color[root] = GRAY
        while stack:
            u, it = stack[-1]
            advanced = False
            for j, e in it:
                if color[j] == GRAY:
                    back.append(e)
                    continue
                dag[u].append((j, e))
                if color[j] == WHITE:
                    color[j] = GRAY
                    stack.append((j, iter(sorted(adj_out.get(j, [])))))
                    advanced = True
                    break
                advanced = True
            if not advanced:
                color[u] = BLACK
                stack.pop()
    return dag, back


def _longest_path(n, dag):
    indeg = [0] * n
    for u in dag:
        for j, _ in dag[u]:
            indeg[j] += 1
    q = deque([i for i in range(n) if indeg[i] == 0])
    order = []
    while q:
        u = q.popleft()
        order.append(u)
        for j, _ in sorted(dag.get(u, [])):
            indeg[j] -= 1
            if indeg[j] == 0:
                q.append(j)
    best = [0] * n
    prev = [-1] * n
    prev_edge = [None] * n
    for u in order:
        for j, e in sorted(dag.get(u, [])):
            if best[u] + 1 > best[j]:
                best[j] = best[u] + 1
                prev[j] = u
                prev_edge[j] = e
    end = max(range(n), key=lambda i: (best[i], -i)) if n else -1
    path = []
    cur = end
    while cur != -1:
        path.append(cur)
        cur = prev[cur]
    path.reverse()
    path_edges = [prev_edge[x] for x in path[1:]]
    return path, path_edges, order


def _count_paths(n, dag, src, dst):
    if src is None or dst is None:
        return 0
    indeg = [0] * n
    for u in dag:
        for j, _ in dag[u]:
            indeg[j] += 1
    q = deque([i for i in range(n) if indeg[i] == 0])
    order = []
    while q:
        u = q.popleft()
        order.append(u)
        for j, _ in sorted(dag.get(u, [])):
            indeg[j] -= 1
            if indeg[j] == 0:
                q.append(j)
    cnt = [0] * n
    cnt[src] = 1
    for u in order:
        if not cnt[u]:
            continue
        for j, _ in dag.get(u, []):
            cnt[j] = min(PATH_CAP, cnt[j] + cnt[u])
    return cnt[dst]


# ── main computation ──────────────────────────────────────
def compute(nodes, edges):
    ids, index, adj_out, adj_in, undirected, skipped = _build(nodes, edges)
    n = len(ids)
    out_deg = {ids[i]: len(adj_out.get(i, [])) for i in range(n)}
    in_deg = {ids[i]: len(adj_in.get(i, [])) for i in range(n)}
    bc = _betweenness(n, undirected)
    aps = _articulation_points(n, undirected)
    dag, back = _break_cycles(n, adj_out)
    path, path_edges, _ = _longest_path(n, dag)
    betweenness = sorted(
        ({"id": ids[i], "score": round(bc[i], 4)} for i in range(n)),
        key=lambda d: (-d["score"], d["id"]))
    label = {nd.get("id"): nd.get("label", "") for nd in nodes}
    ntype = {nd.get("id"): nd.get("type", "") for nd in nodes}
    path_ids = [ids[i] for i in path]
    return {
        "node_count": n,
        "edge_count": len(edges),
        "used_edge_count": len(edges) - len(skipped),
        "skipped_edges": skipped,
        "out_degree": out_deg,
        "in_degree": in_deg,
        "degree": {ids[i]: out_deg[ids[i]] + in_deg[ids[i]] for i in range(n)},
        "betweenness": betweenness,
        "articulation_points": [ids[i] for i in sorted(aps)],
        "components": len(_components(n, undirected)),
        "detach": {ids[i]: _detach(n, undirected, i) for i in sorted(aps)},
        "cyclic_back_edges": [e.get("id") for e in back],
        "longest_path": {
            "nodes": path_ids,
            "edges": [e.get("id") for e in path_edges],
            "edge_count": len(path_edges),
            "path_count_capped": _count_paths(n, dag, path[0], path[-1]) if path else 0,
            "path_count_cap": PATH_CAP,
        },
        "labels": label,
        "types": ntype,
        "levels": _levels(n, index, ids, dag),
    }


def _levels(n, index, ids, dag):
    """Layer by the longest path from a source to each node, for ASCII graph ordering."""
    indeg = [0] * n
    for u in dag:
        for j, _ in dag[u]:
            indeg[j] += 1
    q = deque([i for i in range(n) if indeg[i] == 0])
    lvl = [0] * n
    seen = [0] * n
    while q:
        u = q.popleft()
        for j, _ in sorted(dag.get(u, [])):
            lvl[j] = max(lvl[j], lvl[u] + 1)
            seen[j] += 1
            if seen[j] == indeg[j]:
                q.append(j)
    return {ids[i]: lvl[i] for i in range(n)}


# ── rendering ─────────────────────────────────────────────
def _label_width(metrics, cap):
    """Pick the display width from the actual label lengths in this document (capped at cap) — no hard-coded 34/24 cut."""
    lens = [len((v or "").replace("\n", " ").strip()) for v in metrics["labels"].values()]
    return min(max(lens) if lens else cap, cap)


def _cut(lab, w):
    """Truncate only when too wide, and back off to a word boundary — no more `derivationa…` mid-word cuts."""
    if len(lab) <= w:
        return lab
    cut = lab[: w - 1]
    sp = cut.rfind(" ")
    if sp >= max(6, (w - 1) // 2):      # word boundary too far back — skip it, do not chop the phrase to two or three letters
        cut = cut[:sp]
    return cut.rstrip(" ,;/(:—-'") + "…"


def _short(metrics, nid, width=None):
    lab = (metrics["labels"].get(nid) or "").replace("\n", " ").strip()
    return _cut(lab, width or metrics.get("_width") or 34)


def _brief(metrics, nid, width=None):
    """For inline references: drop the parenthetical gloss, so `Latin actu- (noun stem of actus)` does not nest brackets."""
    lab = (metrics["labels"].get(nid) or "").replace("\n", " ").strip()
    if " (" in lab:
        head = lab.split(" (")[0]
        if len(head) >= 8:
            lab = head
    return _cut(lab, width or metrics.get("_width") or 34)


def render_graph_block(nodes, edges):
    m = compute(nodes, edges)
    L = ["### §11.4 Graph (computed from the edge list — no model participation)", ""]
    if not m["node_count"]:
        return "\n".join(L + ["_(empty network)_"])
    aps = set(m["articulation_points"])
    top_bc = m["betweenness"][0]["score"] if m["betweenness"] else 0.0
    star = {d["id"] for d in m["betweenness"] if d["score"] == top_bc and top_bc > 0}
    incoming = defaultdict(list)
    for e in edges:
        incoming[e.get("target")].append(e)
    by_level = defaultdict(list)
    for nid, lv in m["levels"].items():
        by_level[lv].append(nid)
    w = _label_width(m, 52)
    L.append("```")
    for lv in sorted(by_level):
        for nid in by_level[lv]:
            mark = ""
            if nid in aps:
                mark += " ▲"
            if nid in star:
                mark += " ★"
            L.append(f"L{lv}  {nid}  {_short(m, nid, w)}{mark}")
            for e in incoming.get(nid, []):
                L.append(f"       ← {e.get('source')} ({e.get('type')}) [{e.get('id')}]")
    L.append("```")
    L.append("")
    L.append(f"_{m['node_count']} nodes / {m['used_edge_count']} edges, "
             f"{m['components']} connected component(s). "
             "▲ = cut vertex (deleting it splits the undirected graph; what each one "
             "detaches is listed in §11.5); "
             "★ = highest betweenness. Levels = longest distance from a source node "
             "(cycles broken at back edges, listed in §11.5)._")
    return "\n".join(L)


def render_metrics_block(nodes, edges):
    m = compute(nodes, edges)
    L = ["### §11.5 Centrality and paths (computed, reproducible)", ""]
    if not m["node_count"]:
        return "\n".join(L + ["_(empty network)_"])
    L.append(f"- **Size.** {m['node_count']} nodes, {m['used_edge_count']} edges.")
    L.append(f"- **Connectivity.** {m['components']} connected component(s) on the undirected "
             "projection" + ("." if m["components"] == 1 else
                             " — i.e. the network is NOT a single piece; treat the separate "
                             "pieces as separate evidence chains."))
    w5 = min(_label_width(m, 46), 46)
    deg = sorted(m["degree"].items(), key=lambda kv: (-kv[1], kv[0]))
    if deg and deg[0][1] > 0:
        top = [(nid, d) for nid, d in deg if d == deg[0][1]]
        names = ", ".join(f"{nid} ({_short(m, nid, w5)}; degree {d})" for nid, d in top[:4])
        L.append(f"- **Most connected nodes.** {names}.")
    bc = [d for d in m["betweenness"] if d["score"] > 0][:5]
    if bc:
        L.append("- **Highest betweenness (brokers between traditions).** "
                 + ", ".join(f"{d['id']} ({_brief(m, d['id'], w5)}; {d['score']})" for d in bc) + ".")
    aps = m["articulation_points"]
    if aps:
        def _sizes(sz):
            head = " | ".join(str(s) for s in sz[:2])
            rest = sz[2:]
            if rest:
                cnt = {}
                for s in rest:
                    cnt[s] = cnt.get(s, 0) + 1
                head += " + " + " + ".join(f"{v}×{k}" if k > 1 else f"{v}"
                                           for v, k in sorted(cnt.items(), reverse=True))
            return head

        def _big_pieces(nid):
            return sum(1 for s in (m["detach"].get(nid) or []) if s >= 2)

        load = sorted([nid for nid in aps if _big_pieces(nid) >= 2],
                      key=lambda x: (-min(m["detach"][x][:2]), x))
        leaf = [nid for nid in aps if _big_pieces(nid) < 2]
        L.append(f"- **Cut vertices.** {len(aps)} of {m['node_count']} nodes, deleted, leave the "
                 "undirected graph in more than one piece (each deletion recomputed).")
        if load:
            L.append("  - *Load-bearing* — deletion splits the graph into at least two pieces of "
                     "≥ 2 nodes, so it separates two real sub-chains (piece sizes shown): "
                     + "; ".join(f"{nid} ({_brief(m, nid, w5)}) → {_sizes(m['detach'][nid])}"
                                 for nid in load) + ".")
        if leaf:
            L.append("  - *Terminal-branch nodes* — deletion only detaches nodes that no other edge "
                     "passes through, so the descent chain survives without them: "
                     + ", ".join(leaf) + ".")
        L.append("  - Being a cut vertex is a property of the graph's shape — a long descent chain "
                 "makes most of its nodes cut vertices. It is not evidence that the argument "
                 "depends on those nodes.")
    else:
        L.append("- **Cut vertices.** None: no single node, deleted, splits the undirected graph.")
    lp = m["longest_path"]
    if lp["edge_count"]:
        chain = " → ".join(f"{nid}" for nid in lp["nodes"])
        L.append(f"- **Longest transmission path.** {chain} "
                 f"({lp['edge_count']} edges, edge ids {', '.join(str(x) for x in lp['edges'])}). "
                 f"On the cycle-free version of the graph there are "
                 f"{lp['path_count_capped']}{'+' if lp['path_count_capped'] >= lp['path_count_cap'] else ''} "
                 "distinct paths from its first to its last node.")
    if m["cyclic_back_edges"]:
        L.append(f"- **Cycles.** {len(m['cyclic_back_edges'])} back edge(s) were excluded to compute "
                 f"the path ({', '.join(str(x) for x in m['cyclic_back_edges'])}): the relationship "
                 "between their endpoints is not one-way, so they carry no position on a linear chain.")
    if m["skipped_edges"]:
        L.append(f"- **Unusable edges.** {len(m['skipped_edges'])} edge(s) reference a node that does "
                 "not exist in the inventory and were excluded: "
                 + ", ".join(str(s['edge']) for s in m['skipped_edges']) + ".")
    L.append("")
    L.append("_All quantities above are computed by `src/network_metrics.py` from the edge list; "
             "nothing here is written by the generating model._")
    return "\n".join(L)


# ── selftest ──────────────────────────────────────────────
def _selftest():
    nodes = [{"id": f"N{i}", "label": f"node {i}", "type": "t", "definition": "d"} for i in range(1, 6)]
    # N1→N2→N3→N5, N2→N4→N5 ; N5→N2 back edge (cycle)
    edges = [
        {"id": "E1", "source": "N1", "target": "N2", "type": "G"},
        {"id": "E2", "source": "N2", "target": "N3", "type": "M"},
        {"id": "E3", "source": "N2", "target": "N4", "type": "S"},
        {"id": "E4", "source": "N3", "target": "N5", "type": "S"},
        {"id": "E5", "source": "N4", "target": "N5", "type": "S"},
        {"id": "E6", "source": "N5", "target": "N2", "type": "R"},
    ]
    m = compute(nodes, edges)
    assert m["node_count"] == 5 and m["used_edge_count"] == 6, m
    assert m["articulation_points"] == ["N2"], m["articulation_points"]
    assert m["longest_path"]["edge_count"] == 3, m["longest_path"]
    assert m["longest_path"]["nodes"] in (["N1", "N2", "N3", "N5"], ["N1", "N2", "N4", "N5"]), m["longest_path"]
    assert m["longest_path"]["path_count_capped"] == 2, m["longest_path"]
    assert [e for e in m["cyclic_back_edges"]] == ["E6"], m["cyclic_back_edges"]
    assert m["betweenness"][0]["id"] == "N2", m["betweenness"]
    # isolated node / dangling edge
    m2 = compute(nodes, [{"id": "E1", "source": "N1", "target": "N9", "type": "G"}])
    assert len(m2["skipped_edges"]) == 1, m2["skipped_edges"]
    assert m2["longest_path"]["edge_count"] == 0
    # empty network must not crash
    m3 = compute([], [])
    assert m3["node_count"] == 0
    assert "empty" in render_graph_block([], []).lower()
    block = render_graph_block(nodes, edges)
    assert "§11.4" in block and "▲" in block
    metrics = render_metrics_block(nodes, edges)
    assert "§11.5" in metrics and "Cut vertices" in metrics
    # 2026-11-01 fix 1: "what gets cut off" after deleting a node is really computed, not an adjective
    assert m["components"] == 1, m["components"]
    assert m["detach"] == {"N2": [3, 1]}, m["detach"]
    assert "Terminal-branch nodes" in metrics and "N2." in metrics, metrics
    assert "Load-bearing" not in metrics, metrics                    # in the toy graph N2 only drops leaves

    def _mk(i):
        return {"id": f"B{i}", "label": f"label {i}", "type": "t"}
    bn = [_mk(i) for i in range(1, 7)]
    be = [{"id": "BE1", "source": "B1", "target": "B2", "type": "G"},
          {"id": "BE2", "source": "B2", "target": "B3", "type": "M"},
          {"id": "BE3", "source": "B3", "target": "B4", "type": "S"},
          {"id": "BE4", "source": "B1", "target": "B5", "type": "B"},
          {"id": "BE5", "source": "B5", "target": "B6", "type": "S"}]
    mb = compute(bn, be)
    assert mb["detach"]["B2"] == [3, 2], mb["detach"]
    assert "Load-bearing" in render_metrics_block(bn, be)            # load-bearing only when both sides are ≥2
    assert "single point of failure" not in metrics          # that overreaching sentence has been deleted
    # 2026-11-01 fix 1: truncation backs off to a word boundary, no half words
    long_nodes = nodes + [{"id": "N6", "label": "Latin actualis 'belonging to what is in act, "
                                                 "actual as opposed to potential'", "type": "t"}]
    lm = compute(long_nodes, edges)
    s = _short(lm, "N6", 40)
    assert len(s) <= 40 and s.endswith("…"), (len(s), s)
    assert " " not in s[-3:] and not s[:-1].endswith("a"), s   # not cut in the middle of a word
    assert _short(lm, "N6", 200) == lm["labels"]["N6"]         # wide enough, no truncation
    # determinism: same input gives the same result twice
    assert json.dumps(compute(nodes, edges), sort_keys=True) == json.dumps(m, sort_keys=True)
    print("✅ network_metrics selftest: 24/24 passed")


if __name__ == "__main__":
    import sys
    if "--selftest" in sys.argv:
        _selftest()
    else:
        print(__doc__)
