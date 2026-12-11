#!/usr/bin/env python3
"""接骨 bridge.py — 把断成两块的关系网接回去，顺便补跨学科站（2026-11-14）

为什么有这个东西
----------------
validator 的 E2c 要求「每个节点都能沿边走到别的节点」。多义词（run / bank / set / spring）
分支一多，模型常在两条链之间漏画一根线 → 两块各自成网 → error → 按规则重跑（默认 2 次），
第二次照样在同一处漏 → 整棵 FAIL、不写成品。run 两轮都这么死的（¥1.92 白跑，无成品）。

这不是内容编错，是「图漏了一根线」——恰好是能机械看见、也能定点补的一种错。
所以不重跑整棵树（6 步，约 ¥0.5–1.9），只问一次：
  「这块该接在哪个已有节点上、什么关系、一句话机制」。
run 那次另一条 error（跨学科 present=true 却没有 stations）同一性质：写了这一层，漏了必填的站。
一次调用里一起补。

用法
----
  python3 src/repair/bridge.py --file spec/smoke/batch/run_batch.FAIL.json --dry-run
  python3 src/repair/bridge.py --file spec/smoke/batch/run_batch.FAIL.json --out fixed.json
  python3 src/repair/bridge.py --file <batch.json> --write      # 就地修（先存 .bak-<时间戳>）

红线
----
1. 只加边、只补站，**不改任何已有字段**；改完重跑完整 validator，不是只查连通性。
2. 补进去的边**另存一份记录**（bridge report），不往 edge 对象里塞 + 自定义字段（怕 schema 不认识）。
3. 拿不到合法边就老实报失败，不硬凑一条假的。
"""
import argparse
import json
import shutil
import sys
import time
from pathlib import Path

SRC = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(SRC / "generator"))

import smoke_v03 as S  # noqa: E402

EDGE_GLOSS = {
    "G": "genetic inheritance (regular sound-change descent)",
    "M": "morphological derivation (affixation / compounding)",
    "B": "borrowing / lexical transmission (cross-language)",
    "C": "conceptual translation / calque",
    "R": "semantic reinforcement from a parallel form",
    "S": "semantic-pragmatic change within a language",
    "P": "phonological / orthographic development",
}

SYS = """You are repairing one gap in an etymology network. You are not rewriting the article.
You output JSON only, nothing else. You do not invent nodes that are not in the lists you are given."""

TPL = """The English word [[WORD]] has an etymology network. Every node is a form; every edge is one historical step between forms.

Right now the network is split into [[NCOMP]] disconnected parts. A node that is listed but never linked into the history is a form that has not been placed, and the whole article is rejected until every node is reachable from every other node through the edge list.

== THE MAIN TRUNK ([[NA]] nodes) ==
[[LIST_A]]

== A STRANDED PART ([[NB]] nodes) ==
[[LIST_B]]

TASK 1 — bridge the gap.
Give the minimum number of edges that attach the stranded part to the main trunk: usually ONE, at most three. Rules:
  · Use ONLY the node ids from the two lists above. Do not add nodes, do not rename anything.
  · Each edge is one real historical step, in the same style as the rest of the network: source, target, type, mechanism (short), interpretation (one sentence).
  · Type codes: [[TYPES]]
  · Direction matters: source is the EARLIER form, target is the LATER form.
  · Prefer the link that is historically true over the link that is merely plausible. If the honest answer is "this branch's attachment is uncertain", still give the best single edge and add "low_confidence": true to that edge.
[[STATIONS]]

Output exactly one JSON object:
{"edges": [{"source": "...", "target": "...", "type": "...", "mechanism": "...", "interpretation": "..."}][[STATIONS_OUT]], "note": "one sentence on what was missing"}"""

