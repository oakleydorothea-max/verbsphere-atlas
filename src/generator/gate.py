#!/usr/bin/env python3
"""VerbSphere Atlas — 闸门 (gate) v0.1

职责：回答一个问题 —— **这个拼写在生成层要生成几棵树？**

规范依据
--------
- `spec/DIRECTION-v1.1.md` §9.5（同形异源处理 MVP：默认拆分、下游合并、隔离、允许失败）
- `notes/2026-09-25_pipeline-decisions.md`（管线：0 探针 → 1 闸门 → 2 盲追根 → 3 根验证 → 4 跑全文 → 5 评估层）
- 2026-09-28 项目负责人 拍板：闸门 = 生成的前置动作，**不能后置**；
  本版按拍板做 **纯 LLM 最小版**（词典证据路径后置）。

设计（纯 LLM 最小版）
--------------------
- 信号 = **共时义项枚举** + **共时「语义桥可桥接性」(synchronic bridgeability)**
- ⚠️ **零词源承诺**：闸门绝不问、也绝不答「这个词从哪来」；
  闸门产出的任何内容都不得携带词源信息（生成层必须盲追 root 假设）。
- 反幻觉三杠杆的落地：
  ① 隔离 —— 拿到每个 sense 之后，生成层**一次只见一个 sense**（由 run_pipeline 保证）
  ② 允许失败 —— 模型可以答 `uncertain`，有合法出口
  ③ 默认合并、只拆真同形异源 —— 不确定时合成一篇
   ⚠️ 2026-11-13 v0.2 **反转了 v0.1**：v0.1 写的是「不确定就拆（误拆廉价可逆）」，
   实测反了 —— 误拆的代价是多一倍钱 + 一篇讲的是别的词。见 notes/2026-11-13_闸门v02.md。
   判据同时由「普通说话人怎么觉得」(v0.2) 换成「词典会怎么印」(v0.3)，她 2026-11-13 晚驳回 v0.2。

决策规则（确定性代码，不是模型说几句就算）
----------------------------------------
| 情况 | 结果 |
|---|---|
| 模型 decision = split **且** 桥接 = none | split（同形异源，按 entries 篇数拆） |
| 其余全部（single / uncertain / weak / 缺字段 / 0 条） | single（合成一篇） |
| 判断自相矛盾或含糊 | 仍 single，但 quarantine=True 标记复核 |

用法
----
    python gate.py --word light --pos "noun/adjective"
    python gate.py --word bat --pos noun
    python gate.py --self-test          # 只测决策规则，不调 API、不花钱
    python gate.py --word light --fixture fixtures/light_gate_llm.json   # 用现成 LLM 输出重放

输出：`spec/smoke/<word>_gate.json`
"""
import argparse
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

GENERATOR_DIR = Path(__file__).resolve().parent
PROJECT_DIR = GENERATOR_DIR.parent.parent
SPEC_DIR = PROJECT_DIR / "spec"
SMOKE_DIR = SPEC_DIR / "smoke"

GATE_VERSION = "0.3"
MAX_ENTRIES = 4

# 最近一次闸门调用的输入输出（2026-11-03 加，全流程可视化用；调用方可选读取）
LAST_IO: dict = {}

