#!/usr/bin/env python3
"""VerbSphere Atlas — 分批生成总脚本（batch pipeline orchestrator）v0.1

这是管线里缺的那只「总脚本」。它把三个环节串起来：

    闸门 (gate.py)  →  六步分批生成 (freeze + inject)  →  校验 + 渲染 (smoke_v03.py)

规范依据
--------
- `spec/STRUCTURE-CONTRACT-v0.3.md` §5「批次生成顺序（freeze + inject）」= 六步表
- `spec/DIRECTION-v1.1.md` §9.5 = 闸门（同形异源）MVP
- `notes/2026-09-25_pipeline-decisions.md` = 五步管线
- 2026-09-28 项目负责人 拍板：先做生成层；**闸门保留**；评估层 / 根验证后置

五步管线 ↔ 本脚本的映射（明确写出来，免得日后又说不清）
------------------------------------------------------
| 管线 | 本脚本里是什么 |
|---|---|
| 0 探针 / 1 闸门 | `gate.py`（纯 LLM 最小版），产出每棵树一个 sense_id |
| 2 盲追根 | 本脚本 **步1 + 步2**（网络 + root 假设，先网络后根，同一次分批链里完成）|
| 3 根验证 | ⏸ 后置（09-28），本脚本不做 |
| 4 跑全文 | 本脚本 步3–步6（语义轨迹 / 条件段 / 假设 / 结论+摘要）|
| 5 评估层 | ⏸ 后置，本脚本不做 |

⚠️ 生成层零来源（铁律）：闸门只交出一条**共时** gloss 帮模型锁定是哪个 sense，
**绝不交任何词源信息**；每棵树在各自上下文里盲追 root 假设。

用法
----
    # 不发钱：只组装 prompt、查凭据、打印长度
    python run_pipeline.py --words light --dry-run
    # 只跑闸门（闸门同时负责判定词性，见下）
    python run_pipeline.py --words light,bank,cleave --gate-only
    # 真正生成（花 项目负责人 的 DeepSeek key）
    python run_pipeline.py --words actually --max-tokens 48000
    # 断点续跑（已存在的步文件直接读回，不重复花钱）
    python run_pipeline.py --words actually --resume

词性从哪来（2026-10-06 修正）
----
    不由调用方预填。词性是**闸门的产物**：闸门枚举义项时顺带给出每个条目的词性，
    生成层用该条目的词性。`--pos` / `--pos-map` 只是**显式覆盖**，留给人工实验用
    （预填词性等于替测试做决定，会污染「跨词性同形异源」这类边界用例）。

产物
----
    spec/smoke/batch/<word>[_<sense>]_batch.json          合并且通过校验的完整 JSON
    spec/smoke/batch/<word>[_<sense>]_batch_rendered.md   渲染出的可读文章
    spec/smoke/batch/steps/<word>[_<sense>]_step<k>.json  每一步的冻结快照
    spec/smoke/batch/run_report_<ts>.json                 每次调用的 token / 耗时 / 漂移记录
"""
import argparse
import json
import re
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

SRC_DIR = Path(__file__).resolve().parent
GENERATOR_DIR = SRC_DIR / "generator"
PROJECT_DIR = SRC_DIR.parent
SPEC_DIR = PROJECT_DIR / "spec"
SMOKE_DIR = SPEC_DIR / "smoke"
BATCH_DIR = SMOKE_DIR / "batch"
STEPS_DIR = BATCH_DIR / "steps"

sys.path.insert(0, str(GENERATOR_DIR))
sys.path.insert(0, str(SRC_DIR))
import gate as gate_mod  # noqa: E402
import smoke_v03 as sm  # noqa: E402
from repair import bridge as bridge_mod  # noqa: E402  接骨（2026-11-14 进流水线）

