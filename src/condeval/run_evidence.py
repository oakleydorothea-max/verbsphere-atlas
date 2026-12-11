#!/usr/bin/env python3
"""run_evidence.py — 证据 pass：一条 claim 一次调用，只收证据。

用法（先估算，不花钱）：
    python3 src/condeval/run_evidence.py --batch runs/.../window_batch.json --dry-run
真跑：
    python3 src/condeval/run_evidence.py --batch ... --out runs/20261113_cond-eval-window

约束：
- LLM 只交 verdict / source_type / what / quote，**绝不交分数**。
- key 从项目已有配置读（环境变量 或 项目 .env），
  不打印、不落盘、不外传。
- 先估算并写日志，再发第一次调用；估算超预算就抽样，并在 JSON 里标 coverage。
"""
from __future__ import annotations

import argparse
import glob
import importlib.util
import json
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
PROJ = HERE.parents[1]
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(PROJ / "src"))

import claims as claims_mod          # noqa: E402
import config as C                   # noqa: E402
import cost_ledger                   # noqa: E402


# ── 复用 evalfix/run.py 的调用方式（不重写一份 API 层）──────────
def _load_evalfix():
    p = PROJ / "src" / "evalfix" / "run.py"
    spec = importlib.util.spec_from_file_location("verbsphere_evalfix_run", p)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


EVALFIX = _load_evalfix()

DEFAULT_MODEL = "google/gemini-3.1-pro-preview"
BUDGET_CNY = 5.0
# 🔴 2026-11-13 实测：这个模型是「思考模型」，reasoning_tokens 也算 output。
# 一次调用光思考就 ~1.7k → max_tokens=1200 会把 JSON 截断，43 条里 22 条
# 被判「调用失败」而原文其实是对的。回答本身只有 ~200 token，但预算必须按
# 「思考 + 回答」给。别改回 1200。
MAX_TOKENS = 4000
ASSUMED_OUT_TOKENS = 1800         # 含 reasoning；估钱用，不要再按 260 算


def parse_json_array(text: str):
    t = (text or "").strip()
    if not t:
        raise ValueError("空回答")
    if t.startswith("```"):
        t = t.split("```")[1]
        if t.lower().startswith("json"):
            t = t[4:]
    for i, ch in enumerate(t):
        if ch == "[":
            try:
                return json.JSONDecoder().raw_decode(t[i:])[0]
            except Exception:                                     # noqa: BLE001
                continue
    raise ValueError("找不到 JSON 数组")


def build_prompt(tpl: str, word: str, lang: str, claim: dict) -> str:
    block = (f"- id: {claim['id']}\n"
             f"  kind: {claim['kind']}\n"
             f"  主张：{claim['text']}\n")
    if claim.get("falsification"):
        block += f"  原文给出的证伪条件：{claim['falsification']}\n"
    return (tpl.replace("{WORD}", word)
               .replace("{LANG}", lang)
               .replace("{CLAIMS}", block))


def estimate_one(prompt: str, prices: dict, model: str) -> tuple[float, int]:
    p = prices.get(model) or {}
    pt = cost_ledger._heuristic_tokens(prompt)
    pin = float(p.get("input") or 0.0)
    pout = float(p.get("output") or 0.0)
    return pt / 1e6 * pin + ASSUMED_OUT_TOKENS / 1e6 * pout, pt


