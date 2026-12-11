#!/usr/bin/env python3
"""VerbSphere v0.3 smoke test (one-shot mode).

Runs the v0.3 research-article generation prompt (with the E1–E7
Exhaustiveness Mandate) against the DeepSeek profile,
produces a single JSON, validates it, renders it to markdown, and reports
word count + rule checks.

对齐基线（2026-10-03，P0-1）：SCHEMA-v0.3.md / STRUCTURE-CONTRACT-v0.3.md 现行版。
已删除的陈旧校验：certainty_band（09-13 删）、density_report（09-13 删）、
4–8 hypotheses 下限（09-13 删，现「任意条数，0 条合法」）、字数硬预算（09-13 删，
contract §7「不设字数硬指标」）。新增：reconstruction.root.falsification（10-03 加）。

Usage:
  python smoke_v03.py --word actually --pos adverb
  python smoke_v03.py --word computer --pos noun --max-tokens 48000
"""
import argparse
import json
import difflib
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

from cryptography.fernet import Fernet
import requests

GENERATOR_DIR = Path(__file__).resolve().parent
WEBAPP_DIR = GENERATOR_DIR.parent / "webapp"
SPEC_DIR = GENERATOR_DIR.parent.parent / "spec"
SMOKE_DIR = SPEC_DIR / "smoke"
PROMPT_FILE = SPEC_DIR / "GENERATION-PROMPT-v0.3.md"
# 2026-10-25：允许用环境变量 VS_PROFILE_ID 覆盖 profile（跨厂商对比时用，如 gemini31pro-rq）。
# 默认值不变，webapp 与既有脚本零影响。
PROFILE_ID = __import__("os").environ.get("VS_PROFILE_ID", "95bbc73d-898")
# 本次运行的模型覆盖（2026-10-12）：由 run_pipeline.py --model 设置；None = 用 profile 里的 model_id。
# 放在这里而不是改 profile 文件，是因为 profile 是 webapp 生成入口共用的，改文件会连带影响它。
MODEL_OVERRIDE = None

LEGAL_EDGE_BASE = {"G", "M", "B", "C", "R", "S", "P"}
SENTENCE_STATUS = {"write", "na", "weakened"}
# 顶层字段 = 14（SCHEMA-v0.3.md §1）。density_report 已于 2026-09-13 提交 7b4554f 删除。
TOP_FIELDS = [
    "$meta", "abstract", "object_of_reconstruction", "evidence_scope_certainty",
    "reconstruction", "cross_disciplinary", "borrowing_transmission",
    "phonology_orthography", "semantic_trajectory", "network",
    "collateral_family", "hypotheses", "rejected_hypotheses", "conclusion",
]
CONDITIONAL = [
    "cross_disciplinary", "borrowing_transmission",
    "phonology_orthography", "collateral_family",
]
# 陈旧字段（已于 2026-09-13 从 schema 删除）：出现即说明喂进来的是旧 prompt 的产物。
STALE_FIELDS = ["certainty_band", "density_report"]