# --------------------------------------------------------------- 六步表（contract §5）
STEPS = [
    {
        "k": 1,
        "fields": ["network"],
        "note": ("Produce the formal network first: `nodes`, `edge_types_used`, `edges`, "
                 "`proposed_new_edge_types`. This is the skeleton; every later batch must obey it. "
                 "Every attested form gets a node (E2). Every edge carries id/source/target/type/"
                 "mechanism/interpretation, with mechanism naming a sound law or typological tendency."),
    },
    {
        "k": 2,
        "fields": ["object_of_reconstruction", "evidence_scope_certainty", "reconstruction"],
        "note": ("Frame and chain, plus the backbone root. Narration must use exactly the frozen "
                 "nodes and edges — introduce nothing new. `reconstruction.root.falsification` is "
                 "REQUIRED when `root.present` is true: state the condition only (evidence type + "
                 "source + form), never a status and never any confidence. Every `chain[].from` must "
                 "be non-empty (write 'uncertain origin' rather than an empty string)."),
    },
    {
        "k": 3,
        "fields": ["semantic_trajectory"],
        "note": ("Semantic trajectory (E1). **One stage, one job**: if the label or the prose needs "
                 "'or'/'and' to say what a stage does (e.g. 'correction or contradiction'), that is two "
                 "stages compressed into one — split them. **Do not merge**: adjacent senses that each "
                 "have independent attestation each take a stage; if you merge, state why the record "
                 "cannot separate them. **Every stage you split out must still be independently "
                 "attestable** — never manufacture a stage out of a reconstructed form chain "
                 "(*PIE → *PGmc → …). Self-test: put the merged-away stage back — does it stand? Then "
                 "you should not have merged. Then apply the presence/absence TEST for "
                 "`sentence_function` (write / na / weakened); when status is `write`, the prose must "
                 "answer all FOUR sub-functions under labelled headings (mitigation/face, "
                 "self-repair/postposed, negation/interrogation, turn-initial position) — say 'no "
                 "instance' rather than omitting one."),
    },
    {
        "k": 4,
        "fields": ["cross_disciplinary", "borrowing_transmission", "phonology_orthography",
                   "collateral_family"],
        "note": ("Cross-disciplinary stations (E3). This section is **not skippable by silence**: "
                 "enumerate every mediating tradition through which the concept passed and give "
                 "`stations`: `[{language, term, gloss, event}]` — the actual lexical form in that "
                 "language and what happened to it there. A station without a form is not a station. "
                 "If the word really did not pass through a specialised register, write `present:false` "
                 "with a **bounded negative**: name the traditions you checked, what the form would "
                 "have looked like in each, and why the transmission did not occur. "
                 "Borrowing/transmission (E4), phonology (E5), collateral family: decide each by its "
                 "trigger and do not force content; a section that does not fire is still present as "
                 "`{\"present\": false, \"reason\": \"...\"}`. When a section DOES fire, its "
                 "exhaustiveness rule applies in full — concretely, every register you name must come "
                 "with at least one actual collocation or lexeme from that register."),
    },
    {
        "k": 5,
        "fields": ["hypotheses", "rejected_hypotheses"],
        "note": ("Hypotheses derived from the frozen network (zero is a legitimate answer; do not "
                 "manufacture a quota). Each needs `prediction`, `falsified_by`, and "
                 "`derivation_from_network` with ids that resolve to frozen nodes/edges. "
                 "`rejected_hypotheses` = competing hypotheses whose falsification condition is "
                 "already met — never reject without evidence."),
    },
    {
        "k": 6,
        "fields": ["conclusion", "abstract"],
        "note": ("Write the conclusion and, last of all, the abstract (it is rendered at the top, "
                 "but written now, once everything else is frozen)."),
    },
]

BATCH_HEADER = """
## BATCH MODE — STEP {k} of 6 (frozen-injection protocol)

This article is produced in six batches. Each batch is FROZEN as soon as it is produced, and the
frozen batches are injected into the later batches as ground truth. You may not modify, contradict,
or re-open anything that is already frozen.

In THIS batch, produce ONLY these top-level fields:

{fields}

Return ONLY a JSON object containing exactly those keys — nothing else, and do not restate the
frozen fields.

STEP-SPECIFIC INSTRUCTION
{note}
"""

SENSE_BLOCK = """
## SENSE DISAMBIGUATION (supplied by the gate — synchronic only)

The spelling "{word}" ({pos}) is being treated as {n} separate lexical entries, because its senses
cannot be plausibly linked in present-day English. This run covers ONE of them:

  sense_id: {sense_id}
  label:    {label}
  pos:      {entry_pos}
  gloss:    {gloss}
  example:  {example}

Write the article for THIS sense only. Do not describe, mention, or merge the other senses of the
spelling; ignore them entirely. The gloss above is a present-day, synchronic gloss supplied by the
caller. No etymological information whatsoever has been supplied to you, and none may be assumed —
trace the root yourself.

"""

# 词性不由调用方预填（2026-10-06 项目负责人 指出）：闸门负责判定每个条目的词性。
# 这两个只是「显式覆盖」，默认留空 = 让闸门说话。
POS_DEFAULT: dict = {}


def prompt_path(which: str) -> Path:
    if which == "e3sharp":
        return SPEC_DIR / "GENERATION-PROMPT-v0.3-E3SHARP.md"
    if which == "v0.4spec":
        return SPEC_DIR / "GENERATION-PROMPT-v0.4-SPEC.md"
    if which == "gaps":
        return SPEC_DIR / "GENERATION-PROMPT-v0.5-GAPS.md"
    if which == "noleak":
        return SPEC_DIR / "GENERATION-PROMPT-v0.6-NOLEAK.md"
    return SPEC_DIR / "GENERATION-PROMPT-v0.3.md"


def build_system(prompt_text: str, word: str, pos: str, entry: dict, n_entries: int, step: dict):
    system = prompt_text.replace("{word}", word).replace("{pos}", pos)
    if n_entries > 1 and entry:
        system += SENSE_BLOCK.format(
            word=word, pos=pos, n=n_entries,
            sense_id=entry["sense_id"], label=entry["label"],
            entry_pos=entry.get("pos") or pos,
            gloss=entry["gloss"] or "(not supplied)", example=entry["example"] or "(not supplied)",
        )
    system += BATCH_HEADER.format(
        k=step["k"],
        fields="\n".join(f"- `{f}`" for f in step["fields"]),
        note=step["note"],
    )
    return system


def build_user(word: str, pos: str, step: dict, frozen: dict):
    if not frozen:
        return (f'Word: "{word}" ({pos})\n'
                f'Produce batch {step["k"]} of 6: {", ".join(step["fields"])}. '
                f'Return only those keys as a JSON object.')
    return (
        f'Word: "{word}" ({pos})\n\n'
        f"FROZEN GROUND TRUTH — batches 1..{step['k'] - 1} (do not modify, do not restate):\n"
        f"```json\n{json.dumps(frozen, ensure_ascii=False, indent=2)}\n```\n\n"
        f'Now produce batch {step["k"]} of 6: {", ".join(step["fields"])}. '
        f"Return only those keys as a JSON object. If you believe a frozen item is wrong, do NOT "
        f"change it — record the doubt inside the fields you are producing now."
    )


