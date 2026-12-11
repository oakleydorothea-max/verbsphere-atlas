#!/usr/bin/env python3
"""network_metrics.py — 从 edge list 计算结构量，供 §11.4 / §11.5 渲染。

为什么有这个文件（2026-10-30）
------------------------------
prompt 从 v0.3 起就写着「图论指标由脚本从你的 edge list 算」，但**那个脚本从来没写**，
渲染器也没有 §11.4 / §11.5 两节 → 模型被要求不许自己算，而下游也没人算，等于这两节
被静默删掉。本文件就是那笔欠账：零 token、确定性、可复算。

口径（写清楚，免得日后当成「差不多就行」）
----------------------------------------
- 图按**有向**读（source → target），但**中心性 / 割点按无向版计算**：
  词源图里「谁把哪两个传统接上了」是无向问题；方向只用于最长路径与层级。
  两套口径都打印，误差不会被藏着。
- betweenness = Brandes（无向，未加权），归一化到 [0,1]（除以 (n-1)(n-2)/2）。
- 割点 = Tarjan（无向）。
- 最长路径 = 先用 DFS 找 back edge 破环得到 DAG，再按拓扑序求最长路径；
  **破环数必须一起打印**——有环就说明这棵树里存在双向/循环关系，读者有权知道。
- 路径条数 = 在**破环后的 DAG** 上做 DP 计数（上限 999，超过记 "999+"）。

用法
----
    python3 src/network_metrics.py --selftest
    from network_metrics import compute, render_graph_block, render_metrics_block
"""
from __future__ import annotations

import json
from collections import defaultdict, deque

PATH_CAP = 999


# ── 图构造 ────────────────────────────────────────────────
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


# ── 无向：割点（Tarjan） ───────────────────────────────────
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


# ── 无向：连通块 / 删点后还剩什么 ──────────────────────────
def _components(n, undirected, removed=frozenset()):
    """返回无向图（去掉 removed 里的点）的连通块列表，每块是节点索引的 set。"""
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
    """删掉 victim 后各连通块的大小（降序）——两侧对称，不偏袒「剩下的那一大块」。"""
    comps = _components(n, undirected, removed={victim})
    return sorted((len(c) for c in comps), reverse=True)


# ── 无向：betweenness（Brandes） ────────────────────────────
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
        bc[i] /= 2.0          # 无向图每条路径数两次
    norm = (n - 1) * (n - 2) / 2.0 if n > 2 else 1.0
    return [b / norm if norm else 0.0 for b in bc]


# ── 有向：破环 → DAG → 最长路径 + 路径计数 ──────────────────
def _break_cycles(n, adj_out):
    """DFS 找 back edge；返回 (dag_adj, back_edges)。顺序确定性：节点按 id 顺序、邻接按 target 排序。"""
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


# ── 主计算 ────────────────────────────────────────────────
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
    """按「从源到该节点的最长路」分层，供 ASCII 图排序。"""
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


# ── 渲染 ─────────────────────────────────────────────────
def _label_width(metrics, cap):
    """按本文档实际标签长度决定显示宽度（上限 cap）——避免定点 34/24 硬切。"""
    lens = [len((v or "").replace("\n", " ").strip()) for v in metrics["labels"].values()]
    return min(max(lens) if lens else cap, cap)


def _cut(lab, w):
    """截断只在超宽时发生，且退到词边界——不再切出 `derivationa…` 这种词。"""
    if len(lab) <= w:
        return lab
    cut = lab[: w - 1]
    sp = cut.rfind(" ")
    if sp >= max(6, (w - 1) // 2):      # 词边界太靠前就算了，别把整句砍成两三个字
        cut = cut[:sp]
    return cut.rstrip(" ,;/(:—-'") + "…"


def _short(metrics, nid, width=None):
    lab = (metrics["labels"].get(nid) or "").replace("\n", " ").strip()
    return _cut(lab, width or metrics.get("_width") or 34)


def _brief(metrics, nid, width=None):
    """行内引用用：去掉括号里的补充说明，免得出 `Latin actu- (noun stem of actus)` 套括号。"""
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


# ── 自测 ─────────────────────────────────────────────────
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
    # 孤立点 / 悬空边
    m2 = compute(nodes, [{"id": "E1", "source": "N1", "target": "N9", "type": "G"}])
    assert len(m2["skipped_edges"]) == 1, m2["skipped_edges"]
    assert m2["longest_path"]["edge_count"] == 0
    # 空网络不得崩
    m3 = compute([], [])
    assert m3["node_count"] == 0
    assert "empty" in render_graph_block([], []).lower()
    block = render_graph_block(nodes, edges)
    assert "§11.4" in block and "▲" in block
    metrics = render_metrics_block(nodes, edges)
    assert "§11.5" in metrics and "Cut vertices" in metrics
    # 2026-11-01 修 1：删点后「切下去什么」是真算的，不是形容词
    assert m["components"] == 1, m["components"]
    assert m["detach"] == {"N2": [3, 1]}, m["detach"]
    assert "Terminal-branch nodes" in metrics and "N2." in metrics, metrics
    assert "Load-bearing" not in metrics, metrics                    # 玩具图里 N2 只掉叶子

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
    assert "Load-bearing" in render_metrics_block(bn, be)            # 两侧都 ≥2 才算承重
    assert "single point of failure" not in metrics          # 这句过头话已删
    # 2026-11-01 修 1：截断退词边界，不切出半个词
    long_nodes = nodes + [{"id": "N6", "label": "Latin actualis 'belonging to what is in act, "
                                                 "actual as opposed to potential'", "type": "t"}]
    lm = compute(long_nodes, edges)
    s = _short(lm, "N6", 40)
    assert len(s) <= 40 and s.endswith("…"), (len(s), s)
    assert " " not in s[-3:] and not s[:-1].endswith("a"), s   # 不是砍在词中间
    assert _short(lm, "N6", 200) == lm["labels"]["N6"]         # 够宽就不截
    # 确定性：同一输入两次结果一致
    assert json.dumps(compute(nodes, edges), sort_keys=True) == json.dumps(m, sort_keys=True)
    print("✅ network_metrics selftest: 24/24 通过")


if __name__ == "__main__":
    import sys
    if "--selftest" in sys.argv:
        _selftest()
    else:
        print(__doc__)