# ---------------------------------------------------------------- LLM 指令
# 注意：全英文（与 GENERATION-PROMPT 同风格）。核心两句：零词源 + 偏向拆分。
GATE_SYSTEM = """You are a descriptive lexicographer working on **present-day English only**.

This is a purely SYNCHRONIC task. Do not use, mention, or reason from etymology, word origins,
language history, cognates, or donor languages. If you notice yourself thinking about where a word
came from, stop: that is out of scope here, and the answer must come from present-day meaning alone.

Spelling under test: "{word}"
Part-of-speech hint from the caller (may be empty = "unspecified"; you are the authority here): {pos}

TASK
1. Decide how many distinct lexical entries (dictionary headwords) this spelling covers in
   present-day English. **The expected answer is ONE entry.** Two is already unusual;
   three or more needs meanings that are genuinely unrelated.
   - One word with several related senses -> list ONE entry.
   - Split ONLY when you can state two meanings that an ordinary speaker, hearing them side
     by side, would call **different words that happen to look the same**.
   - At most {max_entries} entries.

THE TEST YOU MUST USE (lexicographic, not folk intuition)
The question is the standard one a historical dictionary answers: **would this be printed as
two headwords because the senses descend from different etyma (homographs), or as ONE headword
with numbered senses (polysemy)?**
   - Same etymon, extended or figurative or technical sense -> ONE entry. This covers
     zero-derivation ("to spirit", "to light a candle"), phrasal verbs built on the same word
     ("spirit away"), and idioms ("a window of opportunity").
   - Different etyma that happened to converge in spelling and sound -> SEPARATE entries
     (e.g. "cleave" split vs adhere; "light" brightness vs not-heavy).
   - You may use your own knowledge of word origins to answer THIS question. That knowledge is
     only a signal for counting headwords: it must not appear in the article text itself
     (no donor languages, no dates, no reconstructed forms there).
   - If you cannot tell whether the origins are shared -> ONE entry, and say so in "reason".
   - Proper names, brand names, abbreviations are not lexical entries here.
2. For each entry give: "label" (short disambiguating tag, e.g. "light (illumination)"),
   "pos" (the part of speech of THIS entry, in your own judgement — e.g. "noun", "verb",
   "adjective"; use a slash only if one entry genuinely spans two), "gloss" (one line,
   present-day meaning), "example" (a short example phrase).
3. Judge "bridgeability": could the listed entries be connected by a plausible PRESENT-DAY
   semantic link? One of:
   - "strong"  -> clearly the same word; the senses are ordinary polysemy
   - "weak"    -> a link exists but it is stretched or only historically motivated
   - "none"    -> no plausible present-day link; these look like homonyms
4. Give "decision": "single" | "split" | "uncertain".

RULES
- No etymology, no history, no donor languages anywhere in your output.
- When genuinely unsure, prefer ONE entry. Do NOT split "to be safe": every extra entry costs a
  whole extra article, and that article is about a word the reader did not ask about.
  A wrong merge can be repaired later; a wrong split silently invents a second word.
- If you do split, "bridgeability" must be "none" — a link you can state means ONE entry.
- Do not claim dictionary authority: state what you judge, not what "the dictionary says".

Return ONLY a JSON object, exactly this shape:
{{
  "word": "{word}",
  "entries": [{{"label": "...", "pos": "...", "gloss": "...", "example": "..."}}],
  "bridgeability": "strong" | "weak" | "none",
  "decision": "single" | "split" | "uncertain",
  "rationale": "one or two sentences, present-day meaning only"
}}
"""


def _load_llm_helpers():
    """复用 smoke_v03 的 profile 读取 + API 调用，保证两条线用同一套凭据/配置。"""
    sys.path.insert(0, str(GENERATOR_DIR))
    import smoke_v03 as sm  # noqa: E402
    return sm


def call_gate_llm(word: str, pos: str, max_tokens: int = 8000, retries: int = 1,
                  model: str | None = None):
    """闸门调用。thinking 默认开着，reasoning token 会把预算吃光导致正文为空 ——
    所以：预算给足 + 空正文自动加倍重试 + 失败时把 usage 一并报出来（2026-10-06 修）。
    v0.2（2026-11-13）：temperature 固定 0 —— 这是分类判断，不该有随机性；另开 --model 便于低价模型对比。"""
    sm = _load_llm_helpers()
    if model:
        sm.MODEL_OVERRIDE = model
    api_key, meta = sm.load_profile()
    meta = dict(meta)
    meta["temperature"] = 0.0
    system = GATE_SYSTEM.format(word=word, pos=pos, max_entries=MAX_ENTRIES)
    user = (f'Enumerate the present-day lexical entries for "{word}" ({pos}). '
            f'Return only the JSON object.')
    budget, last = max_tokens, None
    for attempt in range(retries + 1):
        content, usage = sm.call_llm(api_key, meta, system, user, max_tokens=budget)
        # 旁路留档（2026-11-03，全流程可视化用）：不改签名、不改返回，
        # 只把「发出去的 prompt + 原始回答」挂到模块级 LAST_IO 上，调用方可选读。
        try:
            LAST_IO.clear()
            LAST_IO.update({"system": system, "user": user, "response": content,
                            "usage": usage, "model": meta.get("model_id"),
                            "attempt": attempt + 1})
        except Exception:  # noqa: BLE001
            pass
        try:
            return sm.extract_json(content), usage, meta
        except Exception as exc:  # noqa: BLE001
            last = (content, usage, exc)
            rt = usage.get("completion_tokens_details", {}).get("reasoning_tokens")
            print(f"    ⚠️  闸门第 {attempt + 1} 次返回无法解析为 JSON"
                  f"（completion={usage.get('completion_tokens')}，reasoning={rt}）"
                  f"{' → 预算加倍重试' if attempt < retries else ' → 放弃'}")
            budget *= 2
    content, usage, exc = last
    rt = usage.get("completion_tokens_details", {}).get("reasoning_tokens")
    raise RuntimeError(
        f"闸门调用失败：正文空/非 JSON（completion={usage.get('completion_tokens')}，reasoning={rt}）；"
        f"原始内容前 200 字：{content[:200]!r}") from exc


