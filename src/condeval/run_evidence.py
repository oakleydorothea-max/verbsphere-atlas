#!/usr/bin/env python3
"""run_evidence.py — evidence pass: one call per claim, evidence only.

Usage (estimate first, spend nothing):
    python3 src/condeval/run_evidence.py --batch runs/.../window_batch.json --dry-run
Real run:
    python3 src/condeval/run_evidence.py --batch ... --out runs/20261113_cond-eval-window

Constraints:
- The LLM hands back verdict / source_type / what / quote only, **never a score**.
- The key is read from the project's existing config (env var or project .env);
  never printed, never written to disk, never passed on.
- Estimate and log first, then send the first call; if the estimate exceeds the
  budget, sample, and mark coverage in the JSON.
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


# ── reuse evalfix/run.py's call path (no second API layer)──────
def _load_evalfix():
    p = PROJ / "src" / "evalfix" / "run.py"
    spec = importlib.util.spec_from_file_location("verbsphere_evalfix_run", p)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


EVALFIX = _load_evalfix()

DEFAULT_MODEL = "google/gemini-3.1-pro-preview"
BUDGET_CNY = 5.0
# 🔴 measured 2026-11-13: this model is a "thinking model"; reasoning_tokens
# count as output too. Reasoning alone is ~1.7k per call → max_tokens=1200
# truncates the JSON, and 22 of 43 records were marked "call failed" while the
# actual answer was fine. The answer itself is only ~200 tokens, but the budget
# must cover "thinking + answer". Do not set this back to 1200.
MAX_TOKENS = 4000
ASSUMED_OUT_TOKENS = 1800         # includes reasoning; used for cost estimates, don't go back to 260


def parse_json_array(text: str):
    t = (text or "").strip()
    if not t:
        raise ValueError("empty response")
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
    raise ValueError("no JSON array found")


# the per-claim block built here is prompt material, and it is in English like the rest
def build_prompt(tpl: str, word: str, lang: str, claim: dict) -> str:
    block = (f"- id: {claim['id']}\n"
             f"  kind: {claim['kind']}\n"
             f"  claim: {claim['text']}\n")
    if claim.get("falsification"):
        block += f"  falsification condition given in the article: {claim['falsification']}\n"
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
    """Sampling when over budget: keep every root/hyp, spread the other kinds evenly."""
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
    ap.add_argument("--limit", type=int, default=0, help="only run the first N claims (debug)")
    ap.add_argument("--max-tokens", type=int, default=MAX_TOKENS,
                    help="cap per response (includes thinking tokens; do not lower)")
    ap.add_argument("--fresh", action="store_true",
                    help="ignore existing traces and resend everything (default: resume)")
    args = ap.parse_args(argv)

    batch_path = Path(args.batch)
    if not batch_path.exists():
        cands = sorted(glob.glob(str(PROJ / "runs" / "*" / "words" / "*" / "*.json")))
        raise SystemExit(f"not found: {batch_path}; candidate examples: {cands[:3]}")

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
        raise SystemExit(f"no price for {args.model} in the price table; add it to providers.yaml first (do not reuse someone else's price)")

    trace_dir = outdir / "trace"
    trace_dir.mkdir(exist_ok=True)

    def _usable_trace(cid: str) -> bool:
        """Existing usable trace → no spend on resume."""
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

    print(f"🔮 estimate: {len(cs)} claims ｜ {len(cached)} reusable traces ｜ "
          f"{len(todo)} to send this run ｜ model {args.model}")
    if todo:
        print(f"   ~{per_call[todo[0]['id']][0]:.4f} CNY per claim (prompt "
              f"{per_call[todo[0]['id']][1]} tokens + answer {ASSUMED_OUT_TOKENS} tokens, thinking included)")
        print(f"   ~{est_total:.4f} CNY this run ｜ cap {args.budget} CNY")
    else:
        print("   all traces hit, no calls this run (¥0)")

    if todo and est_total > args.budget:
        allowed = max(1, int(args.budget / max(est_total / len(todo), 1e-9) * 0.9))
        sampled = sample_claims(cs, allowed + len(cached))
        print(f"   ⚠️ estimate over cap → sampled {len(sampled)}/{len(cs)} claims (all root/hyp kept, one per kind otherwise)")
        cs = sampled
        prompts = {c["id"]: prompts[c["id"]] for c in cs}
        todo = [c for c in cs if c["id"] not in cached]
        est_total = sum(per_call[c["id"]][0] for c in todo)
    elif todo:
        print(f"   ✅ within budget (estimate {est_total:.2f} CNY ≤ {args.budget} CNY)")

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
        "coverage_note": "full run" if len(cs) == len(claims_mod.extract(batch)) else f"sampled {len(cs)}/{len(claims_mod.extract(batch))}",
    }
    (outdir / "estimate.json").write_text(json.dumps(estimate_doc, ensure_ascii=False, indent=2), encoding="utf-8")

    if args.dry_run:
        print(f"   dry-run: this run would cost {est_total:.4f} CNY; estimate written to {outdir / 'estimate.json'}, no calls sent.")
        return 0

    key = EVALFIX.requesty_key()          # memory of this process only, never printed
    if not key:
        raise SystemExit("no REQUESTY_API_KEY")

    def one(c: dict) -> dict:
        cid = c["id"]
        prompt = prompts[cid]
        path = trace_dir / f"evidence_{cid}.json"
        # ── resume: an existing usable trace means no resend (saves money, and
        #    does not overwrite money already spent)──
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
                    raise ValueError(f"response is not a JSON array (finish_reason={finish}, "
                                     f"chars={len(raw)}): {exc}")
                rec = next((r for r in arr if isinstance(r, dict) and r.get("id") == cid), None)
                if rec is None:
                    raise ValueError(f"no id={cid} in response"
                                     f"(finish_reason={finish}, chars={len(raw)})")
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
        # 🔴 failures must leave evidence too (lesson of this round: storing only
        #    successes = throwing away the only diagnostic clue)
        bad = {"id": cid, "verdict": "silent", "source_type": "none",
               "what": "", "quote": "—", "_audit": [f"call failed: {last_err}"],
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

    # ── formal report for cost_ledger.py (scan converts it to CNY the same way)──
    # 🔴 records reused from resume are not billed to this run: they were already
    # paid for last time and already have their own run_report; counting them
    # again = double booking (caught in practice on 2026-11-13).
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
    print(f"\n✅ evidence pass done: {len(results)} claims ({len(fresh)} actually sent this run ｜ {resumed} reused from trace)"
          f" ｜ input {pt:,} / output {ct:,} tokens ｜ {cost:.4f} CNY actual (same basis as cost_ledger)")
    print(f"   evidence: {outdir / 'all_evidence.json'}")
    print(f"   bill: {rep_path.relative_to(PROJ)} (run python3 src/cost_ledger.py scan to book it)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