def detect_drift(frozen: dict, resp: dict) -> list:
    """漂移检测：模型在后续步里重述并改动了冻结字段吗？（合同 §6 想要的那个漂移率）"""
    drift = []
    for k, v in frozen.items():
        if k in resp and resp[k] != v:
            drift.append(k)
    return drift


def save_trace(tag: str, step: dict, attempt: int, system: str, user: str,
               content: str, usage: dict, meta: dict, elapsed: float) -> None:
    """把「实际发出去的 prompt + 模型原始回答」落盘，供全流程可视化逐站展示。

    只新增文件，不改任何既有产物；写失败也不许影响生成（try 包住）。
    """
    try:
        trace_dir = BATCH_DIR / "trace"
        trace_dir.mkdir(parents=True, exist_ok=True)
        rec = {
            "tag": tag,
            "kind": "step",
            "k": step["k"],
            "fields": step["fields"],
            "note": step.get("note", ""),
            "attempt": attempt,
            "model": meta.get("model_id"),
            "system": system,
            "user": user,
            "system_chars": len(system),
            "user_chars": len(user),
            "response": content,
            "response_chars": len(content or ""),
            "usage": usage,
            "elapsed_sec": round(elapsed, 1),
            "at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        }
        out = trace_dir / f"{tag}_step{step['k']}.json"
        if out.exists():   # 重试过就留档，别覆盖掉上一次的回答
            out = trace_dir / f"{tag}_step{step['k']}_try{attempt}.json"
        out.write_text(json.dumps(rec, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    except Exception as e:  # noqa: BLE001
        print(f"    ⚠️  trace 落盘失败（不影响生成）：{e}")


def call_step(system: str, user: str, max_tokens: int, retries: int = 1):
    """返回 (parsed, content, usage, meta, elapsed)。

    📌 2026-11-03 起把**原始正文 content 一并返回**（以前 discard 掉了），
    只为了让「全流程可视化」能显示模型到底回了什么；解析逻辑一字未改。
    """
    api_key, meta = sm.load_profile()
    last_err = None
    for attempt in range(retries + 1):
        t0 = time.time()
        try:
            # call_llm 也放进 try：空对象/空正文守卫（bug 1）会在此抛错，
            # 与 JSON 解析失败一样触发重试，而不是一路冒泡崩掉整批。
            content, usage = sm.call_llm(api_key, meta, system, user, max_tokens=max_tokens)
            return sm.extract_json(content), content, usage, meta, time.time() - t0
        except Exception as e:
            last_err = e
            print(f"    ⚠️  步生成失败（第 {attempt + 1} 次）：{e}")
    raise RuntimeError(f"步生成连续失败：{last_err}")


def generate_entry(word: str, pos: str, entry: dict, n_entries: int, prompt_text: str,
                   args, report: list, tag: str) -> dict:
    """一棵树：步1→步6，逐步冻结注入，最后合并。"""
    frozen, per_step = {}, {}
    step_range = args.steps or [s["k"] for s in STEPS]
    for step in STEPS:
        if step["k"] not in step_range:
            continue
        part_file = STEPS_DIR / f"{tag}_step{step['k']}.json"

        if args.resume and part_file.exists():
            part = json.loads(part_file.read_text(encoding="utf-8"))
            print(f"  ↺ 步{step['k']}：读回已有快照（不花钱）")
        else:
            system = build_system(prompt_text, word, pos, entry, n_entries, step)
            user = build_user(word, pos, step, frozen)
            if args.dry_run:
                print(f"  · 步{step['k']}（dry-run）system={len(system)} 字符 "
                      f"user={len(user)} 字符 字段={step['fields']}")
                continue
            # 步级重试 + 缺字段兜底（2026-10-08 bug 1 修复）：空对象已由 call_llm/
            # extract_json 拦截并走 call_step 重试；这里再兜一层「模型返回了非空但漏字段」
            # 的情况。最多 2 次尝试，仍缺字段就中止本棵树——绝不再把半成品写盘继续跑，
            # 否则后续步失去冻结网络参照，模型瞎编节点，引爆一串悬空引用错误。
            part = None
            missing = []
            for attempt in range(2):
                print(f"  → 步{step['k']}：生成 {', '.join(step['fields'])} …"
                      + (f"（第 {attempt + 1} 次尝试）" if attempt else ""))
                part, content, usage, meta, elapsed = call_step(system, user, args.max_tokens)
                report.append({
                    "tag": tag, "step": step["k"], "fields": step["fields"],
                    "attempt": attempt + 1,
                    "prompt_tokens": usage.get("prompt_tokens", 0),
                    "completion_tokens": usage.get("completion_tokens", 0),
                    "elapsed_sec": round(elapsed, 1), "model": meta.get("model_id"),
                })
                # 全流程可视化用：把「实际发出去的 prompt」和「模型原始回答」落盘
                save_trace(tag, step, attempt + 1, system, user, content,
                           usage, meta, elapsed)
                missing = [f for f in step["fields"] if f not in part]
                if not missing:
                    print(f"    ✅ 完成 {elapsed:.0f}s  tokens: prompt={usage.get('prompt_tokens', 0)} "
                          f"completion={usage.get('completion_tokens', 0)}")
                    break
                print(f"    ⚠️  本步缺字段：{missing} → 重跑")
            if missing:
                raise RuntimeError(
                    f"步{step['k']} 重试 2 次仍缺字段 {missing} — 中止本棵树（不写半成品）")

        # 只认本步声明的字段；多出来的键不信任（可能是模型顺手重述了冻结内容）
        extra = [k for k in part if k not in step["fields"] and k != "$meta"]
        if extra:
            print(f"    ⚠️  模型多给了未声明的键：{extra} → 只取本步声明的字段")
        drift = detect_drift(frozen, part)
        if drift:
            print(f"    ⚠️  漂移：模型改动了冻结字段 {drift}（已忽略改动，保留冻结版）")
            report.append({"tag": tag, "step": step["k"], "drift_fields": drift})

        clean = {k: part[k] for k in step["fields"] if k in part}
        missing = [f for f in step["fields"] if f not in clean]
        if missing:
            raise RuntimeError(
                f"步{step['k']} 缺字段 {missing} — 中止本棵树（不写半成品）。"
                f"若这是 --resume 读回的旧快照，请先删除该步文件重新生成。")
        STEPS_DIR.mkdir(parents=True, exist_ok=True)
        part_file.write_text(json.dumps(clean, ensure_ascii=False, indent=2) + "\n",
                             encoding="utf-8")
        frozen.update(clean)
        per_step[step["k"]] = clean

    return frozen, per_step


def _steps_for_errors(errors):
    """把 validator 的 error 归到「哪一步该重跑」（2026-10-30，C2 用）。

    逐条打标签，不可归因的一律落到「全步重跑」——宁可多花钱，也不要拿一份
    明知报了 error 的稿子当产物。
    """
    field_step = {}
    for s in STEPS:
        for f in s["fields"]:
            field_step[f] = s["k"]
    # 顺序有意义：越具体的先判，「stage … not resolvable to a network node」属于步3，
    # 不该因为出现 network 二字就归到步1（那会白白全步重跑）。
    keys = [
        (3, r"stage|sentence_function|semantic_trajectory"),
        (5, r"hypothes|derivation_from_network|rejected"),
        (4, r"cross.disciplin|stations|E3 |E4 |E5 |borrowing|phonology|collateral"),
        (6, r"conclusion|abstract"),
        (2, r"reconstruction|chain|\.root|evidence_scope|object_of_reconstruction"),
        (1, r"network|edge|node"),
    ]
    hit = set()
    for e in errors:
        m = re.search(r"missing top-level field: (\S+)", e)
        if m and m.group(1) in field_step:
            hit.add(field_step[m.group(1)])
            continue
        for k, pat in keys:
            if re.search(pat, e, re.I):
                hit.add(k)
                break
        else:
            hit.add(0)          # 无法归因 → 全步重跑
    if 0 in hit or 1 in hit:
        # 步1 是骨架，它的产物被冻进了后续每一步的上下文 → 重跑步1 等于全部重来
        return {s["k"] for s in STEPS}
    return hit



def _root_steps(errors):
    """根因步 vs 连带步（2026-11-05，第 6 步用）。

    为什么单独算：把步1 的 network 砍断，会让「语义轨迹引用不到节点」之类**下游**的
    检查一起报错，逐条归因就成了「步 1,2,3,4,5,6 全要重跑」—— 说的没错，
    但对着这句人不知道该先修哪儿。

    结构化根因优先：只要报的是 E2c/E2d（图不连通/孤岛），根因就是步1（画骨架），
    其余报错先当连带。修完步1 再跑，多半就一起好了。
    """
    if any(e.startswith(("E2c", "E2d")) for e in errors):
        return [1]
    return sorted(_steps_for_errors(errors))

def _post_evalfix(tag: str, bdir: Path, report: list, reuse: str = "", judges: str = "") -> bool:
    """第 3 步：接上「模型评估」（src/evalfix/run.py）：评委挑错 → 汇总 → 改稿。

    跑完后 <tag>_batch.json / <tag>_batch_rendered.md 已被改写稿版本覆盖。
    失败**不阻断**后面的出网页 —— 改稿没成功时，网页就渲染未改稿的版本，
    这样一条命令至少还能看见东西。结论记进 report。
    judges 非空时转发 `--judges`（例：flash = 只用一个便宜模型）。
    """
    print(f"\n  ⚙️  模型评估（评委挑错 → 汇总 → 改稿 → 重渲染 → 校验）…")
    t0 = time.time()
    cmd = [sys.executable, str(SRC_DIR / "evalfix" / "run.py"),
           "--batch", str(bdir), "--tag", tag]
    if judges:
        cmd += ["--judges", judges]
    if reuse:
        cmd += ["--reuse-judges", reuse]
    rc = subprocess.run(cmd, cwd=str(PROJECT_DIR)).returncode
    secs = round(time.time() - t0)
    ok = rc == 0
    # 改稿这一步的 API 花费不经过 run_report → 记账器扫不到它。
    # 这里把 evalfix 自己记的金额读出来打印，免得「钱去哪了」说不清。
    cost_usd = None
    try:
        dirs = sorted((bdir / "_evalfix").glob("*/run.json"), key=lambda p: p.stat().st_mtime)
        if dirs:
            cost_usd = json.loads(dirs[-1].read_text(encoding="utf-8")).get("cost_usd")
    except Exception:                                  # noqa: BLE001
        pass
    if cost_usd is not None:
        print(f"  ⚙️  改稿花费 ${cost_usd:.4f} ≈ ¥{cost_usd * 6.671:.2f}"
              f"（来自 {dirs[-1].relative_to(bdir)}；记账器不扫这一步）")
    print(f"  ⚙️  评估改稿{'完成 ✅' if ok else '未通过/出错 ❌'}（{secs}s，exit={rc}）")
    report.append({"tag": tag, "stage": "evalfix", "status": "PASS" if ok else "FAIL",
                   "exit": rc, "secs": secs, "cost_usd": cost_usd})
    return ok


def _post_web(tag: str, bdir: Path, report: list, outdir: str = "") -> str:
    """第 3 步：接上第 2 步的展示层（src/display/paper.py），出一个单文件网页。"""
    dest = Path(outdir) if outdir else (bdir / "display")
    out = dest / f"{tag}_paper.html"
    print(f"\n  🖥  出网页：{out}")
    rc = subprocess.run(
        [sys.executable, str(SRC_DIR / "display" / "paper.py"),
         "--batch", str(bdir), "--tag", tag, "--out", str(out)],
        cwd=str(PROJECT_DIR),
    ).returncode
    ok = rc == 0 and out.exists()
    print(f"  🖥  网页{'已生成 ✅' if ok else '生成失败 ❌'}（exit={rc}）")
    report.append({"tag": tag, "stage": "web", "status": "PASS" if ok else "FAIL",
                   "exit": rc, "file": str(out) if ok else "",
                   "bytes": out.stat().st_size if ok else 0})
    return str(out) if ok else ""


def main():
    global BATCH_DIR, STEPS_DIR
    ap = argparse.ArgumentParser()
    ap.add_argument("--words", default="actually",
                    help="逗号分隔的单词表")
    ap.add_argument("--pos", default="", help="[可选覆盖] 给所有词统一指定词性提示；默认留空 = 由闸门判定")
    ap.add_argument("--pos-map", default="", help="[可选覆盖] 每词词性提示，如 actually=adverb；默认留空 = 由闸门判定")
    ap.add_argument("--prompt", choices=["v0.3", "e3sharp", "v0.4spec", "gaps", "noleak"], default="e3sharp",
                    help="默认 e3sharp（2026-10-06 项目负责人 拍板：E3SHARP 本就是为解决普通版缺陷而生，测试直接用 E3SHARP）")
    ap.add_argument("--gate-only", action="store_true", help="只跑闸门，不生成")
    ap.add_argument("--no-gate", action="store_true", help="跳过闸门，按单树生成")
    ap.add_argument("--steps", default="", help="只跑指定步，如 1,2")
    ap.add_argument("--sense", help="只生成某个 sense_id")
    ap.add_argument("--max-entries", type=int, default=4)
    ap.add_argument("--max-tokens", type=int, default=48000)
    ap.add_argument("--max-retries", type=int, default=2,
                    help="validator 报 error 时最多重跑几次（0 = 不重跑，退回旧行为）；"
                         "超过则整棵树标 FAIL、不写正式产物（2026-10-30 C2）")
    ap.add_argument("--resume", action="store_true", help="已有步快照直接读回，不重复花钱")
    ap.add_argument("--evalfix", action="store_true",
                    help="生成通过后接上「模型评估」（评委挑错 → 汇总 → 改稿，要花钱）")
    ap.add_argument("--judges", default="",
                    help="评委名单，逗号分隔（例：flash = 只用一个便宜模型）。"
                         "留空 = 默认三位（astra / gemini31 / argon）")
    ap.add_argument("--no-bridge", action="store_true",
                    help="关掉接骨（默认开着：validator 报错时先花几分钱接一次，再考虑重跑）")
    ap.add_argument("--no-bridge-check", action="store_true",
                    help="接骨时不叫第二个模型复查「接的线站不站得住」")
    ap.add_argument("--web", action="store_true",
                    help="生成通过后接上第 2 步的展示层，出一个单文件网页")
    ap.add_argument("--full", action="store_true", help="= --evalfix + --web，一条命令走到网页")
    ap.add_argument("--web-out", default="", help="网页输出目录；默认 <产物目录>/display")
    ap.add_argument("--reuse-judges", default="",
                    help="把已有评委报告目录传给评估改稿，不花评委的钱（调试／重跑用）")
    ap.add_argument("--dry-run", action="store_true", help="只组装 prompt，不调 API")
    ap.add_argument("--model", default="",
                    help="覆盖 profile 里的 model_id（如 deepseek-v4-flash）；留空 = 用 profile 原值。"
                         "不改 profile 文件本身，只覆盖本次运行。")
    ap.add_argument("--outdir", default="",
                    help="产物目录；默认 spec/smoke/batch。"
                         "⚠️ 换模型做对比时**务必另给一个目录**，否则会覆盖旧结果。")
    args = ap.parse_args()

    # 模型覆盖（2026-10-12）：写进 smoke_v03 的模块级开关，gate.py 也走同一条路径
    # （gate.py 内部调用 sm.load_profile），所以闸门与生成用同一个模型。
    sm.MODEL_OVERRIDE = (args.model or None)
    if sm.MODEL_OVERRIDE:
        print(f"⚠️  模型覆盖：{sm.MODEL_OVERRIDE}（profile 里的 model_id 本次忽略）")
    # 产物目录覆盖：只动 BATCH_DIR / STEPS_DIR；SMOKE_DIR 保持原样，
    # 这样闸门快照（<word>_gate.json）仍能读回既有结果，树集不变 → 变量只剩模型。
    if args.outdir:
        BATCH_DIR = Path(args.outdir)
        STEPS_DIR = BATCH_DIR / "steps"
        print(f"⚠️  产物目录覆盖：{BATCH_DIR}")

    pos_map = dict(POS_DEFAULT)
    for pair in filter(None, args.pos_map.split(",")):
        k, _, v = pair.partition("=")
        pos_map[k.strip()] = v.strip()
    words = [w.strip() for w in args.words.split(",") if w.strip()]
    if args.pos:
        for w in words:
            pos_map[w] = args.pos
    args.steps = [int(x) for x in args.steps.split(",") if x.strip()]
    prompt_text = prompt_path(args.prompt).read_text(encoding="utf-8")
    print(f"总脚本启动 | prompt={args.prompt}（{len(prompt_text)} 字符）"
          f" | max_tokens={args.max_tokens} | dry-run={args.dry_run}")

    BATCH_DIR.mkdir(parents=True, exist_ok=True)
    report, started = [], datetime.now(timezone.utc)

    for word in words:
        pos_hint = pos_map.get(word, "")   # 默认空 = 让闸门判词性；只有显式覆盖才非空
        print(f"\n################ {word}"
              f"{'（词性提示：' + pos_hint + '）' if pos_hint else '（词性：由闸门判定）'} ################")

        gate_file = SMOKE_DIR / f"{word}_gate.json"
        if args.no_gate:
            g = {"decision": "single", "n": 1, "quarantine": False, "entries": [
                {"sense_id": f"{word}_1", "parent_word": word, "label": word, "pos": pos_hint,
                 "gloss": "", "example": ""}]}
            print("（--no-gate：跳过闸门，按单树处理）")
        elif gate_file.exists() and not args.dry_run and not args.gate_only:
            g = json.loads(gate_file.read_text(encoding="utf-8"))
            print(f"闸门：读回 {gate_file.name} → {g['decision']} / {g['n']} 棵树")
        else:
            if args.dry_run:
                g = {"decision": "single", "n": 1, "quarantine": False, "entries": [
                    {"sense_id": f"{word}_1", "parent_word": word, "label": word, "pos": pos_hint,
                     "gloss": "", "example": ""}]}
                print("（dry-run：不跑闸门，按单树组装）")
            else:
                print("闸门：纯 LLM 共时判断中 …")
                raw, usage, meta = gate_mod.call_gate_llm(word, pos_hint)
                g = gate_mod.decide(raw, word, pos_hint)
                g["llm_raw"], g["llm_usage"], g["model"] = raw, usage, meta.get("model_id")
                gate_file.write_text(json.dumps(g, ensure_ascii=False, indent=2) + "\n",
                                     encoding="utf-8")
                report.append({"tag": word, "step": 0, "stage": "gate",
                               "prompt_tokens": usage.get("prompt_tokens", 0),
                               "completion_tokens": usage.get("completion_tokens", 0)})
                # 全流程可视化用：闸门这一站的 prompt / 原始回答
                try:
                    io = dict(getattr(gate_mod, "LAST_IO", {}) or {})
                    io.update({"tag": word, "kind": "gate", "word": word,
                               "fields": ["entries", "bridgeability", "decision", "rationale"]})
                    td = BATCH_DIR / "trace"
                    td.mkdir(parents=True, exist_ok=True)
                    (td / f"{word}_step0_gate.json").write_text(
                        json.dumps(io, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
                except Exception as e:  # noqa: BLE001
                    print(f"    ⚠️  闸门 trace 落盘失败（不影响生成）：{e}")
                gate_mod.print_summary(g)

        if args.sense:
            g["entries"] = [e for e in g["entries"] if e["sense_id"] == args.sense]
            g["n"] = len(g["entries"])
        if args.gate_only:
            continue

        for entry in g["entries"]:
            # --sense 单棵重跑时 g["n"] 已被筛成 1，但 tag 仍要带义项号，
            # 否则单棵产物会顶着整个词的名字落盘，下游分不清「半个词」和「整个词」。
            single_sense_rerun = bool(args.sense)
            tag = entry["sense_id"] if (g["n"] > 1 or single_sense_rerun) else word
            entry_pos = entry.get("pos") or pos_hint or "unspecified (determine it yourself)"
            print(f"\n--- {tag}｜词性：{entry_pos}"
                  f"（{g['decision']}，共 {g['n']} 棵树）---")
            # ── C2：error 必须有个后果（2026-10-30）───────────────────────
            # 以前拿到 errors 只打印 ❌，然后**照常写 json 和 md**——2026-10-25 那份
            # 带 numeric-confidence error 的 actually 就是这么流出去的，后来还被拿去对比。
            # 现在：能归因的步重跑，最多 args.max_retries 次；仍不过 → 整棵树标 FAIL，
            # **不写正式产物**（只留 <tag>_batch.FAIL.json 供人看），免得再被下游误用。
            attempt = 0
            while True:
                merged, _ = generate_entry(word, entry_pos, entry, g["n"], prompt_text, args, report, tag)
                if args.dry_run:
                    break

                merged["$meta"] = {
                    "schema_version": "0.3",
                    "word": word, "pos": entry_pos, "language": "English",
                    "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                    "mode": "batch",
                    "prompt_version": f"GENERATION-PROMPT-{args.prompt}",
                    "attempt": attempt + 1,
                    "gate": {"decision": g["decision"], "n": g["n"],
                             "quarantine": g.get("quarantine", False)},
                }
                if g["n"] > 1 or single_sense_rerun:
                    merged["$meta"]["sense_id"] = entry["sense_id"]
                    merged["$meta"]["parent_word"] = word

                obs = []
                errors, warnings = sm.validate(merged, observations=obs)

                # ── 接骨（2026-11-14 进流水线）────────────────────────────
                # 断链 / 跨学科站缺 = 结构错，模型漏画一根线；整棵重跑 ¥0.5–1.9 且可能再漏。
                # 先让接骨补（几分钱）：只加边、只补站，不动任何已有字段。
                # 补完再跑一次完整 validator —— 不是只查连通性。
                # 接骨也修不动（比如形式对不上）才退回重跑。
                if errors and not args.no_bridge and attempt == 0 and not args.dry_run:
                    print(f"  🦴 接骨先试一次（{len(errors)} 条 error，几分钱 vs 重跑几毛）")
                    try:
                        repairs = bridge_mod.repair_entry(
                            merged, tag,
                            check=not args.no_bridge_check,
                            out=lambda *a: print("     ", *a))
                        report.append({"tag": tag, "stage": "bridge",
                                       "before": repairs.get("before"),
                                       "after": repairs.get("after"),
                                       "review": (repairs.get("review") or {}).get("counts"),
                                       "review_verdicts": (repairs.get("review") or {}).get("verdicts") or [],
                                       "steps": [{k: s.get(k) for k in
                                                  ("tag", "seconds", "usage", "edges_added",
                                                   "stations_added")}
                                                 for s in repairs.get("steps") or []],
                                       "after_errors": (repairs.get("after_errors") or [])[:8]})
                        obs = []
                        errors, warnings = sm.validate(merged, observations=obs)
                        if not errors:
                            print("     ✅ 接骨后 error 清空，不重跑了")
                    except Exception as exc:                     # noqa: BLE001
                        print(f"     ⚠️  接骨自己出错，忽略、照常重跑：{exc!r}"[:300])
                        report.append({"tag": tag, "stage": "bridge",
                                       "status": "ERROR", "error": repr(exc)[:400]})

                if not errors or attempt >= args.max_retries:
                    break
                attempt += 1
                steps_todo = _steps_for_errors(errors)
                cleared = []
                for k in sorted(steps_todo):
                    f = STEPS_DIR / f"{tag}_step{k}.json"
                    if f.exists():
                        f.unlink()
                        cleared.append(k)
                print(f"  🔁 重跑 {attempt}/{args.max_retries}：{len(errors)} 条 error "
                      f"→ 重生成步 {sorted(steps_todo)}（清掉快照 {cleared}）")
                for e in errors:
                    print(f"       ↳ {e}")
                report.append({"tag": tag, "stage": "retry", "attempt": attempt,
                               "errors": errors, "regenerate_steps": sorted(steps_todo)})
            if args.dry_run:
                continue

            # 每条 error 归到哪一步（第 6 步，2026-11-05）：FAIL 时也写进 FAIL 文件，
            # 这样产物自己就带着「坏在步几」，不用回头翻日志。
            failed_steps = sorted(_steps_for_errors(errors)) if errors else []
            root_steps = _root_steps(errors) if errors else []

            md = sm.render_md(merged)
            # 零成本文档自洽检查（2026-11-01）：JSON ↔ 渲染后的 Markdown 逐项对齐。
            # 不花钱、不调模型；只写进 run report，**不拦**发布（拦的是 validator 的 error）。
            try:
                sys.path.insert(0, str(Path(__file__).resolve().parent))
                import check_doc as _cd
                _rep = _cd.check(merged, md)
                _fails = _rep.fails()
                _obs_warn = [r for r in _rep.rows if not r["ok"] and r["warn"]]
                report.append({"tag": tag, "stage": "doccheck",
                               "status": "FAIL" if _fails else "PASS",
                               "fail": [f"{r['tag']}: {r['detail']}" for r in _fails],
                               "look": [f"{r['tag']}: {r['detail']}" for r in _obs_warn]})
                for _f in _fails:
                    print(f"    🔎 {_f['tag']}: {_f['detail']}")
                for _w in _obs_warn:
                    print(f"    🔎(待看) {_w['tag']}: {_w['detail']}")
            except Exception as _exc:                     # noqa: BLE001 —— 检查器坏了不许挡住生成
                report.append({"tag": tag, "stage": "doccheck", "status": "SKIP",
                               "why": repr(_exc)})
                print(f"    🔎 doccheck 跳过：{_exc!r}")
            json_file = BATCH_DIR / f"{tag}_batch.json"
            md_file = BATCH_DIR / f"{tag}_batch_rendered.md"
            passed = not errors
            if passed:
                json_file.write_text(json.dumps(merged, ensure_ascii=False, indent=2) + "\n",
                                     encoding="utf-8")
                md_file.write_text(md + "\n", encoding="utf-8")
            else:
                fail_file = BATCH_DIR / f"{tag}_batch.FAIL.json"
                fail_file.write_text(json.dumps(
                    {"attempts": attempt + 1, "errors": errors, "warnings": warnings,
                     "observations": obs, "failed_steps": failed_steps,
                     "root_steps": root_steps, "entry": merged},
                    ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
                # 不留下上一轮（偶然）成功的产物，免得没人注意时被当成品
                for stale in (json_file, md_file):
                    if stale.exists():
                        stale.unlink()

            print(f"\n  === {tag} 结果 ===")
            print(f"  errors={len(errors)} warnings={len(warnings)} "
                  f"观察项={len(obs)} 词数={sm.word_count(md)} 尝试={attempt + 1} 次")
            for e in errors:
                print(f"    ❌ {e}")
            for w in warnings:
                print(f"    ⚠️  {w}")
            for o in obs:
                print(f"    👁 {o}")

            # ── 第 6 步（2026-11-05）：把检验装进系统 ───────────────────────
            # 以前「坏在哪一步」只在重试时打印到屏幕上；一旦 FAIL，人得自己翻日志。
            # 现在两件事落盘：① 连通性数字 ② 每条 error 归到哪一步。
            conn = {}
            try:
                _c = sm.connectivity(merged)
                conn = {"nodes": _c["n_nodes"], "edges": _c["n_edges"],
                        "components": _c["n_components"],
                        "isolated": _c["isolated"],
                        "ok": _c["n_components"] <= 1 and not _c["isolated"]}
            except Exception as _exc:                     # noqa: BLE001 —— 检查坏了不许挡生成
                conn = {"ok": None, "why": repr(_exc)}
            check_rec = {"tag": tag, "status": "PASS" if passed else "FAIL",
                         "attempts": attempt + 1,
                         "errors": errors, "warnings": warnings,
                         "observations": obs, "connectivity": conn,
                         "failed_steps": failed_steps, "root_steps": root_steps,
                         "checked_at": datetime.now(timezone.utc).isoformat(timespec="seconds")}
            try:
                (BATCH_DIR / f"{tag}_check.json").write_text(
                    json.dumps(check_rec, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            except Exception as _exc:                     # noqa: BLE001
                print(f"    ⚠️  check.json 没写成：{_exc!r}")
            if conn.get("ok") is False:
                print(f"    ⚠️  连通性：{conn['components']} 个分量 / "
                      f"孤岛 {conn['isolated'] or '无'}")
            report.append({"tag": tag, "stage": "validate", "status": "PASS" if passed else "FAIL",
                           "attempts": attempt + 1,
                           "errors": errors, "warnings": warnings,
                           "observations": obs,
                           "connectivity": conn,
                           "failed_steps": failed_steps, "root_steps": root_steps,
                           "rendered_words": sm.word_count(md)})
            if passed:
                print(f"  JSON: {json_file}\n  MD:   {md_file}")

                # ── 第 3 步（2026-11-01）：一条命令走到网页 ───────────────────
                # 生成 → 评估改稿 → 出网页。改稿那步失败只报告、不中止，
                # 这样至少还能渲染未改稿的版本，人总能看见东西。
                if args.evalfix or args.full:
                    _post_evalfix(tag, BATCH_DIR, report, args.reuse_judges, args.judges)
                if args.web or args.full:
                    _post_web(tag, BATCH_DIR, report, args.web_out)
            else:
                print(f"  ❌ FAIL：重跑 {attempt} 次仍有 {len(errors)} 条 error → "
                      f"未写正式产物，只留 {fail_file}")
                def _fields_of(k):
                    return "、".join(f for s in STEPS if s["k"] == k for f in s["fields"])

                print(f"  🎯 根因在步 {root_steps}："
                      + "; ".join(f"步{k}={_fields_of(k)}" for k in root_steps))
                if sorted(root_steps) != sorted(failed_steps):
                    print(f"     连带涉及步 {failed_steps}（先修根因那步，其余多半跟着好）")
                print("     修法：删掉根因那几步的快照后重跑（`--resume` 只会重生成被删的步）")

    if report and not args.dry_run:
        stamp = started.strftime("%Y%m%d_%H%M%S")
        rep = BATCH_DIR / f"run_report_{stamp}.json"
        pt = sum(r.get("prompt_tokens", 0) for r in report)
        ct = sum(r.get("completion_tokens", 0) for r in report)
        rep.write_text(json.dumps({"started_at": started.isoformat(timespec="seconds"),
                                   "prompt": args.prompt, "words": words,
                                   "model": sm.MODEL_OVERRIDE or "profile-default",
                                   "outdir": str(BATCH_DIR),
                                   "total_prompt_tokens": pt, "total_completion_tokens": ct,
                                   "calls": report}, ensure_ascii=False, indent=2) + "\n",
                       encoding="utf-8")
        print(f"\n=== 本次总账：prompt={pt} tokens / completion={ct} tokens "
              f"｜模型={sm.MODEL_OVERRIDE or 'profile-default'} ===")
        print(f"运行报告：{rep}")

        # 顺手记账（2026-10-21 项目负责人: 「从今往后的注意就行」）
        # 刻意包 try —— 记账坏了绝不能连累生成。token 已经落盘在报告里，
        # 事后随时 `python3 src/cost_ledger.py scan` 能补记。
        try:
            import cost_ledger
            got = cost_ledger.scan_reports(quiet=True)
            if got["new"]:
                print(f"💰 记账：新记 {got['new']} 条调用 ≈ {cost_ledger.money(got['cost'])} 元"
                      f"（单价 src/generator/providers.yaml）")
            print("   " + "—" * 8 + " 看总账：python3 src/cost_ledger.py report")
        except Exception as exc:                    # noqa: BLE001 —— 记账不许挡住生成
            print(f"💰 记账跳过（不影响本次结果）：{exc}")


if __name__ == "__main__":
    main()