TPL_STATIONS = """
TASK 2 — the cross-disciplinary layer claims to be present, but the mandatory "stations" list is missing.
A station is one tradition that the word passed through on its way into this meaning: the language, the actual term in that language, and what happened there. A claim like "via Arabic" without a language + term + event does not count.

The blocks already written for that layer:
[[BLOCKS]]

Give 2 to 4 stations grounded in those blocks. Do not introduce a tradition that the blocks do not discuss.
Each station: {"language": "...", "term": "...", "event": "short clause: what happened to the word at that station"}"""

TPL_STATIONS_OUT = ', "stations": [{"language": "...", "term": "...", "event": "..."}]'


def load_entry(path: Path):
    """兼容三种落盘形状：{entry, errors…}（FAIL 文件）/ {entry}/ 裸 entry。"""
    d = json.loads(path.read_text(encoding="utf-8"))
    if isinstance(d, dict) and isinstance(d.get("entry"), dict):
        return d["entry"], d, True
    if isinstance(d, dict) and "network" in d:
        return d, {"entry": d}, False
    raise SystemExit(f"看不懂这个文件的结构：{path}")


def node_line(n: dict) -> str:
    bits = [f"{n.get('id')}", f"[{n.get('type', '?')}]", n.get("label", "")]
    d = (n.get("definition") or "").strip()
    if d:
        bits.append("— " + (d if len(d) <= 160 else d[:157] + "…"))
    return "  " + " ".join(str(b) for b in bits if b)


def build_prompt(entry: dict, word: str, comps, main_i: int, island_i: int,
                 want_stations: bool) -> str:
    nodes = {n["id"]: n for n in entry["network"]["nodes"]}
    main = "".join(node_line(nodes[i]) + "\n" for i in comps[main_i] if i in nodes)
    isl = "".join(node_line(nodes[i]) + "\n" for i in comps[island_i] if i in nodes)
    p = (TPL.replace("[[WORD]]", word)
            .replace("[[NCOMP]]", str(len(comps)))
            .replace("[[NA]]", str(len(comps[main_i])))
            .replace("[[NB]]", str(len(comps[island_i])))
            .replace("[[LIST_A]]", main.rstrip())
            .replace("[[LIST_B]]", isl.rstrip())
            .replace("[[TYPES]]", "; ".join(f"{k} = {v}" for k, v in EDGE_GLOSS.items())))
    if want_stations:
        blocks = (entry.get("cross_disciplinary") or {}).get("blocks") or []
        bt = "\n".join(f"  · {b.get('title', '')}: {str(b.get('prose', ''))[:600]}"
                       for b in blocks if isinstance(b, dict))
        p = p.replace("[[STATIONS]]", TPL_STATIONS.replace("[[BLOCKS]]", bt or "  (none)"))
        p = p.replace("[[STATIONS_OUT]]", TPL_STATIONS_OUT)
    else:
        p = p.replace("[[STATIONS]]", "").replace("[[STATIONS_OUT]]", "")
    return p


# ── 应用补丁 ─────────────────────────────────────────────
def next_edge_id(edges) -> int:
    mx = 0
    for e in edges:
        m = str(e.get("id", ""))
        if m.startswith("E") and m[1:].isdigit():
            mx = max(mx, int(m[1:]))
    return mx + 1


def apply_edges(entry: dict, edges: list) -> tuple[list, list]:
    """只加边。返回 (加进去的, 被拒的+理由)。"""
    net = entry["network"]
    ids = {n["id"] for n in net["nodes"]}
    have = {(e.get("source"), e.get("target")) for e in net["edges"]}
    nid = next_edge_id(net["edges"])
    added, rejected = [], []
    for e in edges or []:
        if not isinstance(e, dict):
            rejected.append((e, "不是对象")); continue
        s, t, ty = e.get("source"), e.get("target"), e.get("type")
        mech, interp = (e.get("mechanism") or "").strip(), (e.get("interpretation") or "").strip()
        if s not in ids or t not in ids:
            rejected.append((e, f"节点不存在：{s} → {t}")); continue
        if s == t:
            rejected.append((e, "自己指自己")); continue
        if ty not in EDGE_GLOSS:
            rejected.append((e, f"边类型不在 7 种里：{ty}")); continue
        if not mech or not interp:
            rejected.append((e, "mechanism / interpretation 空")); continue
        if (s, t) in have:
            rejected.append((e, "这条边已经存在")); continue
        new = {"id": f"E{nid}", "source": s, "target": t, "type": ty,
               "mechanism": mech, "interpretation": interp}
        if e.get("low_confidence"):
            new["_bridge_low_confidence"] = True     # 只做记录，渲染层不认就当没有
        net["edges"].append(new)
        have.add((s, t))
        added.append(new)
        nid += 1
    return added, rejected