# ---------------------------------------------------------------- 决策规则
def decide(raw: dict, word: str, pos: str) -> dict:
    """把 LLM 的共时判断 + 固定规则，压成「生成几棵树」的决定。纯函数，可离线测。"""
    entries = raw.get("entries") or []
    bridge = (raw.get("bridgeability") or "").strip().lower()
    decision = (raw.get("decision") or "").strip().lower()
    rationale = (raw.get("rationale") or "").strip()

    # 清洗 + 编号（每个 sense 一份 JSON 时用 sense_id / parent_word 关联父词）
    clean = []
    for i, e in enumerate(entries[:MAX_ENTRIES], start=1):
        if not isinstance(e, dict):
            continue
        clean.append({
            "sense_id": f"{word}_{i}",
            "parent_word": word,
            "label": (e.get("label") or f"sense {i}").strip(),
            # 词性由闸门判定，不由调用方预填（2026-10-06 项目负责人 指出：预填词性是替测试做决定）
            "pos": (e.get("pos") or "").strip(),
            "gloss": (e.get("gloss") or "").strip(),
            "example": (e.get("example") or "").strip(),
        })

    notes = []
    if not clean:
        # 模型什么都没给：不猜，按「不确定 → 默认拆分」处理成 1 条的保守态
        notes.append("模型未返回可用条目 → 按 1 条处理，但标记 quarantine 供人工复核")
        clean = [{"sense_id": f"{word}_1", "parent_word": word, "label": word,
                  "pos": pos, "gloss": "", "example": ""}]
        quarantine = True
        final = "single"
        bridge = bridge or "unknown"
    elif len(clean) == 1:
        final, quarantine = "single", False
    elif decision == "split" and bridge == "none":
        final, quarantine = "split", False
    elif decision == "split":
        final, quarantine = "single", True
        notes.append(f"模型要拆分，但 bridgeability={bridge or 'missing'}（它自己也能说出一条联系）"
                     f" → 按 v0.2 规则合并成 1 棵树")
    elif decision == "single":
        final = "single"
        quarantine = (bridge == "none")
        notes.append("模型判为一词多义 → 合并为一棵树"
                     + ("（但它同时说无桥接，自相矛盾 → 标 quarantine 供复核）" if quarantine else ""))
    else:
        final = "single"
        quarantine = True
        notes.append(f"非明确判断（decision={decision or 'missing'}, bridgeability={bridge or 'missing'}）"
                     f" → 默认 1 棵树 + quarantine（v0.2：不确定时不拆）")

    return {
        "word": word,
        "pos": pos,
        "gate_version": GATE_VERSION,
        "checked_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "signal": "pure-llm-synchronic (dictionary path deferred, per 2026-09-28)",
        "decision": final,
        "n": len(clean) if final == "split" else 1,
        "quarantine": quarantine,
        "bridgeability": bridge or "unknown",
        "llm_decision": decision or "missing",
        "rationale": rationale,
        "notes": notes,
        "entries": clean,
    }


# ---------------------------------------------------------------- 输出 / 自检
def print_summary(g: dict):
    icon = {"split": "✂️  拆分", "single": "🌳 单树"}[g["decision"]]
    print(f"\n=== 闸门结果：{g['word']} ({g['pos']}) ===")
    print(f"决定：{icon} → 要生成 {g['n']} 棵树")
    print(f"信号：{g['signal']}")
    print(f"桥接性：{g['bridgeability']} | 模型判断：{g['llm_decision']}"
          f" | quarantine（隔离待复核）：{'是' if g['quarantine'] else '否'}")
    for e in g["entries"]:
        print(f"  - {e['sense_id']}: {e['label']}｜词性：{e.get('pos') or '（闸门未给出）'}"
              f" — {e['gloss']}")
    if g.get("rationale"):
        print(f"理由：{g['rationale']}")
    for n in g.get("notes", []):
        print(f"  ⚠️  {n}")


