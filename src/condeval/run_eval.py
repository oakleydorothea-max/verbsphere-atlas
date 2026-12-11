#!/usr/bin/env python3
"""run_eval.py — 把证据清单折成档位，出一份可回溯的 JSON。

用法：
    python3 src/condeval/run_eval.py \
        --batch runs/20261101-1842_第4步真跑-window/words/window/window_batch.json \
        --evidence runs/20261113-cond-eval-window/all_evidence.json \
        --out runs/20261113-cond-eval-window/condeval_window.json

输出里没有小数点分数，只有 稳 / 较稳 / 弱 / 未知。
每条 claim 带：档位 + 一句话理由 + evidence[]（verdict/source_type/what/quote）。
"""
from __future__ import annotations

import argparse
import glob
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
PROJ = HERE.parents[1]
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(PROJ / "src"))

import claims as claims_mod      # noqa: E402
import config as C               # noqa: E402
import cost_ledger               # noqa: E402
import scorer                    # noqa: E402

MODEL = "google/gemini-3.1-pro-preview"


def tier_snapshot() -> dict:
    return {
        "tiers": C.TIERS,
        "source_strength": C.SOURCE_STRENGTH,
        "rules": {
            "base": "取支持证据中最强的一类（不平均、不数票）",
            "corroboration": f"≥{C.CORROBORATION_MIN_TYPES} 类强证据（≥{C.CORROBORATION_MIN_STRENGTH}）互证 → 升一档",
            "contradiction": "出现 contradicts → 降一档",
            "chain": "链按最弱一环定档；链上出现反证再降一档",
        },
        "weight_note": C.WEIGHT_NOTE,
        "open_problem_note": C.OPEN_PROBLEM_NOTE,
    }


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--batch", required=True)
    ap.add_argument("--evidence", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--model", default=MODEL)
    ap.add_argument("--no-scan", action="store_true", help="不把账单写进 cost_ledger")
    args = ap.parse_args(argv)

    batch = json.loads(Path(args.batch).read_text(encoding="utf-8"))
    word = (batch.get("$meta") or {}).get("word") or "?"
    claims = claims_mod.extract(batch)
    evidence = json.loads(Path(args.evidence).read_text(encoding="utf-8"))

    result = scorer.score_tree(claims, evidence)

    # ── 审计：LLM 有没有越界（自报分数/档位）──────────────────
    violations = []
    for cid, recs in evidence.items():
        for r in recs:
            bad = scorer.audit_record(r)
            if bad:
                violations.append({"id": cid, "issues": bad})

    # ── 花费（口径同 cost_ledger：元/百万 token × tokens）──────
    prices = cost_ledger.load_prices()
    p = prices.get(args.model) or {}
    reports = sorted(glob.glob(str(PROJ / "spec" / "smoke" / "condeval_*" / "run_report_*.json")))
    calls, pt, ct = [], 0, 0
    if reports:
        rep = json.loads(Path(reports[-1]).read_text(encoding="utf-8"))
        calls = rep.get("calls") or []
        pt = sum(int(c.get("prompt_tokens") or 0) for c in calls)
        ct = sum(int(c.get("completion_tokens") or 0) for c in calls)
    cost = sum(int(c.get("prompt_tokens") or 0) / 1e6 * float(p.get("input") or 0) +
               int(c.get("completion_tokens") or 0) / 1e6 * float(p.get("output") or 0)
               for c in calls)

    ledger_msg = ""
    if not args.no_scan and calls:
        try:
            r = cost_ledger.scan_reports(quiet=True)
            ledger_msg = f"cost_ledger scan：新入账 {r['new']} 条（本次之前的报告可能一并补记）"
        except Exception as exc:                                  # noqa: BLE001
            ledger_msg = f"cost_ledger scan 失败（不影响档位）：{exc}"

    requested = len(claims)
    got = sum(1 for c in claims if evidence.get(c["id"]))
    out = {
        "schema": "verbsphere-condeval/1",
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "word": word,
        "language": (batch.get("$meta") or {}).get("language"),
        "batch": args.batch,
        "model": args.model,
        "tier_definition": tier_snapshot(),
        "coverage": {
            "claims_extracted": requested,
            "claims_with_evidence": got,
            "missing": result["missing_evidence_ids"],
            "ratio": f"{got}/{requested}",
            "note": ("全跑：每条 claim 都单独发了一次取证调用"
                     if got == requested else
                     f"抽样：只跑了 {got}/{requested} 条，档位只覆盖抽样部分"),
        },
        "cost": {
            "cny": round(cost, 4),
            "calls": len(calls),
            "prompt_tokens": pt,
            "completion_tokens": ct,
            "price_cny_per_1m": {"input": p.get("input"), "output": p.get("output")},
            "orig_price_usd_per_1m": {"input": p.get("orig_input"), "output": p.get("orig_output")},
            "fx": p.get("fx"),
            "fx_source": p.get("fx_src"),
            "budget_cny": 5.0,
            "ledger": ledger_msg,
        },
        "distribution": result["distribution"],
        "scopes": result["scopes"],
        "audit": {
            "llm_reported_scores": violations,
            "note": "LLM 只被要求交证据；如出现分数/档位字段，已丢弃并记在这里。",
        },
        "claims": result["claims"],
    }

    # 硬检查：四档之外不许有档位；置信度里不许出现小数点分数
    assert set(out["distribution"]) == set(C.TIERS)
    for c in out["claims"]:
        assert c["tier"] in C.TIERS, c["tier"]

    outp = Path(args.out)
    if not outp.is_absolute():
        outp = PROJ / outp
    outp.parent.mkdir(parents=True, exist_ok=True)
    outp.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")

    print(f"📊 {word}：{requested} 条 claim ｜ 覆盖 {got}/{requested}")
    print("   四档分布：" + " ｜ ".join(f"{t} {n}" for t, n in out["distribution"].items()))
    print(f"   链上（最弱一环）：{out['scopes']['chain']} ｜ 根：{out['scopes']['root']} "
          f"｜ 整体：{out['scopes']['overall']}")
    print(f"   花费：{cost:.4f} 元 ｜ {len(calls)} 次调用 ｜ 输入 {pt:,} / 输出 {ct:,} tokens")
    if violations:
        print(f"   ⚠️ 越界记录 {len(violations)} 条（见 audit）")
    print(f"   → {outp}")
    if ledger_msg:
        print(f"   {ledger_msg}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
