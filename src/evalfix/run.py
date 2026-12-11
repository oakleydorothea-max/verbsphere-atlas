#!/usr/bin/env python3
"""evalfix/run.py — 一条命令跑完「评估 → 汇总 → 改稿 → 重渲染 → 校验」。

六步路线第 1 步（2026-11-01 项目负责人 定案）。**粗版**：能跑通、能以 validator 0 errors 收尾
就够；评分锚、误报率、成本报表、代码整洁**这一版都不做**。

    python3 src/evalfix/run.py                       # 默认 batch_noleak_flash，跑三家评委
    python3 src/evalfix/run.py --reuse-judges DIR    # 复用已有评委报告，不花评委的钱
    python3 src/evalfix/run.py --dry-run             # 只打印各阶段规模，不调 API

阶段产物全部落在 <batch>/_evalfix/<时间戳>/：
    judges/{astra,gemini31,argon}.md   三家评委原始回答
    merged.json                        汇总后的待改清单（{path, instruction, why}）
    fixes.json                         改稿模型返回的 {path: 新文字}
    run.json                           计数 / 成本 / validator 结论 / 被丢掉的路径
"""
import argparse
import json
import os
import re
import shutil
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
PROJ = HERE.parents[1]
sys.path.insert(0, str(PROJ / "src" / "generator"))
sys.path.insert(0, str(PROJ / "src"))
import smoke_v03 as S  # noqa: E402
sys.path.insert(0, str(HERE))
import mapref  # noqa: E402  —— §↔字段对照表 / 引句命中 / 重复句（2026-11-05）

REQUESTY = "https://router.requesty.ai/v1/chat/completions"
JUDGES = [
    ("astra", "openai/gpt-6-astra"),
    ("gemini31", "google/gemini-3.1-pro-preview"),
    ("argon", "vertex/gemini-4-argon"),
]

# 2026-11-14 项目负责人 定：接下来的测试**只用一个模型**，看便宜模型够不够。
#   python3 src/evalfix/run.py --judges flash
# 别名表（一个名字 = 一位评委）；也可以用「名字=完整模型名」自定义，见 parse_judges()。
JUDGE_ALIASES = {
    "flash": ("flash", "deepseek-v4-flash"),
    "deepseek": ("flash", "deepseek-v4-flash"),
    "astra": ("astra", "openai/gpt-6-astra"),
    "gemini31": ("gemini31", "google/gemini-3.1-pro-preview"),
    "argon": ("argon", "vertex/gemini-4-argon"),
}


def parse_judges(spec):
    """把 --judges 的字符串翻成 [(tag, model), ...]。

    "flash"                  → [("flash", "deepseek-v4-flash")]
    "flash,gpt=openai/gpt-x" → [("flash", ...), ("gpt", "openai/gpt-x")]
    不认识的名字直接报错（不静默忽略 —— 少一位评委没人会注意到）。
    """
    out, seen = [], set()
    for raw in (spec or "").split(","):
        raw = raw.strip()
        if not raw:
            continue
        if "=" in raw:
            tag, _, model = raw.partition("=")
            tag, model = tag.strip(), model.strip()
            if not tag or not model:
                raise SystemExit(f"--judges 写法不对：{raw!r}（要 名字=模型名）")
        else:
            if raw not in JUDGE_ALIASES:
                raise SystemExit(f"--judges 不认识 {raw!r}；可用："
                                 f"{', '.join(sorted(JUDGE_ALIASES))} 或 名字=模型名")
            tag, model = JUDGE_ALIASES[raw]
        if tag in seen:                      # 同名两位评委 → 报告互相覆盖，直接拦
            raise SystemExit(f"--judges 里名字重复：{tag!r}")
        seen.add(tag)
        out.append((tag, model))
    if not out:
        raise SystemExit("--judges 是空的")
    return out


