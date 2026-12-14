#!/usr/bin/env python3
"""run_eval.py — fold the evidence list into tiers and emit a traceable JSON.

Usage:
    python3 src/condeval/run_eval.py \
        --batch runs/20261101-1842_第4步真跑-window/words/window/window_batch.json \
        --evidence runs/20261113-cond-eval-window/all_evidence.json \
        --out runs/20261113-cond-eval-window/condeval_window.json

The output has no decimal scores, only the four tier labels (kept in the
project's working language, since they appear in saved reports).
Each claim carries: tier + one-line reason + evidence[] (verdict/source_type/what/quote).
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
            "base": "take the strongest kind among supporting evidence (no averaging, no vote counting)",
            "corroboration": f"≥{C.CORROBORATION_MIN_TYPES} strong types (≥{C.CORROBORATION_MIN_STRENGTH}) corroborating → one tier up",
            "contradiction": "any contradicts → one tier down",
            "chain": "chain is tiered by its weakest link; any contradiction on the chain drops one more tier",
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
    ap.add_argument("--no-scan", action="store_true", help="do not book the bill into cost_ledger")
    args = ap.parse_args(argv)

    batch = json.loads(Path(args.batch).read_text(encoding="utf-8"))
    word = (batch.get("$meta") or {}).get("word") or "?"
    claims = claims_mod.extract(batch)
    evidence = json.loads(Path(args.evidence).read_text(encoding="utf-8"))

    result = scorer.score_tree(claims, evidence)

    # ── audit: did the LLM step out of bounds (self-reported score/tier)──
    violations = []
    for cid, recs in evidence.items():
        for r in recs:
            bad = scorer.audit_record(r)
            if bad:
                violations.append({"id": cid, "issues": bad})

    # ── cost (same basis as cost_ledger: CNY per million tokens × tokens)──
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
            ledger_msg = f"cost_ledger scan: {r['new']} new entries (reports from before this run may be booked too)"
        except Exception as exc:                                  # noqa: BLE001
            ledger_msg = f"cost_ledger scan failed (does not affect tiers): {exc}"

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
            "note": ("full run: every claim got its own evidence call"
                     if got == requested else
                     f"sampled: only {got}/{requested} claims were run, tiers cover the sample only"),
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
            "note": "The LLM is only asked for evidence; any score/tier field it returns is dropped and logged here.",
        },
        "claims": result["claims"],
    }

    # hard checks: no tier outside the four; no decimal score in confidence
    assert set(out["distribution"]) == set(C.TIERS)
    for c in out["claims"]:
        assert c["tier"] in C.TIERS, c["tier"]

    outp = Path(args.out)
    if not outp.is_absolute():
        outp = PROJ / outp
    outp.parent.mkdir(parents=True, exist_ok=True)
    outp.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")

    print(f"📊 {word}: {requested} claims ｜ coverage {got}/{requested}")
    print("   tier distribution：" + " ｜ ".join(f"{t} {n}" for t, n in out["distribution"].items()))
    print(f"   chain (weakest link): {out['scopes']['chain']} ｜ root: {out['scopes']['root']} "
          f"｜ overall: {out['scopes']['overall']}")
    print(f"   cost: {cost:.4f} CNY ｜ {len(calls)} calls ｜ input {pt:,} / output {ct:,} tokens")
    if violations:
        print(f"   ⚠️ {len(violations)} out-of-bounds records (see audit)")
    print(f"   → {outp}")
    if ledger_msg:
        print(f"   {ledger_msg}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