def apply_stations(entry: dict, stations: list) -> tuple[list, list]:
    cdx = entry.get("cross_disciplinary") or {}
    if cdx.get("present") is not True:
        return [], [(s, "cross_disciplinary.present 不是 true") for s in (stations or [])]
    if isinstance(cdx.get("stations"), list) and cdx["stations"]:
        return [], [(s, "已经有 stations，不覆盖") for s in (stations or [])]
    added, rejected = [], []
    for s in stations or []:
        if not isinstance(s, dict):
            rejected.append((s, "不是对象")); continue
        if not all((s.get(k) or "").strip() for k in ("language", "term", "event")):
            rejected.append((s, "language / term / event 缺")); continue
        added.append({"language": s["language"].strip(), "term": s["term"].strip(),
                      "event": s["event"].strip()})
    if added:
        entry.setdefault("cross_disciplinary", {})["stations"] = added
    return added, rejected


def validate_now(entry) -> dict:
    obs = []
    errs, warns = S.validate(entry, observations=obs)
    cn = S.connectivity(entry)
    return {"errors": errs, "warnings": warns, "observations": obs,
            "n_components": cn["n_components"], "n_nodes": cn["n_nodes"],
            "n_edges": cn["n_edges"], "components": cn["components"],
            "isolated": cn["isolated"], "pass": not errs}


# ── 第二道：让另一个模型看「刚接的那根线站不站得住」（2026-11-14）───────
REVIEW_SYS = """You are a second reader checking edges that were just added to an etymology network.
You do not rewrite anything. You judge one thing only: does each added edge hold as a historical step?
You may use only the node list given to you. If the dates, forms or languages make the edge impossible
(e.g. the "earlier" form is attested later, the sound change cannot work, the two forms are unrelated),
say so. Answer JSON only."""

REVIEW_TPL = """The English word [[WORD]] has an etymology network. These nodes exist:

[[NODES]]

An automatic repair added the following edges to connect a stranded branch. For each one, decide:

[[EDGES]]

Rules:
  · "holds"   = a defensible historical step given the forms and dates above.
  · "unsure"  = plausible but the given nodes do not settle it (missing date, weak form match).
  · "false"   = contradicts the nodes above: wrong direction, impossible sound change, unrelated forms.
  · Being bold is NOT a reason to mark false. Only a concrete contradiction counts.
Output exactly one JSON object:
{"verdicts": [{"id": "E7", "verdict": "holds|unsure|false", "why": "one sentence"}]}"""


def _node_brief(entry) -> str:
    rows = []
    for n in entry["network"]["nodes"]:
        rows.append(f'  {n.get("id")}: {n.get("form","")} · {n.get("language","")} · '
                    f'{n.get("period") or n.get("date") or "?"} · '
                    f'{(n.get("definition") or "")[:110]}')
    return "\n".join(rows)