# 哪个评委走哪条通道：Requesty（聚合平台，$ 计价、实时回传费用）
# 还是 profile（DeepSeek 直连，￥ 计价、按价目表折 $）。2026-11-14 加。
JUDGE_ROUTER = {"flash": "profile"}
# 直连通道的单价：元 / 百万 token（取自 cost_ledger 里实测的 pin / pout）
PRICE_CNY_PER_M = {"deepseek-v4-flash": (1.02, 2.04), "deepseek-v4-pro": (3.17, 6.34)}
USD_CNY = 6.671
FIX_BATCH = 12          # 每次改几个字段（太大模型容易漏项）


def tok(usage):
    u = usage or {}
    return int(u.get("prompt_tokens") or 0), int(u.get("completion_tokens") or 0)


def log(msg=""):
    print(msg, flush=True)


def trace(outdir, name, rec):
    """全流程可视化用：把「发出去的 prompt + 原始回答」落盘。

    只新增文件、不改既有产物；任何异常都不许影响主流程（2026-11-03 加）。
    """
    try:
        d = Path(outdir) / "trace"
        d.mkdir(parents=True, exist_ok=True)
        (d / f"{name}.json").write_text(
            json.dumps(rec, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    except Exception as exc:                                       # noqa: BLE001
        log(f"    ⚠️  trace 落盘失败（不影响主流程）：{exc}")


# ---------------------------------------------------------------- 路径工具
def tokens(path):
    return re.findall(r"[^.\[\]]+|\[\d+\]", path)


def getv(obj, path):
    cur = obj
    for t in tokens(path):
        cur = cur[int(t[1:-1])] if t.startswith("[") else cur[t]
    return cur


def setv(obj, path, val):
    toks = tokens(path)
    cur = obj
    for t in toks[:-1]:
        cur = cur[int(t[1:-1])] if t.startswith("[") else cur[t]
    last = toks[-1]
    if last.startswith("["):
        cur[int(last[1:-1])] = val
    else:
        cur[last] = val


def leaf_paths(obj, prefix=""):
    """所有非空字符串字段的路径（$meta 除外）。"""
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


def parse_json_any(text):
    """从模型回答里取出 JSON —— 对象或数组都行。"""
    t = (text or "").strip()
    if not t:
        raise ValueError("空回答")
    m = re.search(r"```(?:json)?\s*(.+?)\s*```", t, re.DOTALL)
    if m:
        t = m.group(1).strip()
    try:
        return json.loads(t)
    except Exception:                                              # noqa: BLE001
        pass
    for i, ch in enumerate(t):
        if ch in "[{":
            try:
                return json.JSONDecoder().raw_decode(t[i:])[0]
            except Exception:                                      # noqa: BLE001
                continue
    raise ValueError("找不到可解析的 JSON")


# ---------------------------------------------------------------- API
def requesty_key():
    k = os.environ.get("REQUESTY_API_KEY")
    if k:
        return k
    for p in (PROJ / ".env",):
        if p.exists():
            for line in p.read_text(encoding="utf-8").splitlines():
                if line.strip().startswith("REQUESTY_API_KEY"):
                    return line.split("=", 1)[1].strip().strip("\"'")
    raise SystemExit("没有 REQUESTY_API_KEY（环境变量或项目 .env）")


def call_direct(model, user, max_tokens=32000):
    """走 profile 里的 DeepSeek 直连，**不强制 JSON 输出**。

    为什么不复用 smoke_v03.call_llm：那个函数带 response_format={"type":"json_object"}，
    是给生成层逐字段产出 JSON 用的；评委写的是一份 markdown 报告，硬按 JSON 要会退化。
    """
    api_key, meta = S.load_profile()
    url = (meta["base_url"] or "").rstrip("/") + "/chat/completions"
    body = {"model": model,
            "messages": [{"role": "user", "content": user}],
            "max_tokens": max_tokens,
            "temperature": 0.2}
    req = urllib.request.Request(
        url, data=json.dumps(body).encode(),
        headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=2400) as r:
            d = json.load(r)
    except urllib.error.HTTPError as e:
        msg = e.read().decode()[:400]
        if e.code == 400 and "temperature" in msg.lower():
            body.pop("temperature")
            req = urllib.request.Request(
                url, data=json.dumps(body).encode(),
                headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"})
            with urllib.request.urlopen(req, timeout=2400) as r:
                d = json.load(r)
        else:
            raise
    ch = (d.get("choices") or [{}])[0]
    m = ch.get("message", {}) or {}
    txt = m.get("content") or ""
    if isinstance(txt, list):
        txt = "".join(b.get("text", "") for b in txt if isinstance(b, dict))
    return txt, (d.get("usage") or {})


def call_requesty(model, user, key, max_tokens=32000):
    body = {"model": model, "messages": [{"role": "user", "content": user}],
            "max_tokens": max_tokens, "temperature": 0.2}
    req = urllib.request.Request(
        REQUESTY, data=json.dumps(body).encode(),
        headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=2400) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        msg = e.read().decode()[:400]
        if e.code == 400 and "temperature" in msg.lower():
            body.pop("temperature")
            req = urllib.request.Request(
                REQUESTY, data=json.dumps(body).encode(),
                headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"})
            with urllib.request.urlopen(req, timeout=2400) as r:
                return json.load(r)
        raise RuntimeError(f"{model} HTTP {e.code}: {msg}")


# ---------------------------------------------------------------- 阶段 1：评委
def stage_judge(mat, outdir, key, reuse=None, max_tokens=32000):
    jdir = outdir / "judges"
    jdir.mkdir(parents=True, exist_ok=True)
    if reuse:
        src = Path(reuse)
        for tag, _ in JUDGES:
            f = src / f"{tag}.md"
            if not f.exists():
                raise SystemExit(f"--reuse-judges 缺少 {f}")
            shutil.copy(f, jdir / f.name)
        log(f"[1 评委] 复用 {len(JUDGES)} 份（{src}），未调用 API")
        return {t: (jdir / f"{t}.md").read_text(encoding="utf-8") for t, _ in JUDGES}, 0.0

    prompt = (HERE / "prompt_judge.md").read_text(encoding="utf-8")
    user = prompt + "\n\n===== 待审材料 =====\n\n" + mat + "\n"
    reports, cost = {}, 0.0
    for tag, model in JUDGES:
        t0 = time.time()
        try:
            if JUDGE_ROUTER.get(tag) == "profile":
                # 2026-11-14：便宜评委走 DeepSeek 直连（跟改稿同一条通道）。
                # 好处：不依赖请求聚合平台的模型名怎么写、每百万 token 单价一眼可见；
                # 代价：￥计价，下面按价目表折成 $ 好跟 Requesty 那几位并到一栏里。
                txt, u = call_direct(model, user, max_tokens)
                u = u or {}
                pt = int(u.get("prompt_tokens") or 0)
                ct = int(u.get("completion_tokens") or 0)
                pin, pout = PRICE_CNY_PER_M.get(model, (0.0, 0.0))
                cny = pt / 1e6 * pin + ct / 1e6 * pout
                c = cny / USD_CNY
                cost += c
                (jdir / f"{tag}.md").write_text(txt, encoding="utf-8")
                reports[tag] = txt
                trace(outdir, f"step10_judge_{tag}", {
                    "kind": "judge", "judge": tag, "model": model, "router": "profile",
                    "system": "", "user": user, "system_chars": 0, "user_chars": len(user),
                    "response": txt, "response_chars": len(txt),
                    "usage": u, "cost_usd": c, "cost_cny": round(cny, 6),
                    "elapsed_sec": round(time.time() - t0, 1),
                    "note": "便宜评委：DeepSeek 直连（与改稿同一条通道），单价来自价目表",
                })
                log(f"[1 评委] {tag:9s} {time.time()-t0:5.0f}s ans={len(txt)}字 "
                    f"¥{cny:.4f}")
                continue
            d = call_requesty(model, user, key, max_tokens)
        except Exception as exc:                                   # noqa: BLE001
            log(f"[1 评委] {tag} 失败：{exc}")
            reports[tag] = ""
            continue
        ch = d["choices"][0]
        m = ch.get("message", {}) or {}
        txt = m.get("content") or ""
        if isinstance(txt, list):
            txt = "".join(b.get("text", "") for b in txt if isinstance(b, dict))
        u = d.get("usage", {}) or {}
        c = float(u.get("cost") or 0)
        cost += c
        (jdir / f"{tag}.md").write_text(txt, encoding="utf-8")
        reports[tag] = txt
        trace(outdir, f"step10_judge_{tag}", {
            "kind": "judge", "judge": tag, "model": model,
            "system": "", "user": user,
            "system_chars": 0, "user_chars": len(user),
            "response": txt, "response_chars": len(txt),
            "usage": u, "cost_usd": c, "elapsed_sec": round(time.time() - t0, 1),
            "note": "评委收到的是「prompt_judge.md 模板 + 待审材料」拼成的一条 user 消息（无 system）",
        })
        log(f"[1 评委] {tag:9s} {time.time()-t0:5.0f}s finish={ch.get('finish_reason')} "
            f"ans={len(txt)}字 ${c:.4f}")
    return reports, cost


# ---------------------------------------------------------------- 阶段 2：汇总
MERGE_SYS = """你在整理一份或多份独立评估者对同一篇英文词源长文的错误报告，把它们合成一份可执行的改稿清单。
（评估者可能只有一位，也可能有几位；**不要因为只有一位就自己替它补意见**，也不要凑条数。）

规则：
1. 只保留【有具体证据】的条目：说清具体哪句话/哪个形式/哪个数字错了、正确答案是什么。
   纯口味意见（"篇幅太长"、"建议加表格"、"建议补充某方面"）一律丢弃。
2. 多个评委指出同一处错误 → 只出一条，why 里列出是哪几位（只有一位时正常写）。
3. path 必须原样取自下方《可改路径清单》里的一个字符串，**不许自造、不许改写**。
4. 正文用 E1..E30 指代边、N1..N30 指代节点，JSON 里对应 network.edges[0].. 与 network.nodes[0]..
   （**差 1**：E21 ↔ network.edges[20]）。写 path 时别弄错。
5. **评委用「§编号」说话，你必须先翻成字段路径**：下方给了《§编号 ↔ 字段路径对照表》。
   评委说「§3」，你就去看表里的 §3 那几行，不要凭字段名的字面猜。
   如果评委说的章节在表里对应多个字段（比如 §4–8 有 12 站），按它引用的话去逐站比对，选命中的那几站。
6. **同一条事实出现在多个字段时，每个字段各出一条**：
   - 下方《评委引的原句 → 落在哪些字段》是机械比对结果（把评委引号里的原句拿去全文搜，不是模型判断），
     某个引用落在 3 个字段，就说明这句话在这 3 个字段都写着 —— 只改其中一处，另外两处还是错的。
   - 下方《跨字段重复句》是同一条句子在多个字段里完全一样的清单；如果评委批评的正是这类句子，同样每处各出一条。
   - 这种情况下 instruction 要写成"同一句也出现在 X 字段，那里要按同样的正确事实改"，方便编辑对齐口径。
7. instruction 用中文写给编辑：现有什么、错在哪、正确的事实是什么、这一段其余部分不要动。
   可以照抄英文原句作引用。
8. 输出**一个 JSON 数组**，元素形如：
   {"path": "...", "instruction": "...", "why": "astra+gemini31", "confidence": "high|medium"}
   confidence=medium 用于"可能是错但评委没给死证据"的条目。不要输出任何其他文字。"""


def stage_merge(reports, batch, outdir, key, model, dry_run=False):
    paths = leaf_paths(batch)
    listed = "\n".join(paths)
    # ↓↓↓ 2026-11-05 第 5 步三条之二：给汇总补「§ ↔ path」的桥（断点 A）
    smap = mapref.render_map_block(batch)
    hits = mapref.quote_hits(reports, batch)
    dups = mapref.dup_sentences(batch)
    refs = mapref.ref_hits(reports, batch)
    blocks = []
    for tag, _ in JUDGES:
        txt = reports.get(tag) or ""
        if txt.strip():
            blocks.append(f"===== 评委 {tag} 的报告 =====\n\n{txt.strip()}\n")
    user = (MERGE_SYS
            + "\n\n===== §编号 ↔ 字段路径对照表（渲染稿的每一节 ↔ 它其实住在哪个字段）=====\n\n"
            + smap
            + "\n\n===== 评委引的原句 → 落在哪些字段（机械全文搜索，非模型判断）=====\n\n"
            + mapref.render_hits_block(hits)
            + "\n\n===== 跨字段重复句（同一条句子在 ≥2 个字段一字不差）=====\n\n"
            + mapref.render_dups_block(dups)
            + "\n\n===== 评委自己在条目里点出的章节/实体号（机械展开成字段，不是模型判断）=====\n\n"
            + mapref.render_refs_block(refs)
            + f"\n\n===== 可改路径清单（共 {len(paths)} 条）=====\n\n" + listed
            + "\n\n" + "\n".join(blocks))
    log(f"[2 汇总] 输入 {len(user)} 字（路径 {len(paths)} 条，报告 "
        f"{sum(1 for t,_ in JUDGES if (reports.get(t) or '').strip())} 份）"
        f" · §对照表 {len(mapref.section_map(batch))} 行 · 引句命中 {len(hits)} 条"
        f" · 重复句 {len(dups)} 条 · 评委点出多处 {len(refs)} 条")
    json.dump({"section_map": mapref.section_map(batch), "quote_hits": hits,
               "dup_sentences": dups, "ref_hits": refs},
              open(outdir / "mapref.json", "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    if dry_run:
        return [], 0.0, hits, dups, refs

    api_key, meta = S.load_profile()
    meta = dict(meta)
    meta["model"] = model
    content, usage = S.call_llm(api_key, meta, "", user, max_tokens=32000)
    (outdir / "merge_raw.md").write_text(content, encoding="utf-8")
    trace(outdir, "step20_merge", {
        "kind": "merge", "model": model,
        "system": MERGE_SYS, "user": user,
        "system_chars": len(MERGE_SYS), "user_chars": len(user),
        "response": content, "response_chars": len(content),
        "usage": usage,
        "note": "汇总的 system 是 MERGE_SYS 规则，user 里是「§对照表 + 引句命中 + 重复句 + 可改路径清单 + 三份评委报告」",
    })
    try:
        items = parse_json_any(content)
    except Exception as exc:                                       # noqa: BLE001
        raise SystemExit(f"[2 汇总] 解析不出 JSON：{exc}（原文见 merge_raw.md）")
    if isinstance(items, dict):
        items = items.get("items") or items.get("fixes") or []
    good, bad = [], []
    for it in items if isinstance(items, list) else []:
        p = (it or {}).get("path", "")
        if not isinstance(p, str) or p not in paths:
            bad.append(p)
            continue
        if not (it.get("instruction") or "").strip():
            bad.append(p)
            continue
        good.append({"path": p, "instruction": it["instruction"],
                     "why": it.get("why", ""), "confidence": it.get("confidence", "high")})
    # 同一 path 出现多次时合并指令 —— 否则下一步 dict 会把前一条静默覆盖掉
    by_path, order = {}, []
    for it in good:
        if it["path"] in by_path:
            by_path[it["path"]]["instruction"] += "\n\n另：\n" + it["instruction"]
            if it["why"] and it["why"] not in by_path[it["path"]]["why"]:
                by_path[it["path"]]["why"] += "+" + it["why"]
        else:
            by_path[it["path"]] = it
            order.append(it["path"])
    merged_n = len(good)
    good = [by_path[p] for p in order]
    cost = float((usage or {}).get("cost") or 0)
    json.dump(good, open(outdir / "merged.json", "w", encoding="utf-8"),
              ensure_ascii=False, indent=1)
    log(f"[2 汇总] 有效 {merged_n} 条 → 合并同字段后 {len(good)} 条 · "
        f"丢弃 {len(bad)} 条（路径不存在或指令为空） · ${cost:.4f}")
    if bad:
        log(f"         丢弃的 path: {bad[:8]}{' …' if len(bad) > 8 else ''}")
    return good, cost, hits, dups, refs


# ------------------------------------------------- 阶段 2.5：补「同一条事实的另一处」
def stage_expand(items, batch, hits, dups, refs, outdir):
    """断点 B 的确定性补丁（2026-11-05）：
    汇总有可能还是只点了其中一处（它毕竟是个模型）。这里用机械比对再兜一次底 ——
    评委引的原句若在多个字段都有，把其余字段补成条目；跨字段重复句同理。
    零 API、零额外推理；补出来的每条都留痕（derived_from / matched_quote）。"""
    before = len(items)
    items2, derived = mapref.expand_duplicates(items, batch, hits, dups, refs)
    if derived:
        json.dump(derived, open(outdir / "derived_items.json", "w", encoding="utf-8"),
                  ensure_ascii=False, indent=1)
        log(f"[2.5 补漏] 同一条事实的另一处：{before} 条 → {len(items2)} 条（补 {len(derived)} 条，零 token）")
        for d in derived:
            log(f"           + {d['path']}  ← {d['derived_from']}")
    else:
        log(f"[2.5 补漏] 无需补条目（{before} 条）")
    return items2


# ---------------------------------------------------------------- 阶段 3：改稿
FIX_SYS = """你是学术编辑，负责修正一篇已完成的英文词源长文的局部错误。你只会收到若干条
{path, instruction, current}：current 是该字段现有文字，instruction 说明要改什么、正确的语言事实是什么。
要求：① **只做外科手术，不重写整段**：instruction 点名改哪一句就只改那一句，同段其余句子、例子、括号注释、破折号风格、
粗体与斜体约定、[unverified] 标记都要原样保留；② 仍用英文写作，学术语气不变，长度相当，
**新文字的长度必须与 current 相当（±20%）**；current 有三千字就还三千字，不许把它压成三百字的提纲；③ 严格按 instruction 给出的事实下判断，**不要自己另发明事实或补充新的语言材料**；
④ 有的条目 instruction 开头会说「这一处是同一条事实的另一处出现」——那是同一个错误在文章里
写了两遍，处理它的那一句即可，**不要因为别处也提过就故意写得不一致**：同一事实在任何字段里都必须说同一句话；
⑤ 输出**一个 JSON 对象**，键是 path 原字符串，值是该字段改写后的完整新文字（字符串）。
不要输出任何解释、不要加 markdown 代码围栏以外的内容，不要改动 key 的写法。"""


def stage_fix(items, batch, outdir, key, model):
    _, meta0 = S.load_profile()
    meta = dict(meta0)
    meta["model"] = model
    api_key, _ = S.load_profile()
    fixes, cost, rejected = {}, 0.0, []
    tin = tout = 0
    for i in range(0, len(items), FIX_BATCH):
        chunk = [{**it, "current": getv(batch, it["path"])} for it in items[i:i + FIX_BATCH]]
        user = ("下面是 " + str(len(chunk)) + " 条待改字段。请逐条改写并只返回 JSON 对象。\n\n"
                + json.dumps(chunk, ensure_ascii=False, indent=1))
        try:
            content, usage = S.call_llm(api_key, meta, FIX_SYS, user, max_tokens=32000)
        except Exception as exc:                                   # noqa: BLE001
            log(f"[3 改稿] 第 {i//FIX_BATCH+1} 批失败：{exc}")
            continue
        cost += float((usage or {}).get("cost") or 0)
        trace(outdir, f"step30_fix_{i//FIX_BATCH+1}", {
            "kind": "fix", "model": model, "batch": i // FIX_BATCH + 1,
            "system": FIX_SYS, "user": user,
            "system_chars": len(FIX_SYS), "user_chars": len(user),
            "response": content, "response_chars": len(content),
            "usage": usage,
            "note": "改稿的 system 是 FIX_SYS 规则（外科手术式修改），user 是待改字段清单",
        })
        _i, _o = tok(usage)
        tin += _i
        tout += _o
        try:
            got = parse_json_any(content)
        except Exception as exc:                                   # noqa: BLE001
            log(f"[3 改稿] 第 {i//FIX_BATCH+1} 批 JSON 解析失败：{exc}")
            continue
        if isinstance(got, list):
            got = {g["path"]: g.get("text", "") for g in got if isinstance(g, dict)}
        miss = [c["path"] for c in chunk if c["path"] not in got]
        for c in chunk:                       # 长度闸门：模型爱把整段压成提纲
            new = got.get(c["path"])
            if not (isinstance(new, str) and new.strip()):
                continue
            oldlen = len(c.get("current") or "")
            if oldlen >= 200 and not (0.75 * oldlen <= len(new) <= 1.35 * oldlen):
                rejected.append({"path": c["path"], "old": oldlen, "new": len(new)})
                continue
            fixes[c["path"]] = new
        log(f"[3 改稿] 第 {i//FIX_BATCH+1} 批：要 {len(chunk)} 回 {len(got)}"
            + (f" · 缺 {miss}" if miss else ""))
    json.dump(fixes, open(outdir / "fixes.json", "w", encoding="utf-8"),
              ensure_ascii=False, indent=1)
    log(f"[3 改稿] 合计 {len(fixes)} 条改写 · ${cost:.4f} · tokens {tin}+{tout}")
    if rejected:
        log(f"[3 改稿] ⛔ 长度突变被拒 {len(rejected)} 条（原文保留）：")
        for r in rejected:
            log(f"         {r['path']}  {r['old']} → {r['new']} 字")
    json.dump(rejected, open(outdir / "rejected_length.json", "w", encoding="utf-8"),
              ensure_ascii=False, indent=1)
    return fixes, cost, tin, tout


# ---------------------------------------------------------------- 阶段 4/5：落地 + 校验
def stage_apply(batch, fixes):
    changed = 0
    for path, new in fixes.items():
        try:
            old = getv(batch, path)
        except Exception:                                          # noqa: BLE001
            continue
        if old != new:
            setv(batch, path, new)
            changed += 1
    return changed


def stage_verify(batch):
    errors, warnings = S.validate(batch, observations=[])
    md = S.render_md(batch)
    try:
        import check_doc as cd
        rep = cd.check(batch, md)
        doc_fails = [f"{r['tag']}: {r['detail']}" for r in rep.fails()]
        doc_look = [f"{r['tag']}: {r['detail']}" for r in rep.rows if not r["ok"] and r["warn"]]
    except Exception as exc:                                       # noqa: BLE001
        doc_fails, doc_look = [f"doccheck 起不来：{exc!r}"], []
    return errors, warnings, md, doc_fails, doc_look


# ---------------------------------------------------------------- main
def main(argv):
    ap = argparse.ArgumentParser()
    ap.add_argument("--batch", default=str(PROJ / "spec/smoke/batch_noleak_flash"))
    ap.add_argument("--tag", default="", help="默认自动找目录里唯一的 *_batch.json")
    ap.add_argument("--reuse-judges", default="", help="复用已有评委报告的目录")
    ap.add_argument("--judge-model", default="", help="覆盖评委模型（调试用；会让每位都是同一个模型）")
    ap.add_argument("--judges", default="",
                    help="评委名单，逗号分隔。别名：flash / astra / gemini31 / argon；"
                         "也可 名字=完整模型名。例：--judges flash（一位，最便宜）")
    ap.add_argument("--fix-model", default="deepseek-v4-flash")
    ap.add_argument("--max-tokens", type=int, default=32000)
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args(argv[1:])

    bdir = Path(a.batch).resolve()
    cands = sorted(p for p in bdir.glob("*_batch.json"))
    if a.tag:
        cands = [p for p in cands if p.name.startswith(a.tag)]
    if len(cands) != 1:
        raise SystemExit(f"{bdir} 里找到 {len(cands)} 个候选 *_batch.json："
                         f"{[c.name for c in cands]} —— 用 --tag 指定")
    jf = cands[0]
    tag = jf.name[:-len("_batch.json")]
    mf = bdir / f"{tag}_batch_rendered.md"
    if not mf.exists():
        raise SystemExit(f"缺少渲染稿 {mf}")

    stamp = time.strftime("%Y%m%d_%H%M%S")
    outdir = bdir / "_evalfix" / stamp
    outdir.mkdir(parents=True, exist_ok=True)
    shutil.copy(jf, outdir / f"{tag}_batch.before.json")
    shutil.copy(mf, outdir / f"{tag}_batch_rendered.before.md")
    log(f"▶ {tag} · 产物目录 {outdir}")
    t0 = time.time()

    batch = json.loads(jf.read_text(encoding="utf-8"))
    mat = mf.read_text(encoding="utf-8")

    global JUDGES
    if a.judges:
        JUDGES = parse_judges(a.judges)
    if a.judge_model:                  # 旧参数：把每一位都换成同一个模型（会变成 N 份同模型）
        JUDGES = [(t, a.judge_model) for t, _ in JUDGES]
        if len(JUDGES) > 1:
            log("⚠️  --judge-model 让同一个人当了几位评委；只想一位请用 --judges flash")
    need_requesty = any(JUDGE_ROUTER.get(t) != "profile" for t, _ in JUDGES)
    key = requesty_key() if need_requesty else ""
    log(f"[0 启动] 评委 {len(JUDGES)} 位：" +
        " / ".join(f"{t}={m}" for t, m in JUDGES))

    if a.dry_run and not a.reuse_judges:
        reports, c1 = {t: "" for t, _ in JUDGES}, 0.0
        log("[1 评委] dry-run：不调用")
    else:
        reports, c1 = stage_judge(mat, outdir, key, a.reuse_judges or None, a.max_tokens)
    items, c2, hits, dups, refs = stage_merge(reports, batch, outdir, key, a.fix_model, a.dry_run)
    if a.dry_run:
        log("（--dry-run：到此为止，未调用任何 API）")
        return 0
    items = stage_expand(items, batch, hits, dups, refs, outdir)
    fixes, c3, tin, tout = stage_fix(items, batch, outdir, key, a.fix_model)
    changed = stage_apply(batch, fixes)
    errors, warnings, md, doc_fails, doc_look = stage_verify(batch)

    passed = not errors and not doc_fails
    if passed:
        jf.write_text(json.dumps(batch, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        mf.write_text(md + "\n", encoding="utf-8")
        (outdir / "run.json").write_text(json.dumps({
            "tag": tag, "stamp": stamp, "verdict": "PASS",
            "judged": [t for t, _ in JUDGES], "fields": len(items),
            "derived_siblings": sum(1 for it in items if it.get("derived_from")),
            "changed": changed, "doccheck_fail": doc_fails, "doccheck_look": doc_look,
            "warnings": warnings, "cost_usd": round(c1 + c2 + c3, 6),
            "tokens_in": tin, "tokens_out": tout,
            "secs": round(time.time() - t0),
        }, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")

    log("")
    log(f"■ 改 {changed}/{len(fixes)} 个字段 · validator error {len(errors)} · "
        f"doccheck fail {len(doc_fails)}")
    for e in errors[:10]:
        log(f"    ✗ {e}")
    for f in doc_fails[:10]:
        log(f"    ✗ {f}")
    log(f"■ 花费 ${c1 + c2 + c3:.4f} · 耗时 {time.time()-t0:.0f}s · 结论 "
        f"{'PASS ✅' if passed else 'FAIL ❌（未覆盖原文件）'}")
    return 0 if passed else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