# E1–E7 穷尽性下界阈值（warn-only，黄灯交人工复核；见 notes/2026-09-04_threshold-calibration.md）
# ⚠️ LESSONS #32：这些数字只存在于 validator（质检器），绝不允许出现在 prompt 里。
# 宁可亮黄灯交 项目负责人 人工复核，也不用数字逼模型凑数产生幻觉。
THRESHOLD_WARN = {
    "edges": 20,   # E2b 网络边数（fail < 14）
    "blocks": 3,   # E3 跨学科层数（fail < 2）
}
# E1 `stages` 已于 2026-10-12 由 项目负责人 拍板**同病同治 → 降为观察项**（见 THRESHOLD_OBSERVE）。
# 理由与 nodes 完全同构：现行分批运行的 stages 普遍 3–6 站，恒低于 warn 线 7；
# 且 E1 自己要求每个 stage 必须是 **independently attested** 的中转态，而把构拟形式链
# 塞进语义轨迹恰恰是**违规**（TOBO「E1 warn 7 / fail 5」在奖励违规行为）。
# 同上：数字只存在于 validator，绝不回流进 prompt（LESSONS #32）。
# 观察项（2026-10-11 起，E1 于 10-12 加入）：**不计入 warnings、不影响 PASS/FAIL**，只在结果里打印给人看。
# 为什么把「nodes ≥ 24」降级：这条线**从未被任何一次运行达到过**——连 2026-09-04 校准笔记里
# 自认的"好版本"都过不了（v03=16 节点、v04=20 节点），09-04 当时的结论就是"不能机械下调"。
# 而 2026-10-10 的 A/B 又显示：同一份 prompt 下 nodes 反而升到 26/27（比 v04 的 20 更厚）。
# 即：掉下去的从来不是「节点厚度」，而是别的东西（阶段数，机制=节点类型标注 / E2 双射规则）。
# 结论：数字本身是过期的尺子，留着看趋势可以，当考核项不行。
# 判据改用「链的完整性 + 冻结一致性」（见 notes/2026-10-11_门槛降级.md）。
# ⚠️ 同样适用 LESSONS #32：这些数字只存在于 validator，绝不允许回流进 prompt。
THRESHOLD_OBSERVE = {
    "nodes": 24,   # E2 网络节点数（参考线，仅打印；2026-10-11 降级）
    "stages": 7,   # E1 语义阶段数（参考线，仅打印；2026-10-12 降级）
}
# ── 连通性（2026-11-05 加）──────────────────────────────────
# 加检查之前先量了历史产物（`python3 scratch/probe_connectivity.py`，覆盖
# `spec/smoke/**/*_batch.json` + `spec/smoke/*_v0*.json`）：
#   **56 份里 31 份网络不连通，17 份存在零边的孤立节点。**
# 也就是说「一张连通的图」从来不是模型的默认行为 —— 而且 **prompt 里从没要求过**。
# 第一步：只报警告（把「断在哪、谁是孤岛」说清楚），同时在
# `GENERATION-PROMPT-v0.6-NOLEAK.md` 的 E2(f) 补上这条要求。
# ✅ 2026-11-05 已收紧成 "error"：用带 E2(f) 的新 prompt 重跑 cleave_2，
#    **31 节点 / 30 边 / 1 个连通分量 / 0 孤岛**（旧 prompt 同词是 18/15/3 分量 + N18 孤岛），
#    6 步全程 errors=0，没有一条 E2c/E2d。→ 「prompt 说了要求，模型就做」有实测了。
#    仍然保留的代价：以后真遇到不连通的树，会走 C2「error→重跑 → 整棵 FAIL」，
#    最多白花两轮钱换一棵干净的图 —— 这个钱值得花，因为断图是**结构性错误**，
#    不是文风问题（列了却没接进历史的节点，等于没解释它为什么在那儿）。
CONNECTIVITY_LEVEL = "error"   # "warn" | "error"（2026-11-05 从 warn 收紧）
# ── C1 硬断言用的词表（2026-10-30）───────────────────────────
# 为什么要有词表：A1 的毛病是「一站只写『经阿拉伯中转』、不点词形」，A4 的毛病是
# 「一句散文敷衍四项语用功能」。这两件**能被机械判**，所以给它们牙；E1 的粒度
# 老实承认没有可靠机械判据（机器不知道少了哪一站），仍然靠人读样本。
# 词表只用于**否定式检查**（标题里有没有点名一个语言/传统），不用于判断内容真假。
LANGUAGE_NAMES = [
    "proto-indo-european", "pie", "greek", "latin", "syriac", "aramaic", "arabic",
    "hebrew", "persian", "sanskrit", "avestan", "old norse", "gothic", "german",
    "dutch", "french", "anglo-norman", "norman", "italian", "spanish", "portuguese",
    "slavic", "russian", "celtic", "welsh", "irish", "tokharian", "hittite", "armenian",
    "medieval latin", "late latin", "vulgar latin", "middle english", "old english",
    "early modern english", "scholastic", "patristic", "theological", "legal",
    "common law", "ecclesiastical", "medical", "scientific", "mathematical",
    "philosophical", "grammatical", "rhetorical", "computational", "liturgical",
]
# A4：四项语用功能的关键词（大小写不敏感；模型用粗体标签或小标题都算命中）
SENTENCE_FUNCTION_MARKERS = {
    "mitigation / face": r"mitigat|face[- ]?(?:management|threat|saving)",
    "self-repair / postposed": r"self[- ]repair|postpos|afterthought",
    "negation / interrogation": r"negati|interrogat|question",
    "turn-initial / position": r"turn[- ]?initial|utterance[- ]?initial|sentence[- ]?initial|position[- ]?effect",
}
# E7（假设的可检验性）已于 2026-10-08 由 项目负责人 拍板定案：**撤掉「必须点名具体语料库」的硬要求**，
# 改为「必须说清证据源类型 + 看什么数据」；点名具体库名 = 可选、非必须（生成层无查询工具，点名库名 = 诱导编造）。
# validator 侧仍**刻意不实现** E7 的数字/词表检查：正则匹配库名词表正是要避免的东西；等评估层做真正的证据源检查。
# 见 TODO.md「E7 语料库死结」（已按此结案）。


def load_profile(profile_id: str = PROFILE_ID):
    prof_dir = WEBAPP_DIR / "profiles"
    fernet = Fernet((prof_dir / ".fernet_key").read_bytes())
    api_key = fernet.decrypt((prof_dir / f"{profile_id}.key").read_bytes()).decode()
    meta = json.loads((prof_dir / f"{profile_id}.json").read_text(encoding="utf-8"))
    if MODEL_OVERRIDE:
        # 2026-10-12：只覆盖本次运行的模型名，**不改 profile 文件**（webapp 仍在用原值）。
        meta["model_id"] = MODEL_OVERRIDE
    return api_key, meta


def call_llm(api_key, meta, system, user, max_tokens=48000):
    url = meta["base_url"].rstrip("/") + "/chat/completions"
    payload = {
        "model": meta["model_id"],
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ],
        "temperature": meta.get("temperature", 0.65),
        "max_tokens": max_tokens,
        "response_format": {"type": "json_object"},
    }
    resp = requests.post(
        url,
        headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
        json=payload,
        timeout=900,
    )
    if resp.status_code != 200:
        raise RuntimeError(f"API {resp.status_code}: {resp.text[:800]}")
    data = resp.json()
    content = data["choices"][0]["message"]["content"]
    usage = data.get("usage", {})
    # 空正文 / 空对象守卫（2026-10-08 bug 1）：开了 response_format=json_object，
    # 模型实在没东西写（reasoning 预算耗尽 / 退化）时会吐最小合法 JSON `{}`。
    # 这类「空但合法」的返回必须在此拦下抛错，让 call_step 的重试接管；
    # 否则 `{}` 会被当正常结果一路写盘，后续步失去冻结网络参照，模型瞎编节点，
    # 引爆一串悬空引用错误（computer 空树 11 个错的根因）。
    stripped = (content or "").strip()
    if not stripped:
        raise RuntimeError("empty content from API (reasoning budget likely exhausted)")
    if stripped in ("{}", "[]"):
        raise RuntimeError(f"degenerate empty JSON from API: {stripped}")
    return content, usage


def extract_json(text):
    if not text or not text.strip():
        raise ValueError("empty response text — cannot extract JSON")
    m = re.search(r"```(?:json)?\s*(\{.*\})\s*```", text, re.DOTALL)
    if m:
        text = m.group(1)
    else:
        start, end = text.find("{"), text.rfind("}")
        if start != -1 and end != -1 and end > start:
            text = text[start:end + 1]
    obj = json.loads(text)
    # 空对象/空数组 = 模型退化产物，不是合法结果（2026-10-08 bug 1）。
    if isinstance(obj, dict) and not obj:
        raise ValueError("extracted empty JSON object {} — degenerate model output")
    if isinstance(obj, list) and not obj:
        raise ValueError("extracted empty JSON array [] — degenerate model output")
    return obj


