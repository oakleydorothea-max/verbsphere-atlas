#!/usr/bin/env python3
"""evalfix/mapref.py — 「§编号 ↔ 字段路径」对照表 + 同一事实多处出现的机械索引。

为什么需要（2026-11-05 项目负责人 拍板做第 5 步的三条）：
评委读的是**渲染稿**（§1 … §14），改稿清单吃的是**字段路径**（`reconstruction.root.prose`）。
中间没有桥，汇总那一步就只能靠字段名去猜评委说的是哪一段 —— cleave 那轮的实际故障：
评委 argon 明确说「§2 和 §3 声称日耳曼语之外没有任何可靠同源词，这说法不成立」，
汇总改了 `rejected_hypotheses[1].reason_rejected`（因为评委引用了那里的原句），
而同一句话在 `reconstruction.root.prose` 里**原样还在**。

本模块提供三件纯函数（零 API、零副作用）：
    section_map(entry)       §1…§14 → 字段路径（与 smoke_v03.render_md 一一对应）
    quote_hits(reports, entry)  评委引的原句 → 机械匹配到哪些字段
    dup_sentences(entry)     同一句话重复出现在多个字段
    expand_duplicates(...)   把「同一条事实的另一处」自动补成改稿条目

⚠️ 与渲染器的对齐：`section_map` 里每个 `sec` 必须能在渲染稿里找到同名标题。
   `scratch/test_mapref.py` 用真实批量产物反向核对，漂移会当场报错。
"""
import re



# ---------------------------------------------------------------- 路径工具
# 与 run.py 里的实现同源，这里复制一份以免循环 import（只有 5 行）。
def _tokens(path):
    return re.findall(r"[^.\[\]]+|\[\d+\]", path)


def getv(obj, path):
    cur = obj
    for t in _tokens(path):
        cur = cur[int(t[1:-1])] if t.startswith("[") else cur[t]
    return cur


def leaf_paths(obj, prefix=""):
    out = []
    if isinstance(obj, dict):
        for k, v in obj.items():
            if not prefix and k == "$meta":
                continue
            out += leaf_paths(v, f"{prefix}.{k}" if prefix else k)
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            out += leaf_paths(v, f"{prefix}[{i}]")
    elif isinstance(obj, str) and obj.strip():
        out.append(prefix)
    return out


def _norm(s):
    """把空白压平，供「同一句」比对用。保留大小写（比较时再忽略）。"""
    return re.sub(r"\s+", " ", s or "").strip()


def _short(s, n=90):
    s = _norm(s)
    return s if len(s) <= n else s[:n] + "…"