def sample_claims(cs: list[dict], allowed: int) -> list[dict]:
    """超预算时的抽样：root/hyp 全留，其余每种 kind 均匀取代表。"""
    must = [c for c in cs if c["kind"] in ("root", "hyp")]
    rest = [c for c in cs if c["kind"] not in ("root", "hyp")]
    if allowed >= len(cs):
        return cs
    budget_rest = max(0, allowed - len(must))
    by_kind: dict[str, list] = {}
    for c in rest:
        by_kind.setdefault(c["kind"], []).append(c)
    picked = list(must)
    i = 0
    while len(picked) < allowed and any(len(v) > i for v in by_kind.values()):
        for k, v in by_kind.items():
            if i < len(v) and len(picked) < allowed:
                picked.append(v[i])
        i += 1
    order = {c["id"]: n for n, c in enumerate(cs)}
    return sorted(picked, key=lambda c: order[c["id"]])


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--batch", required=True)
    ap.add_argument("--out", default=None)
    ap.add_argument("--model", default=DEFAULT_MODEL)
    ap.add_argument("--budget", type=float, default=BUDGET_CNY)
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--limit", type=int, default=0, help="只跑前 N 条（调试）")
    ap.add_argument("--max-tokens", type=int, default=MAX_TOKENS,
                    help="单次回答上限（含思考 token，别调小）")
    ap.add_argument("--fresh", action="store_true",
                    help="无视已有 trace，全部重发（默认断点续跑）")
    args = ap.parse_args(argv)

    batch_path = Path(args.batch)
    if not batch_path.exists():
        cands = sorted(glob.glob(str(PROJ / "runs" / "*" / "words" / "*" / "*.json")))
        raise SystemExit(f"找不到 {batch_path}；候选示例：{cands[:3]}")

    batch = json.loads(batch_path.read_text(encoding="utf-8"))
    word = (batch.get("$meta") or {}).get("word") or batch_path.stem
    lang = (batch.get("$meta") or {}).get("language") or "English"
    cs = claims_mod.extract(batch)
    if args.limit:
        cs = cs[:args.limit]

    run_id = (args.out or f"runs/{datetime.now().strftime('%Y%m%d-%H%M%S')}_cond-eval-{word}")
    outdir = (PROJ / run_id) if not Path(run_id).is_absolute() else Path(run_id)
    outdir.mkdir(parents=True, exist_ok=True)

    tpl = (HERE / "prompt_evidence.md").read_text(encoding="utf-8")

    import cost_ledger
    prices = cost_ledger.load_prices()
    if args.model not in prices:
        raise SystemExit(f"价目表里没有 {args.model}，先补 providers.yaml（不许套别人的价）")

    trace_dir = outdir / "trace"
    trace_dir.mkdir(exist_ok=True)

    def _usable_trace(cid: str) -> bool:
        """已有且可用的 trace → 续跑时不再花钱。"""
        if args.fresh:
            return False
        f = trace_dir / f"evidence_{cid}.json"
        if not f.exists():
            return False
        try:
            rec = json.loads(f.read_text(encoding="utf-8")).get("record") or {}
        except Exception:                                      # noqa: BLE001
            return False
        return bool(rec.get("verdict")) and not rec.get("_audit")

    prompts = {c["id"]: build_prompt(tpl, word, lang, c) for c in cs}
    per_call = {cid: estimate_one(p, prices, args.model) for cid, p in prompts.items()}
    cached = {c["id"] for c in cs if _usable_trace(c["id"])}
    todo = [c for c in cs if c["id"] not in cached]
    est_total = sum(per_call[c["id"]][0] for c in todo)

    print(f"🔮 估算：{len(cs)} 条 claim ｜ 已有 trace 复用 {len(cached)} 条 ｜ "
          f"本次待发 {len(todo)} 条 ｜ 模型 {args.model}")
    if todo:
        print(f"   单条约 {per_call[todo[0]['id']][0]:.4f} 元（按 prompt "
              f"{per_call[todo[0]['id']][1]} tokens + 回答 {ASSUMED_OUT_TOKENS} tokens，含思考）")
        print(f"   本次合计约 {est_total:.4f} 元 ｜ 上限 {args.budget} 元")
    else:
        print("   全部命中 trace，本次不发调用（¥0）")

    if todo and est_total > args.budget:
        allowed = max(1, int(args.budget / max(est_total / len(todo), 1e-9) * 0.9))
        sampled = sample_claims(cs, allowed + len(cached))
        print(f"   ⚠️ 估算超上限 → 抽样 {len(sampled)}/{len(cs)} 条（root/hyp 全留，其余每 kind 取代表）")
        cs = sampled
        prompts = {c["id"]: prompts[c["id"]] for c in cs}
        todo = [c for c in cs if c["id"] not in cached]
        est_total = sum(per_call[c["id"]][0] for c in todo)
    elif todo:
        print(f"   ✅ 在预算内（估算 {est_total:.2f} 元 ≤ {args.budget} 元）")

    try:
        batch_rel = str(batch_path.resolve().relative_to(PROJ))
    except ValueError:
        batch_rel = str(batch_path)
    estimate_doc = {
        "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "batch": batch_rel,
        "word": word,
        "model": args.model,
        "claims_total_extracted": len(claims_mod.extract(batch)),
        "claims_planned": len(cs),
        "claims_pending_this_run": len(todo),
        "claims_reused_from_trace": len(cached),
        "assumed_output_tokens_per_call": ASSUMED_OUT_TOKENS,
        "per_call_cny": round(per_call[cs[0]["id"]][0], 6),
        "estimated_total_cny": round(est_total, 4),
        "budget_cny": args.budget,
        "price": {k: prices[args.model][k] for k in ("input", "output", "currency", "fx", "orig_input", "orig_output")},
        "coverage_note": "全跑" if len(cs) == len(claims_mod.extract(batch)) else f"抽样 {len(cs)}/{len(claims_mod.extract(batch))}",
    }
    (outdir / "estimate.json").write_text(json.dumps(estimate_doc, ensure_ascii=False, indent=2), encoding="utf-8")

    if args.dry_run:
        print(f"   dry-run：本次应花 {est_total:.4f} 元；估算已写入 {outdir / 'estimate.json'}，未发任何调用。")
        return 0

    key = EVALFIX.requesty_key()          # 只在本进程内存里用，绝不打印
    if not key:
        raise SystemExit("没有 REQUESTY_API_KEY")

    def one(c: dict) -> dict:
        cid = c["id"]
        prompt = prompts[cid]
        path = trace_dir / f"evidence_{cid}.json"
        # ── 断点续跑：已有可用 trace 就不重发（省钱，也不覆盖已花过的钱）──
        if not args.fresh and path.exists():
            try:
                old = json.loads(path.read_text(encoding="utf-8"))
                rec = old.get("record") or {}
                if rec.get("verdict") and not rec.get("_audit"):
                    rec["_resumed"] = True
                    return rec
            except Exception:                                     # noqa: BLE001
                pass

        last_err = ""
        raw = ""
        for attempt in range(1, 4):
            t0 = time.time()
            raw = ""
            try:
                d = EVALFIX.call_requesty(args.model, prompt, key, max_tokens=args.max_tokens)
                ch = d["choices"][0]
                msg = ch.get("message", {}) or {}
                raw = msg.get("content") or ""
                if isinstance(raw, list):
                    raw = "".join(b.get("text", "") for b in raw if isinstance(b, dict))
                usage = d.get("usage") or {}
                finish = ch.get("finish_reason")
                try:
                    arr = parse_json_array(raw)
                except Exception as exc:                          # noqa: BLE001
                    raise ValueError(f"回答不是 JSON 数组（finish_reason={finish}，"
                                     f"chars={len(raw)}）：{exc}")
                rec = next((r for r in arr if isinstance(r, dict) and r.get("id") == cid), None)
                if rec is None:
                    raise ValueError(f"回答里没有 id={cid}"
                                     f"（finish_reason={finish}，chars={len(raw)}）")
                rec = {k: rec.get(k) for k in ("id", "verdict", "source_type", "what", "quote")}
                rec["_audit"] = []
                rec["_elapsed_sec"] = round(time.time() - t0, 1)
                rec["_usage"] = usage
                rec["_attempt"] = attempt
                rec["_finish"] = finish
                path.write_text(
                    json.dumps({"id": cid, "model": args.model, "prompt": prompt,
                                "response": raw, "record": rec}, ensure_ascii=False, indent=2),
                    encoding="utf-8")
                return rec
            except Exception as exc:                              # noqa: BLE001
                last_err = str(exc)[:300]
                time.sleep(2 * attempt)
        # 🔴 失败也要留证据（本轮教训：只存成功 = 把唯一的诊断线索丢掉）
        bad = {"id": cid, "verdict": "silent", "source_type": "none",
               "what": "", "quote": "—", "_audit": [f"调用失败：{last_err}"],
               "_elapsed_sec": 0, "_usage": {}, "_attempt": 0}
        try:
            path.write_text(
                json.dumps({"id": cid, "model": args.model, "prompt": prompt,
                            "response": raw, "record": bad, "error": last_err},
                           ensure_ascii=False, indent=2),
                encoding="utf-8")
        except Exception:                                         # noqa: BLE001
            pass
        return bad

    started_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
    results: list[dict] = []
    done = 0
    with ThreadPoolExecutor(max_workers=max(1, args.workers)) as ex:
        futs = {ex.submit(one, c): c for c in cs}
        for f in as_completed(futs):
            r = f.result()
            results.append(r)
            done += 1
            print(f"  [{done}/{len(cs)}] {r['id']:<10} {r['verdict']:<10} {r['source_type']:<12}"
                  f" {r['_elapsed_sec']}s {'⚠️' if r['_audit'] else ''}", flush=True)

    order = {c["id"]: n for n, c in enumerate(cs)}
    results.sort(key=lambda r: order.get(r["id"], 999))
    evidence = {r["id"]: [r] for r in results}
    (outdir / "all_evidence.json").write_text(
        json.dumps(evidence, ensure_ascii=False, indent=2), encoding="utf-8")

    # ── 给 cost_ledger.py 的正式报告（scan 会按同一口径折算成元）──
    # 🔴 续跑复用来的记录不计入本次账单：它们上次已经花过钱、也已有自己的
    # run_report；再算一遍 = 记账翻倍（2026-11-13 实测抓到）。
    fresh = [r for r in results if not r.get("_resumed")]
    resumed = len(results) - len(fresh)
    report = {
        "started_at": started_at,
        "prompt": "condeval-evidence-v1",
        "calls": [{
            "tag": word,
            "model": args.model,
            "step": 7,
            "stage": "condeval",
            "attempt": r.get("_attempt") or 1,
            "prompt_tokens": int((r.get("_usage") or {}).get("prompt_tokens") or 0),
            "completion_tokens": int((r.get("_usage") or {}).get("completion_tokens") or 0),
        } for r in fresh],
    }
    smoke_dir = PROJ / "spec" / "smoke" / f"condeval_{outdir.name}"
    smoke_dir.mkdir(parents=True, exist_ok=True)
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    rep_path = smoke_dir / f"run_report_{ts}.json"
    rep_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    pt = sum(c["prompt_tokens"] for c in report["calls"])
    ct = sum(c["completion_tokens"] for c in report["calls"])
    cost = sum(c["prompt_tokens"] / 1e6 * prices[args.model]["input"] +
               c["completion_tokens"] / 1e6 * prices[args.model]["output"]
               for c in report["calls"])
    print(f"\n✅ 证据 pass 完成：{len(results)} 条（本次真发 {len(fresh)} 条 ｜ 复用旧 trace {resumed} 条）"
          f" ｜ 输入 {pt:,} / 输出 {ct:,} tokens ｜ 本次实际 {cost:.4f} 元（口径同 cost_ledger）")
    print(f"   证据：{outdir / 'all_evidence.json'}")
    print(f"   账单：{rep_path.relative_to(PROJ)}（可跑 python3 src/cost_ledger.py scan 入账）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