# ── validation ────────────────────────────────────────────
def all_strings(obj, acc=None):
    if acc is None:
        acc = []
    if isinstance(obj, str):
        acc.append(obj)
    elif isinstance(obj, dict):
        for v in obj.values():
            all_strings(v, acc)
    elif isinstance(obj, list):
        for v in obj:
            all_strings(v, acc)
    return acc


def leaf_items(obj, prefix=""):
    """(path, string) pairs — 与 all_strings 同源，但带路径，报错时能指到字段。"""
    out = []
    if isinstance(obj, str):
        if obj.strip():
            out.append((prefix, obj))
    elif isinstance(obj, dict):
        for k, v in obj.items():
            out += leaf_items(v, f"{prefix}.{k}" if prefix else k)
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            out += leaf_items(v, f"{prefix}[{i}]")
    return out


# ── E2e：弱变化类别 vs 后缀记法（2026-11-06 加）───────────────
# 为什么加：cleave_2 的 klibāną 三处写着「class II weak + *-āną」。评委给的两个选项
# 是「class II + *-ōną」或「class III + *-ēną」，改稿只换了标签、后缀没跟 —— 半改。
# 这一层是**内部一致性**：一个字都不用查外部文献，正则就能判，所以归 validator，
# 不归收敛/置信度（收敛负责「到底 class II 还是 III」，那是事实分歧）。
#
# 记法口径（写死在这里，别散落到 prompt）：
#   class I  *-janą   ｜ class II *-ōną   ｜ class IV *-naną
#   class III 允许 *-āną 与 *-ēną 两种记法 —— 我们引的 *klibāną（1sg *klibō / 3sg *klibaiþi）
#   用的就是 *-āną；部分手册把第三类后缀写作 *-ēną。所以「III + *-āną」不报错，
#   但「II + *-āną」一定报错：class II 的后缀只可能是 *-ōną。
# ⚠️ 后缀必须带星号才算（`-on` 这种具体语言的词尾不参与判定）。
WEAK_CLASS_SUFFIXES = {
    "I": {"-janą"},
    "II": {"-ōną"},
    "III": {"-āną", "-ēną"},
    "IV": {"-naną"},
}
_CLASS_RE = re.compile(
    r"(?:weak\s+class\s+(IV|III|II|I)\b"
    r"|class\s+(IV|III|II|I)\s+(?:weak|suffix|verb|statives?)\b)", re.I)
_SUFFIX_RE = re.compile(r"\*[-‐]?(janą|ōną|āną|ēną|naną)")


def weak_class_check(entry):
    """同一字段里「类别号 + 后缀记法」必须自洽。返回 error 列表（不含 warnings）。

    距离分配：一个字段里可能同时提两类（"the class II suffix *-ōną replaced the class III
    suffix *-ēną" 是**完全正确**的句子）。所以后缀按「离它最近的类别号」归属，不做
    "第一个类别号代表全段" 这种粗判 —— 误报的代价是整棵树重跑（error 触发重跑）。
    """
    errs = []
    for path, s in leaf_items(entry):
        if path.startswith("$meta"):
            continue
        labels = [(m.start(), (m.group(1) or m.group(2)).upper()) for m in _CLASS_RE.finditer(s)]
        if not labels:
            continue
        sufs = [(m.start(), f"-{m.group(1)}") for m in _SUFFIX_RE.finditer(s)]
        bad = []
        for pos, suf in sufs:
            owner = min(labels, key=lambda L: abs(L[0] - pos))[1]
            if suf not in WEAK_CLASS_SUFFIXES.get(owner, set()):
                bad.append((owner, suf))
        if bad:
            detail = ", ".join(
                f"class {c} takes "
                f"{'/'.join('*' + x.lstrip('-') for x in sorted(WEAK_CLASS_SUFFIXES[c]))}"
                for c, _ in bad)
            errs.append(
                f"E2e weak-class/suffix mismatch at {path}: cites "
                f"{'/'.join('*' + b[1].lstrip('-') for b in bad)} next to "
                f"{'/'.join('class ' + b[0] for b in bad)} — {detail}. "
                f"Either fix the class label or fix the ending; do not change only one of them")
    return errs


def has_key(obj, name):
    """Recursively check whether a dict key exists anywhere (stale-field detector)."""
    if isinstance(obj, dict):
        return name in obj or any(has_key(v, name) for v in obj.values())
    if isinstance(obj, list):
        return any(has_key(v, name) for v in obj)
    return False


def connectivity(entry):
    """网络连通性体检 —— 纯确定性、零 API、不依赖第三方图库（2026-11-05 加）。

    返回 dict：
        n_nodes / n_edges / n_components
        components   [[id, …], …] 每个连通分量里的节点 id（按大小从大到小）
        isolated     [id, …] 一条边都没有的节点
        labels       {id: label} 只含分量里最小的那些（报错时点名用，别刷屏）
        stranded     [{id, label, comp_size}] 掉在小子图里的节点（不是孤岛、但离主干很远）
    没有节点时返回 n_nodes=0。
    """
    net = entry.get("network") or {}
    nodes = net.get("nodes") or []
    edges = net.get("edges") or []
    ids = [n.get("id") for n in nodes if isinstance(n, dict) and n.get("id")]
    labels = {n.get("id"): (n.get("label") or "") for n in nodes if isinstance(n, dict)}
    adj = {i: set() for i in ids}
    for e in edges:
        if not isinstance(e, dict):
            continue
        s, t = e.get("source"), e.get("target")
        if s in adj and t in adj:
            adj[s].add(t)
            adj[t].add(s)
    seen, comps = set(), []
    for i in ids:
        if i in seen:
            continue
        stack, comp = [i], []
        seen.add(i)
        while stack:
            cur = stack.pop()
            comp.append(cur)
            for nb in adj[cur]:
                if nb not in seen:
                    seen.add(nb)
                    stack.append(nb)
        comps.append(comp)
    comps.sort(key=len, reverse=True)
    isolated = [i for i in ids if not adj[i]]
    stranded = []
    if len(comps) > 1:
        for comp in comps[1:]:                      # 除最大分量外，其余都是「掉队」的
            for i in comp:
                stranded.append({"id": i, "label": labels.get(i, ""), "comp_size": len(comp)})
    return {
        "n_nodes": len(ids), "n_edges": len(edges), "n_components": len(comps),
        "components": comps, "isolated": isolated,
        "labels": {i: labels.get(i, "") for i in
                   sorted({s["id"] for s in stranded} | set(isolated))},
        "stranded": stranded,
    }