# ---------------------------------------------------------------- 1. 章节表
def section_map(entry):
    """返回 [{"sec","title","paths","note"}] —— 渲染稿的章节 ↔ 字段路径。

    `sec` 是渲染稿里 `## <sec>` 的那一段（如 "§3"），`paths` 按出现顺序排。
    """
    out = []
    all_leaves = leaf_paths(entry)

    def add(sec, title, paths, note=""):
        """容器路径（如 `object_of_reconstruction.functions`、`network.edge_types_used`）
        自动展开成真实叶子路径 —— 汇总那一步只能填叶子，填容器会被丢弃。"""
        real = []
        for p in paths:
            if not p:
                continue
            if p in all_leaves:
                real.append(p)
                continue
            real += [q for q in all_leaves
                     if q.startswith(p + ".") or q.startswith(p + "[")]
        out.append({"sec": sec, "title": title, "paths": real, "note": note})

    add("abstract", "Abstract", ["abstract"])
    add("§1", "The object of reconstruction",
        ["object_of_reconstruction.prose", "object_of_reconstruction.functions"])
    add("§2", "Evidence, scope, and degrees of certainty",
        ["evidence_scope_certainty.prose", "evidence_scope_certainty.backbone_summary"])

    root = (entry.get("reconstruction") or {}).get("root") or {}
    if root.get("present"):
        add("§3", f"Earliest reconstructible ancestor: {root.get('form', '')}",
            ["reconstruction.root.prose", "reconstruction.root.form",
             "reconstruction.root.gloss", "reconstruction.root.falsification"],
            note="「Falsified by:」那一行也在这一节里")

    chain = (entry.get("reconstruction") or {}).get("chain") or []
    for i, c in enumerate(chain):
        add(f"§4–8 第{i + 1}站",
            f"chain {c.get('stage', '?')}. {c.get('form', '')}",
            [f"reconstruction.chain[{i}].prose", f"reconstruction.chain[{i}].form",
             f"reconstruction.chain[{i}].gloss", f"reconstruction.chain[{i}].mechanism"],
            note="这一站是 §4–8 大节里的一小段，不是独立编号")
    if chain:
        add("§4–8", "Derivational & transmission chain（大节）",
            [f"reconstruction.chain[{i}].prose" for i in range(len(chain))],
            note=f"评委只说「§4–8」不指具体哪站时，全部 {len(chain)} 站都可能是目标")

    for key, sec, title in (("cross_disciplinary", "§5", "Cross-disciplinary interface"),
                            ("borrowing_transmission", "§7", "Borrowing & transmission")):
        obj = entry.get(key) or {}
        if not obj.get("present"):
            continue
        blocks = obj.get("blocks") or []
        if blocks:
            for j, b in enumerate(blocks):
                add(f"{sec} 第{j + 1}块", (b or {}).get("title") or "(untitled block)",
                    [f"{key}.blocks[{j}].prose", f"{key}.blocks[{j}].title"])
        else:
            add(sec, title, [f"{key}.prose"])
        if obj.get("stations"):
            add(f"{sec} stations", "mediating stations",
                [f"{key}.stations[{k}].{f}" for k in range(len(obj["stations"]))
                 for f in ("language", "term", "event")])

    st = entry.get("semantic_trajectory") or {}
    if st.get("present"):
        for i, s in enumerate(st.get("stages") or []):
            add(f"§9 第{i + 1}站", f"{s.get('id', '?')} — {s.get('label', '')}",
                [f"semantic_trajectory.stages[{i}].prose",
                 f"semantic_trajectory.stages[{i}].label"])
        sf = st.get("sentence_function") or {}
        if sf.get("prose"):
            sub = {"write": "Sentence-level function",
                   "weakened": "Semantic role"}.get(sf.get("status", ""), "sentence function")
            add("§9 " + sub, sub, ["semantic_trajectory.sentence_function.prose"])

    if (entry.get("phonology_orthography") or {}).get("present"):
        add("§10", "Phonological & orthographic development",
            ["phonology_orthography.prose"])

    net = entry.get("network") or {}
    nodes = net.get("nodes") or []
    edges = net.get("edges") or []
    add("§11.1", "Node inventory",
        [f"network.nodes[{i}].{f}" for i in range(len(nodes)) for f in ("label", "definition")],
        note="正文里的 N15 = network.nodes[14]（一律差 1）；节点顺序："
             + ",".join(str(n.get("id")) for n in nodes))
    add("§11.2", "Edge types used", ["network.edge_types_used"])
    add("§11.3", "Edge list",
        [f"network.edges[{i}].{f}" for i in range(len(edges))
         for f in ("mechanism", "interpretation")],
        note="正文里的 E21 = network.edges[20]（一律差 1）")
    add("§11.4", "Graph（由边表算出来的图）", [],
        note="这一节是 src/network_metrics.py 从边表**算出来的**，不是可编辑字段——"
             "评委对这里的意见只能追溯到 §11.1 的节点或 §11.3 的边")
    add("§11.5", "Centrality and paths（算出来的中心性/路径）", [],
        note="同上：算出来的数字，要改只能改边表，改文字没用")
    add("§11", "Formal network model（§11.1–§11.5 的大节）",
        [], note="评委只说「§11」不指小节时，看 §11.1 节点 / §11.3 边表")

    cf = entry.get("collateral_family") or {}
    if cf.get("present"):
        add("§12", "Collateral family",
            ["collateral_family.prose", "collateral_family.members"])

    for i, h in enumerate(entry.get("hypotheses") or []):
        add(f"§13 {h.get('id', '?')}", h.get("title", ""),
            [f"hypotheses[{i}].{f}" for f in ("prose", "prediction", "falsified_by", "title")])
    for i, r in enumerate(entry.get("rejected_hypotheses") or []):
        add(f"§13a 第{i + 1}条", _short(r.get("statement", "")),
            [f"rejected_hypotheses[{i}].statement",
             f"rejected_hypotheses[{i}].reason_rejected"])
    add("§14", "Conclusion", ["conclusion"])
    return out