SELF_TEST_CASES = [
    # (说明, 原始 LLM 输出, 期望 decision, 期望 n, 期望 quarantine)
    ("一条含义 → 单树",
     {"entries": [{"label": "beef (meat)", "pos": "noun", "gloss": "meat of a cow"}],
      "bridgeability": "strong", "decision": "single"},
     "single", 1, False),
    ("干净拆分（bat）",
     {"entries": [{"label": "bat (animal)", "pos": "noun"}, {"label": "bat (club)", "pos": "noun"}],
      "bridgeability": "none", "decision": "split"},
     "split", 2, False),
    ("模型说不确定 → 合并为 1 棵 + quarantine（v0.2 反向：不确定时不拆）",
     {"entries": [{"label": "cleave (split)", "pos": "verb"}, {"label": "cleave (adhere)", "pos": "verb"}],
      "bridgeability": "weak", "decision": "uncertain"},
     "single", 1, True),
    ("模型说合并但无法桥接 → 仍按模型合并，但标 quarantine 待复核",
     {"entries": [{"label": "bank (riverside)", "pos": "noun"}, {"label": "bank (institution)", "pos": "noun"}],
      "bridgeability": "none", "decision": "single"},
     "single", 1, True),
    ("一词多义 → 单树",
     {"entries": [{"label": "head (body part)", "pos": "noun"}, {"label": "head (leader)", "pos": "noun"}],
      "bridgeability": "strong", "decision": "single"},
     "single", 1, False),
    ("跨词性同形异源（light）→ 拆，且词性随条目走",
     {"entries": [{"label": "light (illumination)", "pos": "noun"},
                  {"label": "light (not heavy)", "pos": "adjective"}],
      "bridgeability": "none", "decision": "split"},
     "split", 2, False),
    ("spirit 那种情况（含短语动词 / 名词转动词）→ 1 棵（v0.2 新增）",
     {"entries": [{"label": "spirit (soul)", "pos": "noun"},
                  {"label": "spirit (alcohol)", "pos": "noun"},
                  {"label": "spirit (carry secretly)", "pos": "verb"}],
      "bridgeability": "weak", "decision": "split"},
     "single", 1, True),
]


def self_test() -> int:
    print("闸门决策规则自检（不调 API，不花钱）")
    bad = 0
    for desc, raw, want_d, want_n, want_q in SELF_TEST_CASES:
        g = decide(raw, "testword", "noun")
        ok = (g["decision"], g["n"], g["quarantine"]) == (want_d, want_n, want_q)
        print(f"  {'✅' if ok else '❌'} {desc} → {g['decision']} n={g['n']} "
              f"quarantine={g['quarantine']}（期望 {want_d} n={want_n} quarantine={want_q}）")
        bad += 0 if ok else 1

    # 词性随条目走（不再由调用方预填）
    g = decide(SELF_TEST_CASES[5][1], "light", "")
    poss = [e["pos"] for e in g["entries"]]
    ok = g["decision"] == "split" and poss == ["noun", "adjective"]
    print(f"  {'✅' if ok else '❌'} 每个条目的词性由闸门给出 → {poss}")
    bad += 0 if ok else 1

    print(f"\n{'✅ 全部通过' if not bad else f'❌ {bad} 项失败'}")
    return bad


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--word")
    ap.add_argument("--pos", default="",
                    help="[可选] 词性提示；默认留空 = 由闸门自行判定（词性本就该是闸门的产物）")
    ap.add_argument("--max-tokens", type=int, default=8000)
    ap.add_argument("--model", default=None, help="模型覆盖（默认用 profile 里的模型）")
    ap.add_argument("--fixture", help="用现成的 LLM 输出 JSON 重放决策（不调 API）")
    ap.add_argument("--self-test", action="store_true", help="只测决策规则，不调 API")
    ap.add_argument("--outdir", default=str(SMOKE_DIR))
    args = ap.parse_args()

    if args.self_test:
        sys.exit(1 if self_test() else 0)

    if not args.word:
        ap.error("要么给 --word，要么用 --self-test")

    if args.fixture:
        raw = json.loads(Path(args.fixture).read_text(encoding="utf-8"))
        usage, meta = {}, {"model_id": "fixture"}
    else:
        raw, usage, meta = call_gate_llm(args.word, args.pos, args.max_tokens, model=args.model)

    g = decide(raw, args.word, args.pos)
    g["llm_raw"] = raw
    g["llm_usage"] = usage
    g["model"] = meta.get("model_id")

    out = Path(args.outdir)
    out.mkdir(parents=True, exist_ok=True)
    path = out / f"{args.word}_gate.json"
    path.write_text(json.dumps(g, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    print_summary(g)
    if usage:
        print(f"token：prompt={usage.get('prompt_tokens', 0)} "
              f"completion={usage.get('completion_tokens', 0)}")
    print(f"\n闸门文件：{path}")


if __name__ == "__main__":
    main()