def _describe_comps(c):
    """把连通分量写成人能读的一句：2 个分量 [N1,N2…](25 节点) | [N18](1 节点)。"""
    parts = []
    for comp in c["components"]:
        head = ",".join(comp[:3]) + ("…" if len(comp) > 3 else "")
        parts.append(f"[{head}]({len(comp)})")
    return " | ".join(parts)



def validate(entry, observations=None):
    """返回 (errors, warnings)。observations 若传入 list，会追加「观察项」字符串
    （如 nodes 数量）——这些**不参与判定**，仅供打印查看。保持 2 元组返回值不变，
    以免破坏既有调用方（smoke_e3_ab.py / test_validator_alignment.py / run_pipeline.py）。"""
    errors, warnings = [], []

    # top-level fields
    for f in TOP_FIELDS:
        if f not in entry:
            errors.append(f"missing top-level field: {f}")

    # 多余顶层字段（多半是用错 prompt 或手改过 JSON）
    unknown = [k for k in entry if k not in TOP_FIELDS]
    if unknown:
        warnings.append(f"unexpected top-level field(s): {unknown}")

    # 陈旧字段探测器（certainty_band / density_report 均于 2026-09-13 从 schema 删除）
    stale = [k for k in STALE_FIELDS if has_key(entry, k)]
    if stale:
        warnings.append(
            f"stale field(s) present: {stale} — removed from schema on 2026-09-13 (7b4554f); "
            "output likely came from an outdated prompt (see spec/archive/GENERATION-PROMPT-v0.2.md)"
        )

    # conditional present:false needs reason
    for f in CONDITIONAL:
        obj = entry.get(f)
        if isinstance(obj, dict) and obj.get("present") is False and not obj.get("reason"):
            warnings.append(f"{f} present:false but no 'reason' given")

    # hypotheses 形状（条数不设下限：contract §13「任意条数，0 条合法」；
    # 原 4–8 下限已于 2026-09-13 删除——它会诱导模型多写假设凑数）
    hyps = entry.get("hypotheses")
    if not isinstance(hyps, list):
        errors.append("hypotheses is not a list")
    else:
        for h in hyps:
            for k in ("id", "title", "prose", "prediction", "falsified_by"):
                if not h.get(k):
                    errors.append(f"hypothesis {h.get('id','?')} missing '{k}'")
            dn = h.get("derivation_from_network")
            if not isinstance(dn, list) or not dn:
                errors.append(f"hypothesis {h.get('id','?')} missing/empty derivation_from_network")

    # rejected hypotheses
    rej = entry.get("rejected_hypotheses")
    if not isinstance(rej, list):
        errors.append("rejected_hypotheses is not a list")
    else:
        for r in rej:
            for k in ("statement", "reason_rejected"):
                if not r.get(k):
                    errors.append(f"rejected hypothesis missing '{k}'")

    # network
    net = entry.get("network", {})
    nodes = net.get("nodes", [])
    edges = net.get("edges", [])
    for n in nodes:
        for k in ("id", "label", "type", "definition"):
            if not n.get(k):
                errors.append(f"node {n.get('id','?')} missing '{k}'")
    for e in edges:
        if not (e.get("id") and e.get("source") and e.get("target") and e.get("type")):
            errors.append(f"edge missing required field: {e}")
        if not (e.get("mechanism") and e.get("interpretation")):
            errors.append(f"edge {e.get('id','?')} missing mechanism/interpretation")
        t = e.get("type", "")
        parts = [p for p in t.split("/") if p]
        if not parts or any(p not in LEGAL_EDGE_BASE for p in parts):
            errors.append(f"edge illegal type '{t}' (source {e.get('source')}->{e.get('target')})")

    # derivation_from_network id resolvability
    node_ids = {n.get("id") for n in nodes}
    edge_ids = {e.get("id") for e in edges}
    for h in (hyps or []):
        for ref in (h.get("derivation_from_network") or []):
            if ref not in node_ids and ref not in edge_ids:
                errors.append(f"hypothesis {h.get('id','?')} derivation ref '{ref}' not resolvable")

    # reconstruction
    recon = entry.get("reconstruction", {})
    root = recon.get("root", {})
    if root.get("present") is True:
        for k in ("form", "gloss", "prose"):
            if not root.get(k):
                errors.append(f"reconstruction.root missing '{k}'")
        # root.falsification（2026-10-03 新增）：生成层写「条件本身」，随 root 一起冻结。
        # 铁律 4：没有可证伪条件的假设 = 感觉（SPEC 骨架同款：假想的根不是根）。
        fal = root.get("falsification")
        if not fal:
            errors.append("reconstruction.root missing 'falsification' (the condition itself; "
                          "the evaluation layer later judges whether it was triggered)")
        else:
            fal_s = str(fal).strip()
            if len(fal_s) < 20:
                warnings.append(f"root.falsification too short ({len(fal_s)} chars) — likely too vague")
            soft = re.findall(
                r"(?i)(further research|more study|needs? (?:to be )?(?:re)?(?:examined|studied|investigated|reconsidered)"
                r"|new evidence (?:emerges|comes to light)|if new evidence)",
                fal_s,
            )
            if soft:
                warnings.append(f"root.falsification contains placeholder phrasing {soft[:2]} — "
                                "must name evidence type + source + form (anti-performance rule)")
    chain = recon.get("chain", [])
    for c in chain:
        for k in ("stage", "form", "gloss", "from", "to", "mechanism", "prose"):
            if not c.get(k):
                errors.append(f"chain stage {c.get('stage','?')} missing '{k}'")

    # semantic trajectory sentence_function status
    st = entry.get("semantic_trajectory", {})
    sf = st.get("sentence_function", {})
    if isinstance(sf, dict) and sf.get("status") and sf["status"] not in SENTENCE_STATUS:
        errors.append(f"sentence_function bad status {sf.get('status')}")
    if isinstance(sf, dict) and sf.get("status") == "na" and not sf.get("reason"):
        errors.append("sentence_function status=na but no 'reason'")

    # v0.3: stage.node_id 双射检查（E2 硬约束：轨迹↔网络一一对应）
    stages = st.get("stages", []) if isinstance(st.get("stages"), list) else []
    stage_refs = []
    for s in stages:
        nid = s.get("node_id")
        if not nid:
            errors.append(f"stage {s.get('id','?')} missing 'node_id'")
        elif nid not in node_ids:
            errors.append(f"stage {s.get('id','?')} node_id '{nid}' not resolvable to a network node")
        else:
            stage_refs.append(nid)
    dup_refs = {nid for nid in stage_refs if stage_refs.count(nid) > 1}
    if dup_refs:
        errors.append(f"node_id referenced by multiple stages (breaks bijection): {sorted(dup_refs)}")

    # A3 的低成本机械提示（2026-10-30）：站 label 里出现 "or" / "／" / "/" 往往就是
    # 「两份职能挤在一站」的自我暴露——模型自己的写法："correction or contradiction"。
    # 只报警告不进 error：合法用法存在（"actually / in fact" 只是并列同义标签），
    # 但每一处都值得人工扫一眼。**这不是阶段数红线**，不看数量、只看标签的写法。
    for s in stages:
        lab = s.get("label", "") or ""
        two = bool(re.search(r"\bor\b|／", lab, re.I))
        if not two and "/" in lab:
            # 只看「最后一个冒号之后」那一段：冒号前是分类前缀，冒号后才是职能说法
            tail = lab.split(":")[-1].strip() if ":" in lab else lab
            if "/" in tail:
                parts = [p.strip() for p in tail.split("/") if p.strip()]
                # 紧挨 "/" 的两个词若字面高度相似 → 拼写变体（actualy/actually），不是两份职能
                if len(parts) >= 2 and difflib.SequenceMatcher(
                        None, parts[0].lower()[:12], parts[1].lower()[:12]).ratio() < 0.8:
                    two = True
        if two:
            warnings.append(f"E1 stage {s.get('id','?')} label names more than one function: "
                            f"'{lab[:70]}' — one stage, one job (or state why they cannot be separated)")

    # ── C1 硬断言（2026-10-30）────────────────────────────────
    # 背景（notes/2026-10-30_缺口清单与补法.md §C1）：prompt 写了、validator 也查了，
    # 但查出来的东西**不挡住任何东西**（E1 只进 observations，blocks 只数个数）。
    # 这里只加「能被机械判」的那几条；判不了的（E1 粒度、E3 词形真假）老实留给人工。
    def _names_tradition(text: str) -> list:
        low = (text or "").lower()
        return [n for n in LANGUAGE_NAMES if re.search(rf"(?<![a-z]){re.escape(n)}(?![a-z])", low)]

    # A1：跨学科站必须带「语言 + 词形 + 发生了什么」，不许只写「经阿拉伯中转」
    cdx = entry.get("cross_disciplinary", {}) or {}
    cd_stations = cdx.get("stations")
    if cdx.get("present") is True:
        if not isinstance(cd_stations, list) or not cd_stations:
            errors.append("cross_disciplinary.present=true but no 'stations' — every mediating "
                          "station must name language + term + what happened there (A1)")
        else:
            for i, stn in enumerate(cd_stations, 1):
                for k in ("language", "term", "event"):
                    if not (isinstance(stn, dict) and stn.get(k)):
                        errors.append(f"cross_disciplinary.stations[{i}] missing '{k}'")
            if len(cd_stations) < 2:
                warnings.append(f"E3 cross-disciplinary stations={len(cd_stations)} — "
                                "a single station rarely justifies a separate layer")
        blocks_cd = cdx.get("blocks") or []
        for b in blocks_cd:
            title = b.get("title", "") if isinstance(b, dict) else ""
            # 2026-10-30：降为 warn。原打算当 error，但「点名传统」没有可靠词表——
            # 'Roman administrative computation' / 'Common-law actual' 都是好标题，
            # 却不在任何语言名表里。机械判得了「有没有写词形」（stations），
            # 判不了「标题够不够具体」，后者交人工。
            if not _names_tradition(title):
                warnings.append(f"E3 block title names no listed language/tradition: '{title[:60]}' "
                                f"(manual check — is the station locatable?)")
        # A2：提到一个语域，就得给出该语域的实际搭配（warn，判真假留给人工）
        for b in blocks_cd:
            if isinstance(b, dict) and len((b.get("prose") or "")) < 200:
                warnings.append(f"E5 thin cross-disciplinary block '{str(b.get('title'))[:40]}' "
                                f"({len(b.get('prose') or '')} chars) — expect concrete collocations")
        langs_in_blocks = " ".join(
            f"{b.get('title','')} {b.get('prose','')}" for b in blocks_cd if isinstance(b, dict)).lower()
        for stn in (cd_stations or []):
            if isinstance(stn, dict) and stn.get("language"):
                if stn["language"].split()[0].lower() not in langs_in_blocks:
                    warnings.append(f"station language '{stn['language']}' never discussed in any block")
    elif cdx.get("present") is False:
        # A1 阴性结论也必须带范围：点不出 2 个传统 = 没做排除，只是没写
        if len(_names_tradition(cdx.get("reason", ""))) < 2:
            warnings.append("cross_disciplinary.present=false with an unbounded reason — "
                            "a negative conclusion must name the traditions it rules out (A1)")

    # A4：四项语用功能，缺哪项报哪项（缺一项 = 那一项没写）
    if isinstance(sf, dict) and sf.get("status") == "write":
        prose_low = (sf.get("prose") or "").lower()
        missing = [name for name, pat in SENTENCE_FUNCTION_MARKERS.items()
                   if not re.search(pat, prose_low)]
        if missing:
            errors.append(f"sentence_function missing required sub-function(s): {missing} — "
                          f"four items are mandatory (mitigation/face, self-repair/postposed, "
                          f"negation/interrogation, turn-initial); say 'no instance' if true")

    # E2 阶段↔节点：声明为语义阶段的节点必须被某一站引用（否则轨迹与网络不一致）
    for n in nodes:
        t = str(n.get("type", "")).lower().replace("-", " ").replace("_", " ")
        if "semantic" in t and n.get("id") not in stage_refs:
            errors.append(f"node {n.get('id')} is typed a semantic stage but no stage references it")

    # numeric confidence scan (iron rule 1)
    strings = all_strings(entry)
    joined = "\n".join(strings)
    # 先把节点/边/阶段这类标识符（N15、E3、s1 …）掩掉，再扫数字置信度。
    # 否则 light（「轻、不重」）这种词的正文里出现 "weight (N15)" 会被误判成
    # 「weight + 数字 = 数字置信度」——2026-10-08 bug 2，纯误报。
    masked = re.sub(r"\b[A-Za-z]+\d+\b", "IDREF", joined)
    # 2026-10-30 bug 3：**列表编号当置信度**。actually 里 "…cannot be established with
    # certainty from the surviving record. (1) Anglo-Norman actual…" ——那个 "(1)" 是
    # 枚举序号，被 `certainty … \d` 抓成 error。这条 error 的代价从 10-30 起变大：
    # C2 规定 error 必须重跑，一个误报 = 白烧一棵树 + 最后整棵标 FAIL。
    # 所以两处收紧：① 掩掉枚举序号 ② 数字必须是小数/百分比形态，纯整数一律不算。
    masked = re.sub(r"\(\s*\d{1,3}\s*\)", "ENUMREF", masked)       # (1) (2) (iii 不在此列)
    masked = re.sub(r"(?m)^\s*\d{1,3}[.)]\s", "ENUMREF ", masked)   # 行首 "1. " 编号
    num_conf = re.findall(
        r"(?i)(?:confidence|certainty|probability|likelihood|weight|score)"
        r"[^\n]{0,25}?(?<![\w.])(?:\d+\.\d+|\d{1,3}\s*%)", masked)
    pct = re.findall(r"\b\d{1,3}(?:\.\d+)?\s*%", joined)
    if num_conf:
        errors.append(f"numeric confidence detected near: {num_conf[:3]}")
    if pct:
        warnings.append(f"percentage literals present (may be prose, not weights): {pct[:5]}")

    # (iron rule 6 removed — generation schema has no graph-metric fields,
    #  so "model narrates centrality/degree" cannot occur structurally; the
    #  keyword scan only produced false positives on ordinary English like
    #  "degree of certainty". See notes on 2026-09-01.)

    # 字数预算已删除（2026-09-13）：contract §7「不设字数硬指标」——
    # 硬预算诱导模型优先满足可机械核对的字数、牺牲无法机械核对的真实性。
    # 渲染词数仅在 main() 里作为信息打印，不参与判定。

    # E1–E8 穷尽性阈值（warn-only，黄灯交人工复核；绝不在 prompt 里，LESSONS #32）
    # E1 stages：2026-10-12 由 项目负责人 拍板**降为观察项**（与 E2 nodes 同病同治）。
    if observations is not None and len(stages) < THRESHOLD_OBSERVE["stages"]:
        observations.append(
            f"E1 semantic stages={len(stages)} (< 参考线 {THRESHOLD_OBSERVE['stages']}；观察项，不判定)")
    # E2 nodes：2026-10-11 由 项目负责人 拍板**降为观察项**（不计 warnings / 不影响 PASS-FAIL）。
    if observations is not None and len(nodes) < THRESHOLD_OBSERVE["nodes"]:
        observations.append(
            f"E2 network nodes={len(nodes)} (< 参考线 {THRESHOLD_OBSERVE['nodes']}；观察项，不判定)")
    if len(edges) < THRESHOLD_WARN["edges"]:
        warnings.append(f"E2b network edges={len(edges)} (< warn {THRESHOLD_WARN['edges']}; fail < 14)")

    # E2c/E2d 连通性（2026-11-05 加）。
    # 为什么加：cleave_2 的形式链 N1→N11 与语义链 N12→N14 之间**一条边都没有**，
    # N18（biblical marriage covenant）连一条边都不挂 —— 一个「列出了但没接进历史」的节点，
    # 等于没解释它为什么在那儿。原来的 validator 一处连通性检查都没有。
    cn = connectivity(entry)
    if cn["n_nodes"] > 1 and cn["n_components"] > 1:
        msg = (f"E2c network is split into {cn['n_components']} disconnected components: "
               f"{_describe_comps(cn)} — every node must be reachable from every other node "
               f"through the edge list. A node you listed but never linked into the history is "
               f"a form you have not placed: supply the edge (source/target/mechanism/"
               f"interpretation) or drop it from the node list")
        (errors if CONNECTIVITY_LEVEL == "error" else warnings).append(msg)
    if cn["isolated"]:
        names = "; ".join(f"{i} ('{(cn['labels'].get(i) or '')[:40]}')" for i in cn["isolated"][:6])
        more = f" …共 {len(cn['isolated'])} 个" if len(cn["isolated"]) > 6 else ""
        msg = (f"E2d isolated node(s) with no edge at all: {names}{more} — a listed form or "
               f"system that no edge touches is not part of the reconstruction")
        (errors if CONNECTIVITY_LEVEL == "error" else warnings).append(msg)

    # E2e 弱变化类别 ↔ 后缀记法（2026-11-06 加，零成本纯正则，见 weak_class_check 上方注释）
    errors.extend(weak_class_check(entry))

    cd = entry.get("cross_disciplinary", {})
    if cd.get("present"):
        blocks = cd.get("blocks", []) if isinstance(cd.get("blocks"), list) else []
        if len(blocks) < THRESHOLD_WARN["blocks"]:
            warnings.append(f"E3 cross-disciplinary blocks={len(blocks)} (< warn {THRESHOLD_WARN['blocks']}; fail < 2)")

    # E4/E5 存在性下界（从 prompt 移出；warn-only；正则代理，宁可多亮黄灯交人工）
    # 注：E7（点名语料库）不在此实现——见文件顶部 THRESHOLD_WARN 下方的说明。
    ph = entry.get("phonology_orthography") or {}
    if ph.get("present"):
        ipa_variants = re.findall(r"/[^/\s][^/]*/", ph.get("prose", ""))
        if len(ipa_variants) < 2:
            warnings.append(f"E4 phonology IPA variants={len(ipa_variants)} (warn < 2)")
    if cd.get("present"):
        reg_markers = set(re.findall(
            r"\b(?:legal|theological|ecclesiastical|scientific|mathematical|computational|medical|grammatical|philosophical)\b",
            " ".join(all_strings(entry)), re.I))
        if len(reg_markers) < 2:
            warnings.append(f"E5 register markers={len(reg_markers)} (warn < 2)")
    # 遗留启发式（原标 E7，实为已删除的 deep_schema 的代理指标）：结论里的抽象层词。
    # 仅黄灯，不判定；E7 现已改指「点名语料库」（当前不实施）。
    concl = entry.get("conclusion", "")
    level_words = set(re.findall(
        r"\b(?:root|etymological|technical|ordinary|discourse|lexical|grammatical|level|schema|opposition|abstraction|invariant)\b",
        concl, re.I))
    if len(level_words) < 3:
        warnings.append(f"conclusion abstraction-words={len(level_words)} (warn < 3; legacy deep-schema proxy)")

    return errors, warnings