def render_map_block(entry):
    """把 section_map 排成给模型看的一段纯文本。太长的 paths 折叠成 `network.nodes[*].definition`。"""
    lines = []
    for row in section_map(entry):
        paths = row["paths"]
        shown = paths
        if len(paths) > 6:
            head = ", ".join(paths[:4])
            shown = [f"{head} …（同类共 {len(paths)} 个字段）"]
        line = f"{row['sec']} [{row['title'][:70]}] → " + (" | ".join(shown) if shown else "（无可改字段）")
        if row.get("note"):
            line += f"\n      · {row['note']}"
        lines.append(line)
    return "\n".join(lines)


# ---------------------------------------------------------------- 2. 评委引的原句
_QUOTE_PAT = re.compile(
    r"[\"“]([^\"”]{25,400})[\"”]"          # "..." / “...”
    r"|「([^「」]{25,400})」"                # 中文引号（评委大量用这个，2026-11-05 实测）
    r"|`([^`]{25,400})`"                   # `...`
)


def quote_hits(reports, entry, max_quotes=40):
    """从评委报告里抽出被引用的原句，机械匹配到字段路径。

    返回 [{"judge","quote","paths"}]，只保留**在材料里真的找得到**的引用
    （评委自己转述/改写的句子搜不到，就不列 —— 宁可少给，不给假线索）。
    """
    leaves = leaf_paths(entry)
    hay = {p: _norm(getv(entry, p)).lower() for p in leaves}
    hits, seen = [], set()
    for tag, txt in reports.items():
        if not (txt or "").strip():
            continue
        for m in _QUOTE_PAT.finditer(txt):
            q = _norm(m.group(1) or m.group(2) or m.group(3) or "")
            if len(q) < 25:
                continue
            key = q.lower()
            if key in seen:
                continue
            # 逐字段找（也接受引文被截断：取前 60 字做子串探测）
            probes = [key]
            if len(key) > 60:
                probes.append(key[:60])
            found = [p for p in leaves if any(pr in hay[p] for pr in probes)]
            if not found:
                continue
            seen.add(key)
            hits.append({"judge": tag, "quote": q, "paths": found})
            if len(hits) >= max_quotes:
                return hits
    return hits


def render_hits_block(hits):
    if not hits:
        return "（没有评委引用能在材料里原样搜到的句子——请按 §编号 自行对照上面的章节表）"
    lines = []
    for i, h in enumerate(hits, 1):
        where = "、".join(h["paths"])
        lines.append(f"{i}. （{h['judge']} 引）“{_short(h['quote'], 110)}”\n"
                     f"   机械匹配到 {len(h['paths'])} 个字段：{where}")
    return "\n".join(lines)


# ------------------------------------------------- 2b. 评委自己写下的「§编号 / 实体号」
# 实测（2026-11-05，cleave_2 那轮的真实漏改）：评委 argon 写
#     「Middle Dutch cleven descends from …（§11.3 E6，同见 §12）」
# 汇总只改了 E6（`network.edges[5].mechanism`），而 §12（`collateral_family.prose`）
# 里那句 a-umlaut 归因**至今还错着**。评委已经把那两处都点出来了，我们却没用。
# 这一段把「§编号」和「E6 / N4」这类实体号翻成字段路径 —— 纯机械，零推理。
_REF_SEC = re.compile(r"§\s*([0-9]{1,2}(?:\.[0-9]{1,2})?[a-z]?)")
_REF_ENT = re.compile(r"\b([EN])\s?([0-9]{1,3})\b")