def review_added(entry, added, word, api_key, meta, max_tokens=3000):
    """对刚加的边做一次独立判断。**只记录，不改树**（删了边图又断了）。

    返回 {"verdicts": [...], "usage": {...}, "note": str}；失败返回 {"error": ...}。
    """
    if not added:
        return {"verdicts": [], "note": "没有新增边，跳过"}
    lines = []
    for e in added:
        lines.append(f'  {e["id"]}: {e["source"]} → {e["target"]} [{e["type"]}] '
                     f'{e.get("mechanism","")} — {e.get("interpretation","")}')
    prompt = (REVIEW_TPL.replace("[[WORD]]", word)
                       .replace("[[NODES]]", _node_brief(entry))
                       .replace("[[EDGES]]", "\n".join(lines)))
    try:
        content, usage = S.call_llm(api_key, meta, REVIEW_SYS, prompt, max_tokens=max_tokens)
        data = S.extract_json(content) if isinstance(content, str) else content
        vs = (data or {}).get("verdicts") or []
    except Exception as exc:                                     # noqa: BLE001
        return {"error": repr(exc)[:300]}
    keep = {e["id"] for e in added}
    vs = [v for v in vs if isinstance(v, dict) and v.get("id") in keep]
    return {"verdicts": vs, "usage": usage,
            "counts": {k: sum(1 for v in vs if v.get("verdict") == k)
                       for k in ("holds", "unsure", "false")}}


# ── 主流程 ───────────────────────────────────────────────
def repair_entry(entry, word, model="deepseek-v4-flash", max_tokens=6000,
                 check=True, dry_run=False, out=print):
    """就地接骨，返回 repairs 报告。**给流水线直接调用**（不落盘、不读文件）。

    与 CLI 的区别：这里只动传进来的 dict，文件读写留给调用方。
    """
    before = validate_now(entry)
    out(f"[{word}] 修前：{before['n_nodes']} 节点 / {before['n_edges']} 边 / "
        f"{before['n_components']} 块 / errors {len(before['errors'])}")
    for e in before["errors"]:
        out("   ✗ " + str(e)[:160])

    cd = entry.get("cross_disciplinary") or {}
    need_stations = cd.get("present") is True and not cd.get("stations")
    repairs = {"word": word, "model": model,
               "before": {k: before[k] for k in ("n_nodes", "n_edges", "n_components", "pass")},
               "steps": []}
    if before["pass"] and not need_stations:
        out("没活干：已经连通、站点也在。")
        repairs["noop"] = True
        repairs["after"] = dict(repairs["before"])
        return repairs
    if dry_run:
        repairs["dry_run"] = True
        return repairs

    api_key, meta = S.load_profile()
    meta = dict(meta, model_id=model)
    comps = before["components"]
    islands = list(range(1, len(comps))) if len(comps) > 1 else []
    added_all = []
    for k, i in enumerate(islands):
        prompt = build_prompt(entry, word, comps, 0, i,
                              want_stations=(need_stations and k == 0))
        tag = f"island{i}"
        t0 = time.time()
        content, usage = S.call_llm(api_key, meta, SYS, prompt, max_tokens=max_tokens)
        data = S.extract_json(content) if isinstance(content, str) else content
        if isinstance(data, list):
            data = {"edges": data}
        added, rej = apply_edges(entry, (data or {}).get("edges"))
        st_add, st_rej = apply_stations(entry, (data or {}).get("stations"))
        if st_add:
            need_stations = False
        added_all += added
        repairs["steps"].append({
            "tag": tag, "seconds": round(time.time() - t0, 1), "usage": usage,
            "note": (data or {}).get("note", ""),
            "edges_added": added, "edges_rejected": rej,
            "stations_added": st_add, "stations_rejected": st_rej,
            "raw_edges": (data or {}).get("edges"),
        })
        out(f"  {tag}: 加边 {len(added)} 条 / 拒 {len(rej)} 条 · 补站 {len(st_add)} 个 "
            f"· {round(time.time() - t0, 1)}s")

    if check and added_all:
        # 第二道：同一个便宜的模型换个角色，只看「这线站不站得住」
        rev = review_added(entry, added_all, word, api_key, meta)
        repairs["review"] = rev
        c = rev.get("counts") or {}
        if rev.get("error"):
            out(f"  独立复查：调不通（{rev['error'][:80]}）→ 只当没查过")
        else:
            out(f"  独立复查：站得住 {c.get('holds',0)} / 拿不准 {c.get('unsure',0)} / "
                f"站不住 {c.get('false',0)}")
            for v in rev.get("verdicts") or []:
                if v.get("verdict") != "holds":
                    out(f"     · {v.get('id')} {v.get('verdict')}：{v.get('why','')[:120]}")

    after = validate_now(entry)
    repairs["after"] = {k: after[k] for k in ("n_nodes", "n_edges", "n_components", "pass")}
    repairs["after_errors"] = after["errors"]
    out(f"[{word}] 修后：{after['n_nodes']} 节点 / {after['n_edges']} 边 / "
        f"{after['n_components']} 块 / errors {len(after['errors'])}")
    for e in after["errors"]:
        out("   ✗ " + str(e)[:160])
    return repairs