# ── minimal deterministic renderer (smoke only) ───────────
def render_md(entry):
    L = []
    m = entry.get("$meta", {})
    L.append(f"# {m.get('word','?')} — a reconstruction\n")
    L.append(f"> **Abstract.** {entry.get('abstract','')}\n")
    o = entry.get("object_of_reconstruction", {})
    L.append("## §1 The object of reconstruction\n")
    L.append(o.get("prose", ""))
    L.append("\n**Functions:** " + ", ".join(o.get("functions", [])) + "\n")
    e = entry.get("evidence_scope_certainty", {})
    L.append("## §2 Evidence, scope, and degrees of certainty\n")
    L.append(e.get("prose", ""))
    if e.get("backbone_summary"):
        L.append(f"\n> backbone: {e['backbone_summary']}\n")
    r = entry.get("reconstruction", {})
    root = r.get("root", {})
    if root.get("present"):
        L.append(f"## §3 Earliest reconstructible ancestor: {root.get('form','')}\n")
        if root.get("gloss"):
            L.append(f"*({root.get('gloss')})*\n")
        L.append(root.get("prose", ""))
        # Falsified-by（SCHEMA-v0.3 §4 渲染映射：§3 = form/gloss + prose + Falsified-by）
        if root.get("falsification"):
            L.append(f"\n**Falsified by:** {root['falsification']}\n")
    L.append("\n## §4–8 Derivational & transmission chain\n")
    for c in r.get("chain", []):
        L.append(f"**{c.get('stage')}. {c.get('form','')}** ({c.get('gloss','')}) — `{c.get('from','')} → {c.get('to','')}`")
        L.append(c.get("prose", ""))
    for key, title in [
        ("cross_disciplinary", "§5 Cross-disciplinary interface"),
        ("borrowing_transmission", "§7 Borrowing & transmission"),
    ]:
        obj = entry.get(key, {})
        if obj.get("present"):
            L.append(f"\n## {title}\n")
            blocks = obj.get("blocks") or [{"title": "", "prose": obj.get("prose", "")}]
            for b in blocks:
                if b.get("title"):
                    L.append(f"### {b['title']}\n")
                L.append(b.get("prose", ""))
    st = entry.get("semantic_trajectory", {})
    if st.get("present"):
        L.append("\n## §9 Semantic trajectory\n")
        for s in st.get("stages", []):
            L.append(f"**{s.get('id')} — {s.get('label')}**\n")
            L.append(s.get("prose", ""))
        sf = st.get("sentence_function", {})
        if sf.get("status") == "write":
            L.append("\n### Sentence-level function\n")
            L.append(sf.get("prose", ""))
        elif sf.get("status") == "weakened":
            L.append("\n### Semantic role\n")
            L.append(sf.get("prose", ""))
        elif sf.get("status") == "na":
            L.append(f"\n_(sentence-function section N/A — {sf.get('reason','')})_\n")
    po = entry.get("phonology_orthography", {})
    if po.get("present"):
        L.append("\n## §10 Phonological & orthographic development\n")
        L.append(po.get("prose", ""))
    net = entry.get("network", {})
    L.append("\n## §11 Formal network model\n")
    L.append("### §11.1 Node inventory\n")
    L.append("| id | label | type | definition |")
    L.append("|---|---|---|---|")
    for n in net.get("nodes", []):
        L.append(f"| {n.get('id')} | {n.get('label')} | {n.get('type')} | {n.get('definition')} |")
    L.append("\n### §11.2 Edge types used\n")
    L.append(", ".join(net.get("edge_types_used", [])))
    # 边类型定义表（修订 2026-09-04：此前只列缩写不列全称，造成"R 没定义"的表象。
    # 根因在渲染层缺定义文字，不在 JSON 层用了未定义类型。此处补上，与 contract §2 对齐。）
    EDGE_DEFS = {
        "G": ("Genetic inheritance", "regular sound-change descent (PIE → Latin)"),
        "M": ("Morphological derivation", "affixation/compounding (actus + -ālis → actualis)"),
        "B": ("Borrowing / lexical transmission", "cross-language borrowing (Latin → French → English)"),
        "C": ("Conceptual translation (calque)", "a concept from one tradition loaded onto an existing word (Greek energeia → Latin actus)"),
        "R": ("Semantic reinforcement", "a parallel form in another language models an independent development (Latin actualiter → English actually)"),
        "S": ("Semantic-pragmatic change", "meaning/pragmatics within a language (in fact → counterexpectation)"),
        "P": ("Phonological / orthographic development", "sound/spelling change (yod coalescence)"),
    }
    L.append("| type | name | meaning |")
    L.append("|---|---|---|")
    for t in net.get("edge_types_used", []):
        if t in EDGE_DEFS:
            name, meaning = EDGE_DEFS[t]
            L.append(f"| {t} | {name} | {meaning} |")
        else:
            L.append(f"| {t} | *(unlisted)* | *(composite or proposed type)* |")
    L.append("\n### §11.3 Edge list\n")
    L.append("| id | source | target | type | mechanism | interpretation |")
    L.append("|---|---|---|---|---|---|")
    for ed in net.get("edges", []):
        L.append(f"| {ed.get('id')} | {ed.get('source')} | {ed.get('target')} | {ed.get('type')} | {ed.get('mechanism','')} | {ed.get('interpretation','')} |")
    # §11.4 / §11.5（2026-10-30）：prompt 从 v0.3 起就写着「由脚本从你的 edge list 算」，
    # 而脚本一直不存在 → 这两节被静默丢掉。现在补上：零 token、确定性、可复算。
    try:
        import sys as _sys
        from pathlib import Path as _Path
        _sys.path.insert(0, str(_Path(__file__).resolve().parent.parent))
        import network_metrics as _nm
        L.append("\n" + _nm.render_graph_block(net.get("nodes", []), net.get("edges", [])))
        L.append("\n" + _nm.render_metrics_block(net.get("nodes", []), net.get("edges", [])))
    except Exception as exc:                      # noqa: BLE001 —— 指标算不出不许挡住渲染
        L.append(f"\n_(§11.4 / §11.5 unavailable: {exc})_")
    cf = entry.get("collateral_family", {})
    if cf.get("present"):
        L.append("\n## §12 Collateral family\n")
        L.append(cf.get("prose", ""))
        L.append("\nMembers: " + ", ".join(cf.get("members", [])))
    L.append("\n## §13 Hypotheses\n")
    for h in entry.get("hypotheses", []):
        L.append(f"### {h.get('id')} — {h.get('title')}\n")
        L.append(h.get("prose", ""))
        L.append(f"\n**Prediction:** {h.get('prediction','')}")
        L.append(f"\n**Falsified by:** {h.get('falsified_by','')}")
        L.append(f"\n**Derivation:** " + ", ".join(h.get("derivation_from_network", [])))
        L.append("")
    L.append("\n## §13a Rejected hypotheses\n")
    for r in entry.get("rejected_hypotheses", []):
        L.append(f"**Rejected:** {r.get('statement','')}")
        L.append(f"\n**Reason rejected:** {r.get('reason_rejected','')}\n")
    L.append("## §14 Conclusion\n")
    L.append(entry.get("conclusion", ""))
    return "\n\n".join(L)