def _bullets(txt):
    """把评委报告切成条目（它们基本都是 `- ` 开头的一行一条）。"""
    out = []
    for raw in (txt or "").splitlines():
        s = raw.strip()
        if not s:
            continue
        if s.startswith(("-", "*", "•")) or re.match(r"^\d{1,2}[.、)]", s):
            out.append(s)
    return out or ([txt.strip()] if (txt or "").strip() else [])


def _paths_for_sec(rows, sec):
    """`sec` 传进来是裸号（"11.3"），表里带 §（"§11.3"）。
    §11 → §11.1/§11.3 都算；§3 → 只认 §3（不能顺带吃 §13a）；
    §4 → 指 §4–8 那条链（只取各站的 prose，别把 form/gloss 也算成「可改文章」）。"""
    want = sec if sec.startswith("§") else "§" + sec
    bare = want[1:]
    hit = []
    if want == "§4":
        return [p for row in rows if row["sec"].startswith("§4–8")
                for p in row["paths"] if p.endswith(".prose")]
    for row in rows:
        s = row["sec"]
        if s == want or s.startswith(want + " "):
            hit += row["paths"]
        elif re.fullmatch(r"§[0-9]+", want) and re.match(rf"§{bare}\.[0-9]", s):
            hit += row["paths"]          # §11 这类大编号 → 含其下所有小节
    return hit


# 评委写「§4–8 第1步」/「§4–8 第3站」时，指的是链上第几个节点 —— 直接翻成 chain[i]
_REF_CHAIN_STEP = re.compile(r"§\s*4\s*[–\-]\s*8\s*第\s*([0-9]{1,2})\s*[步站]")


def ref_hits(reports, entry, max_items=60):
    """每条评委意见里写的 §编号 / E·N 实体号 → 涉案字段（机械展开，非模型判断）。

    返回 [{"judge","bullet","secs","ents","paths"}]；只保留**涉案字段 ≥2 个**的条目 ——
    只点一处的条目没有「另一处」问题，不必列（省 token，也少干扰）。
    """
    rows = section_map(entry)
    net = entry.get("network") or {}
    n_nodes, n_edges = len(net.get("nodes") or []), len(net.get("edges") or [])
    out = []
    for tag, txt in reports.items():
        for b in _bullets(txt):
            secs = sorted(set(_REF_SEC.findall(b)))
            ents = []
            for kind, num in _REF_ENT.findall(b):
                k = (kind, int(num))
                if k not in ents:
                    ents.append(k)
            paths_sec, paths_ent = [], []
            for s in secs:
                paths_sec += _paths_for_sec(rows, s)
            for m in _REF_CHAIN_STEP.finditer(b):
                i = int(m.group(1)) - 1
                paths_sec += [f"reconstruction.chain[{i}].prose",
                              f"reconstruction.chain[{i}].mechanism"]
            for kind, num in ents:
                i = num - 1
                if kind == "E" and 0 <= i < n_edges:
                    paths_ent += [f"network.edges[{i}].mechanism",
                                  f"network.edges[{i}].interpretation"]
                if kind == "N" and 0 <= i < n_nodes:
                    paths_ent += [f"network.nodes[{i}].definition",
                                  f"network.nodes[{i}].label"]
            # 「§11.3 E6」里的 §11.3 指代**全部**边，直接展开会变成几十个字段的噪声。
            # 有实体号时以实体号为准，宽编号只贡献「非 network.* 的那些节」（如 §12、§10）。
            if paths_ent:
                paths = paths_ent + [p for p in paths_sec if not p.startswith("network.")]
            else:
                paths = paths_sec
            seen, uniq = set(), []
            for p in paths:
                if p not in seen:
                    seen.add(p)
                    uniq.append(p)
            if len(uniq) < 2:
                continue
            out.append({"judge": tag, "bullet": _short(b, 140),
                        "secs": ["§" + s for s in secs],
                        "ents": [f"{k}{n}" for k, n in ents],
                        "paths": uniq})
            if len(out) >= max_items:
                return out
    return out


