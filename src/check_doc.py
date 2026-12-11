#!/usr/bin/env python3
"""check_doc.py — 零成本文档自洽检查（2026-11-01）

为什么有这只脚本
================
2026-11-01 审计出「图里没有 actu- 这个节点，散文却说 is built on the stem actu-」——
这类错不是模型说错了一个事实，而是**同一份文档里两个地方互相矛盾**。
互相矛盾的东西机器能查，不需要花一分钱、不需要第三个模型。

所以这里只做一件事：**把 JSON 与渲染后的 Markdown 逐项对齐**。
它查不出「说错了」（那要靠评估模型），但它能查出「自己跟自己不一样」。

查什么（全部确定性、可复算）
============================
  N1 节点三处一致    §11.1 清单 / §11.3+边表两端 / §11.4 图 / JSON
  E1 边表一致        §11.3 的每一行 == JSON 的每条边
  E2 图上一致        §11.4 的每条箭头 == JSON 的每条边，且挂在正确的目标节点下
  E3 无悬空边        没有端点不在节点表里的边（会被静默丢掉）
  G1 连通性          实算连通分量数 == §11.5 写的数
  G2 割点            实算割点集合 == §11.5 列的集合（且承重/末梢分组合计等于全部）
  G3 度数/介数        §11.5 里的每个 degree / 介数 == 重算值（介数容差 1e-4）
  G4 最长路           §11.5 的节点链 ↔ 边 id 链 逐环对齐、方向一致、首尾与重算一致
  G5 计数自述         §11.4 脚注的 "N nodes / M edges" == 实算
  R1 引用完整性       正文里出现的每个 N#/E# 都真实存在（重编号后最易失效）
  R2 音系一致         单个词的 IPA（>5 字符）必须也在 §11.1 节点里出现过
  R3 版本号自述       §11.4/§11.5 由脚本产出的声明存在

用法
====
    python3 src/check_doc.py spec/smoke/batch_noleak_flash/actually_batch.json \
                             spec/smoke/batch_noleak_flash/actually_batch_rendered.md
    # 批量：同目录下 *.json + *_rendered.md 自动配对
    python3 src/check_doc.py --dir spec/smoke/batch_noleak_flash

退出码：0 全过 / 1 有 FAIL / 2 用错

⚠️ 边界（写清楚，免得以后有人拿它当「质量合格证」）
  · 它不判断内容对不对、证据够不够、置信度合不合理。
  · 它只保证「文档内部不打架」。一处错误如果前后一致，它一个字也不会说。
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
    """取 `### §tag` 到下一个给定标题之间的正文。"""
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
    """返回 (节点 id 顺序, 箭头列表[(边id, 源, 挂在谁下面)])"""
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
        tail = f"（另有 {n_warn} 项待人工看一眼）" if n_warn else ""
        print(f"—— {n_ok}/{len(self.rows)} 通过{tail}")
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

    # ── N1 节点三处一致 ────────────────────────────────────
    problems = []
    if set(inv) != set(jids):
        problems.append(f"§11.1 与 JSON 不同：多 {sorted(set(inv) - set(jids))} 少 {sorted(set(jids) - set(inv))}")
    if set(gnodes) != set(jids):
        problems.append(f"§11.4 与 JSON 不同：多 {sorted(set(gnodes) - set(jids))} 少 {sorted(set(jids) - set(gnodes))}")
    if len(gnodes) != len(set(gnodes)):
        problems.append("§11.4 有节点重复出现")
    ends = {e.get("source") for e in jedges} | {e.get("target") for e in jedges}
    if not ends <= set(jids):
        problems.append(f"边表端点不在节点表：{sorted(ends - set(jids))}")
    for nid, row in inv.items():
        if nid in jlabels and row["label"] and row["label"] != jlabels[nid]:
            problems.append(f"{nid} 标签 §11.1 与 JSON 不一致")
    rep.add("N1 节点", not problems, f"{len(jids)} 节点三处一致" if not problems else "；".join(problems[:4]))

    # ── E1 边表一致 ───────────────────────────────────────
    jkey = sorted((e.get("id"), e.get("source"), e.get("target")) for e in jedges)
    tkey = sorted((e["id"], e["source"], e["target"]) for e in trows)
    ok = jkey == tkey
    rep.add("E1 边表", ok,
            f"{len(trows)} 行 == {len(jedges)} 条" if ok
            else f"§11.3 {len(trows)} 行 / JSON {len(jedges)} 条，差异 "
                 f"{sorted(set(jkey) ^ set(tkey))[:3]}")

    # ── E2 图上一致 ───────────────────────────────────────
    etgt = {e.get("id"): e.get("target") for e in jedges}
    esrc = {e.get("id"): e.get("source") for e in jedges}
    bad = []
    seen = []
    for eid, src, under in garrows:
        seen.append(eid)
        if eid not in etgt:
            bad.append(f"{eid} 图上有、边表没有")
        elif (src, under) != (esrc[eid], etgt[eid]):
            bad.append(f"{eid} 画成 {src}→{under}，边表是 {esrc[eid]}→{etgt[eid]}")
    if len(seen) != len(set(seen)):
        dup = sorted({x for x in seen if seen.count(x) > 1})
        bad.append(f"重复画：{dup[:3]}")
    missing = set(etgt) - set(seen)
    if missing:
        bad.append(f"边表有、图上没画：{sorted(missing)[:4]}")
    rep.add("E2 边图", not bad,
            f"{len(garrows)} 条箭头逐条对齐" if not bad else "；".join(bad[:4]))

    # ── E3 无悬空边 ───────────────────────────────────────
    sk = m["skipped_edges"]
    rep.add("E3 悬空边", not sk,
            "无" if not sk else f"{len(sk)} 条端点缺失：{[s['edge'] for s in sk][:4]}")

    # ── G1 连通性 ─────────────────────────────────────────
    line = next((l for l in s_met.splitlines() if l.startswith("- **Connectivity")), "")
    stated = re.search(r"\*\*Connectivity\.\*\*\s*(\d+)\s*connected", line)
    ok = bool(stated) and int(stated.group(1)) == m["components"]
    rep.add("G1 连通", ok,
            f"实算 {m['components']} 个连通块，文中 {stated.group(1) if stated else '未声明'}")

    # ── G2 割点 ───────────────────────────────────────────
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
        bad.append(f"说 {stated_n.group(1)} 个，实算 {len(aps)}")
    if load_leaf and load_leaf != aps:
        bad.append(f"列出的与实算不同：实算-列出 {sorted(aps - load_leaf)} 列出-实算 {sorted(load_leaf - aps)}")
    if not stated_n:
        bad.append("§11.5 没有割点结论行")
    rep.add("G2 割点", not bad,
            f"{len(aps)} 个，与实算一致" if not bad else "；".join(bad[:3]))

    # ── G3 度数 / 介数 ────────────────────────────────────
    bad = []
    bc_exp = {d["id"]: d["score"] for d in m["betweenness"]}
    for nid, val in re.findall(r"(N\d+) \([^;]*?;\s*(0\.\d+)\)", s_met):
        if nid in bc_exp and abs(bc_exp[nid] - float(val)) > 1e-4:
            bad.append(f"{nid} 介数 写 {val} 算 {bc_exp[nid]}")
    for nid, val in re.findall(r"(N\d+) \([^;]*?;\s*degree (\d+)\)", s_met):
        if nid in m["degree"] and m["degree"][nid] != int(val):
            bad.append(f"{nid} 度数 写 {val} 算 {m['degree'][nid]}")
    rep.add("G3 度/介数", not bad, "逐值一致" if not bad else "；".join(bad[:4]))

    # ── G4 最长路 ─────────────────────────────────────────
    lp = m["longest_path"]
    taken = re.search(r"(N\d+(?:\s*→\s*N\d+)+)\s*\((\d+) edges, edge ids ([^)]+)\)", s_met)
    bad = []
    if not taken:
        bad.append("§11.5 没有最长路结论")
    else:
        chain = [x.strip() for x in taken.group(1).split("→")]
        eids = [x.strip() for x in taken.group(3).split(",")]
        if int(taken.group(2)) != len(eids):
            bad.append(f"说 {taken.group(2)} 条边，列了 {len(eids)} 个 id")
        if len(eids) != len(chain) - 1:
            bad.append(f"{len(chain)} 个节点 vs {len(eids)} 条边")
        for i, eid in enumerate(eids):
            if eid not in esrc:
                bad.append(f"{eid} 不存在")
            elif (esrc[eid], etgt[eid]) != (chain[i], chain[i + 1]):
                bad.append(f"{eid} 是 {esrc[eid]}→{etgt[eid]}，链条走 {chain[i]}→{chain[i + 1]}")
        if chain != lp["nodes"]:
            bad.append("与脚本重算的最长路不同")
    rep.add("G4 最长路", not bad,
            f"{lp['edge_count']} 条边，逐环对齐" if not bad else "；".join(bad[:4]))

    # ── G5 计数自述 ───────────────────────────────────────
    foot = re.search(r"_(\d+) nodes / (\d+) edges", s_graph)
    ok = bool(foot) and (int(foot.group(1)), int(foot.group(2))) == (m["node_count"], m["used_edge_count"])
    rep.add("G5 计数", ok,
            f"{m['node_count']} 节点 / {m['used_edge_count']} 边，自述一致" if ok else "§11.4 脚注数字与实算不符")

    # ── R1 引用完整性 ─────────────────────────────────────
    refN = set(re.findall(r"\bN\d+\b", md))
    refE = set(re.findall(r"\bE\d+\b", md))
    eids_all = {e.get("id") for e in jedges}
    bad = []
    if refN - set(jids):
        bad.append(f"引用了不存在的节点 {sorted(refN - set(jids))[:5]}")
    if refE - eids_all:
        bad.append(f"引用了不存在的边 {sorted(refE - eids_all)[:5]}")
    rep.add("R1 引用", not bad, f"{len(refN)} 个节点引用 / {len(refE)} 个边引用全部存在"
            if not bad else "；".join(bad))

    # ── R2 音系一致 ───────────────────────────────────────
    in_labels = set()
    for lab in jlabels.values():
        in_labels |= set(WORD_IPA_RE.findall(lab or ""))
    used = set(WORD_IPA_RE.findall(md))
    orphan = {u for u in used if u not in in_labels}
    rep.add("R2 音系", not orphan,
            f"{len(used)} 个整词转写全部见于节点表" if not orphan
            else f"正文有、节点表没有：{sorted(orphan)[:6]} —— 看它们是同一词的递减阶段"
                 f"（合法的中间态）还是与图上节点说法不一致", warn=True)

    # ── R3 声明存在 ───────────────────────────────────────
    decl = "computed from the edge list — no model participation" in s_graph
    rep.add("R3 声明", decl, "§11.4/§11.5 标注了「脚本算的」" if decl else "缺「脚本算出」声明")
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
            print("没找到可配对的 json + rendered.md")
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