def word_count(md):
    words = re.findall(r"[A-Za-z][A-Za-z'\-]*", md)
    return len(words)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--word", default="actually")
    ap.add_argument("--pos", default="adverb")
    ap.add_argument("--max-tokens", type=int, default=48000)
    args = ap.parse_args()

    api_key, meta = load_profile()
    template = PROMPT_FILE.read_text(encoding="utf-8")
    system = template.replace("{word}", args.word).replace("{pos}", args.pos)

    print(f"🚀 smoke test v0.3: {args.word} ({args.pos}) via {meta['model_id']}")
    content, usage = call_llm(api_key, meta, system,
                              f"Generate the v0.3 research-article JSON for {args.word}. "
                              f"Return only the JSON object.",
                              max_tokens=args.max_tokens)
    entry = extract_json(content)

    obs = []
    errors, warnings = validate(entry, observations=obs)
    md = render_md(entry)
    # 词数仅作信息打印：contract §7「不设字数硬指标」（原 ≥3000 警告已于 2026-09-13 删除）。
    wc = word_count(md)

    SMOKE_DIR.mkdir(parents=True, exist_ok=True)
    json_path = SMOKE_DIR / f"{args.word}_v03.json"
    md_path = SMOKE_DIR / f"{args.word}_v03_rendered.md"
    json_path.write_text(json.dumps(entry, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    md_path.write_text(md + "\n", encoding="utf-8")

    print(f"\n=== RESULT ===")
    print(f"model:        {meta['model_id']}")
    print(f"tokens:       prompt={usage.get('prompt_tokens',0)} completion={usage.get('completion_tokens',0)}")
    print(f"word count:   {wc}")
    print(f"errors:       {len(errors)}")
    for e in errors:
        print(f"  ❌ {e}")
    print(f"warnings:     {len(warnings)}")
    for w in warnings:
        print(f"  ⚠️  {w}")
    print(f"observations: {len(obs)}  (参考项，不判定)")
    for o in obs:
        print(f"  👁  {o}")
    print(f"\nJSON: {json_path}")
    print(f"MD:   {md_path}")
    print(f"\n{'✅ PASS' if not errors else '❌ FAIL'} (smoke: JSON parsed + rendered; errors listed above are contract violations)")


if __name__ == "__main__":
    main()