def _compact(paths, keep=5):
    """把 `x.members[0]…[7]` 折成 `x.members[*]（8 项）`，让模型/人一眼看重点。"""
    groups, order, single = {}, [], []
    for p in paths:
        m = re.match(r"^(.*\[)[0-9]+\](.*)$", p)
        if m:
            key = m.group(1) + "*]" + m.group(2)
            if key not in groups:
                groups[key] = 0
                order.append(key)
            groups[key] += 1
        else:
            single.append(p)
    out = list(single)
    for k in order:
        out.append(k if groups[k] == 1 else f"{k}（{groups[k]} 项）")
    return out if len(out) <= keep else out[:keep] + [f"…另有 {len(out)-keep} 个"]


def render_refs_block(refs):
    if not refs:
        return "（没有评委在条目里点出 2 个以上章节/实体号）"
    lines = []
    for i, r in enumerate(refs, 1):
        marks = "、".join(r["secs"] + [e for e in r["ents"] if e[0] == "E" or e[0] == "N"])
        lines.append(f"{i}. （{r['judge']}）{marks}\n"
                     f"   原文：{r['bullet']}\n"
                     f"   → 评委自己点出的涉案字段（{len(r['paths'])} 个）："
                     f"{'、'.join(_compact(r['paths']))}")
    return "\n".join(lines)


# ---------------------------------------------------------------- 3. 重复句
_SENT_SPLIT = re.compile(r"(?<=[.!?])[\"')\]]?\s+(?=[A-Z“\"(])")


def _sentences(text):
    return [s for s in _SENT_SPLIT.split(_norm(text)) if len(s.split()) >= 6]


def dup_sentences(entry, min_words=12, max_items=30):
    """同一句话（≥min_words 词）出现在 ≥2 个不同字段 → 一处错，两处留。

    只比字符串完全相同的句子（不做模糊匹配）：宁可漏，不给汇总假线索。
    """
    leaves = leaf_paths(entry)
    index = {}
    for p in leaves:
        try:
            txt = getv(entry, p)
        except Exception:                                          # noqa: BLE001
            continue
        if not isinstance(txt, str):
            continue
        for s in _sentences(txt):
            if len(s.split()) < min_words:
                continue
            key = s.lower()
            index.setdefault(key, set()).add(p)
    dups = [{"sentence": k, "paths": sorted(v)} for k, v in index.items() if len(v) >= 2]
    dups.sort(key=lambda d: (-len(d["paths"]), -len(d["sentence"])))
    return dups[:max_items]


def render_dups_block(dups):
    if not dups:
        return "（没有发现跨字段完全重复的句子）"
    return "\n".join(f"{i}. “{_short(d['sentence'], 130)}”\n   → {len(d['paths'])} 处："
                     f"{'、'.join(d['paths'])}"
                     for i, d in enumerate(dups, 1))


# ---------------------------------------------------------------- 4. 自动补条目
_PROSE_TAIL = (".prose", ".mechanism", ".interpretation", ".definition", ".reason_rejected",
               ".statement", ".falsification", ".backbone_summary", ".gloss")


def prose_paths(paths):
    """只留「能装一句话」的字段。

    `collateral_family.members[0..7]` 这种是名单里的一个词，不会写着「a-umlaut 归因」；
    把它们算进「同一事实的另一处」只会把名额撑爆（实测：§12 那组就这么被挤出前 8 名）。
    """
    return [p for p in paths
            if p.endswith(_PROSE_TAIL) or p in ("abstract", "conclusion")]