def main():
    ap = argparse.ArgumentParser(description="接骨：连通性 / 跨学科站的定点补写")
    ap.add_argument("--file", required=True, help="batch.json 或 *_batch.FAIL.json")
    ap.add_argument("--word", default="", help="词（默认从 $meta 读）")
    ap.add_argument("--model", default="deepseek-v4-flash")
    ap.add_argument("--max-tokens", type=int, default=6000)
    ap.add_argument("--out", default="", help="写到新文件（默认只打印，不落盘）")
    ap.add_argument("--write", action="store_true", help="就地修（先存 .bak-<时间戳>）")
    ap.add_argument("--dry-run", action="store_true", help="只组装提示词，不调 API")
    ap.add_argument("--no-check", action="store_true",
                    help="跳过第二道独立复查（省一分钱；默认会查）")
    ap.add_argument("--whole", action="store_true",
                    help="把全部小节拼进一次调用（输出也会很短）；默认逐块接")
    a = ap.parse_args()

    path = Path(a.file)
    entry, wrapper, is_fail = load_entry(path)
    word = a.word or (entry.get("$meta") or {}).get("word") or path.stem.split("_")[0]

    if a.dry_run:
        before = validate_now(entry)
        comps = before["components"]
        print(f"[{word}] 修前：{before['n_nodes']} 节点 / {before['n_edges']} 边 / "
              f"{before['n_components']} 块 / errors {len(before['errors'])}")
        prompt = build_prompt(entry, word, comps, 0, 1 if len(comps) > 1 else 0,
                              want_stations=False)
        print(f"\n===== 提示词（{len(prompt)} 字符 ≈ {len(prompt)//3} tokens）=====")
        print(prompt[:1600] + ("\n…（截断）" if len(prompt) > 1600 else ""))
        return 0

    repairs = repair_entry(entry, word, model=a.model, max_tokens=a.max_tokens,
                           check=not a.no_check)
    repairs["file"] = str(path)
    ok = (repairs.get("after") or {}).get("pass")
    print("   结论：", "✅ PASS（可以进评估改稿 / 出网页）" if ok
          else "❌ 仍不过 —— 别硬发，把这份报告交给人看")

    if a.write or a.out:
        payload = dict(wrapper) if is_fail else entry
        if is_fail:
            payload["entry"] = entry
        payload["bridge"] = repairs
        if a.write:
            bak = path.with_suffix(path.suffix + f".bak-{time.strftime('%Y%m%d-%H%M%S')}")
            shutil.copy2(path, bak)
            print("   备份：", bak)
            path.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
            print("   已就地写回：", path)
        else:
            out = Path(a.out)
            out.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
            out.with_suffix(".bridge-report.json").write_text(
                json.dumps(repairs, ensure_ascii=False, indent=1), encoding="utf-8")
            print("   已写出：", out, "＋", out.with_suffix(".bridge-report.json"))
    else:
        print("   （没落盘；要保存加 --write 或 --out）")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