def expand_duplicates(items, entry, hits, dups, refs=None, max_per_item=3, max_added=8):
    """把「同一条事实的另一处」补成额外改稿条目（确定性，不经模型）。

    规则（宁少不多）：
      ① 评委条目里自己写的 §编号 / E·N 号（refs）→ 那些字段补一条；
         ← 这一条就是为了修 cleave_2 那个真实漏改（§11.3 E6 改了、§12 没改）
      ② 评委引的原句若落在多个字段，且其中某个字段已在清单里 → 其余字段补一条；
      ③ 清单里某字段的现有文字中含一条「跨字段重复句」→ 另一处补一条（仅当前者被点名改）。
    返回 (items, derived)；derived 里每条带 `derived_from` 便于审计。
    """
    refs = refs or []
    have = {it["path"] for it in items}
    derived = []
    qmap = {}
    for h in hits:
        if len(h["paths"]) > 1:
            qmap.setdefault(h["quote"], h["paths"])
    by_path_dups = {}
    for d in dups:
        for p in d["paths"]:
            by_path_dups.setdefault(p, []).append(d)

    # 第一遍：把所有候选收集起来（不去重就取前 N 个 → 弱信号会把强信号挤掉，
    # 实测就是这么漏掉 §12 的：前 8 个名额被 abstract / edges[0] 这些先占了）
    PRIO = {"ref_ent": 0, "ref": 1, "quote": 2, "dup": 3}
    cands = {}
    order = 0
    for it in list(items):
        if _safe_get(entry, it["path"]):
            cur = _norm(str(getv(entry, it["path"]))).lower()
        else:
            cur = ""
        sibs = []
        # ① 评委自己点出的涉案字段（最强信号：他们同时写两个 § 才说明「两处都提」）
        #    只认「窄」的分组（≤8 个字段）：像「§10 与 §11.3 矛盾」这种一展开几十个字段的，
        #    当线索给汇总看可以，拿来自动改就是乱枪打鸟。
        for r in refs:
            sub = prose_paths(r["paths"])
            if it["path"] not in sub or len(sub) > 8:
                continue
            # 评委写「§11.3 E6，同见 §12」这种（点了具体实体号 + 另一章）= 最硬的证据：
            # 他们是在说「这两处都这么写着」。反过来只写两个大章节的，信息弱得多。
            kind = "ref_ent" if r["ents"] else "ref"
            for p in sub:
                if p != it["path"]:
                    sibs.append((p, f"评委同时点了 {'、'.join(r['secs'] + r['ents'])}", kind))
        # ② 引文机械命中多处
        for quote, paths in qmap.items():
            if it["path"] not in paths or quote.lower() not in cur:
                continue
            for p in paths:
                if p != it["path"]:
                    sibs.append((p, f"“{_short(quote, 160)}”", "quote"))
        # ③ 跨字段重复句
        for d in by_path_dups.get(it["path"], []):
            for p in d["paths"]:
                if p != it["path"]:
                    sibs.append((p, f"“{_short(d['sentence'], 160)}”", "dup"))
        taken = 0
        for p, quote, kind in sibs:
            if p in have or taken >= max_per_item:
                continue
            cand = {"path": p, "from": it["path"], "quote": quote, "kind": kind,
                    "prio": PRIO[kind], "order": order, "item": it}
            order += 1
            old = cands.get(p)
            if old is None or (cand["prio"], cand["order"]) < (old["prio"], old["order"]):
                cands[p] = cand
            taken += 1

    # 第二遍：按信号强度取前 N 个（同强度按出现顺序）
    picked = sorted(cands.values(), key=lambda c: (c["prio"], c["order"]))[:max_added]
    picked.sort(key=lambda c: (c["prio"], c["order"]))
    for c in picked:
        it = c["item"]
        why = {"ref_ent": "评委在同一句意见里点出了具体实体号，又指向另一章",
               "ref": "评委在同一句意见里同时点了两个章节",
               "quote": "两处引用了同一句原文",
               "dup": "两处一字不差重复了同一句"}[c["kind"]]
        instr = (f"这一处是【同一条事实的另一处出现】（与 {c['from']} 是同一件事，"
                 f"机械比对命中，{why}：{c['quote']}）\n"
                 f"按下面这条要求的口径把这一处改对，**本段其余内容一个字都不要动**：\n"
                 f"{it['instruction']}")
        derived.append({"path": c["path"], "instruction": instr, "why": f"派生自 {c['from']}",
                        "confidence": it.get("confidence", "high"),
                        "derived_from": c["from"], "match": c["kind"],
                        "matched": _short(c["quote"], 200)})
    return items + derived, derived


def _safe_get(entry, path):
    try:
        getv(entry, path)
        return True
    except Exception:                                              # noqa: BLE001
        return False
