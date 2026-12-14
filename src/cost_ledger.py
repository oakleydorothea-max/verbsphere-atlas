#!/usr/bin/env python3
"""VerbSphere cost ledger

Three purposes
--------------
1. `scan`      Convert run_report_*.json emitted by the pipeline into money, record into the ledger
               (rerunnable; already-recorded calls are not recorded twice)
2. `report`    Read the ledger: total spend, most expensive word, most expensive step
3. `estimate`  Estimate up front how much this run will roughly cost

Why the ledger stores unit prices itself
----------------------------------------
The pipeline records tokens, not money. And **prices change** (from 2026-10-21 the project owner
started explicitly caring about this).
So every row **pins down the unit price used at the time** -- when the price list changes later,
historical spend is not silently rewritten.

Units
-----
Amounts are always **CNY (renminbi)**; unit price = **CNY / million tokens** (same convention as
`estimate_cost()` in `src/webapp/server.py`: pt/1e6*input + ct/1e6*output).

Usage
-----
    python3 src/cost_ledger.py scan                     # scan reports -> record
    python3 src/cost_ledger.py report                   # aggregate
    python3 src/cost_ledger.py report --since 2026-10-0 # only one range
    python3 src/cost_ledger.py estimate --words light,bank
    python3 src/cost_ledger.py estimate --words light --trees 3 --budget 20
    python3 src/cost_ledger.py prices                   # current prices

    # Price went up? No code change, no yaml change -- try the new price temporarily:
    python3 src/cost_ledger.py estimate --words light --price-output 10.0
"""

from __future__ import annotations

import argparse
import glob
import json
import os
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]          # projects/verbsphere
REPORT_GLOBS = [
    "spec/smoke/*/run_report_*.json",
    "spec/smoke/*/*/run_report_*.json",
]
LEDGER = ROOT / "spec/smoke/cost_ledger.jsonl"
# The ledger is only complete from this day on: before it only a few scattered reports were kept,
# so historical totals are a lower bound.
# (2026-10-21 project owner: "forget the old stuff, just keep an eye on it from now on")
BASELINE_DAY = "2026-10-21"
PROVIDERS = ROOT / "src/generator/providers.yaml"
GEN_CONFIG = ROOT / "src/generator/config.yaml"
PROMPT_DIR = ROOT / "spec"

# ── FX rate (added 2026-10-25)─────────────────────────────────
# Some vendors quote in USD (Requesty does). Fill the price list in the **original currency**,
# and convert here.
# Why not hand-fill CNY numbers in the yaml: FX rates move, hand-converted numbers silently go
# stale, and a stale number looks exactly like a fresh one. That caused one wrong report on
# 2026-10-25.
FX_CACHE = ROOT / "spec/smoke/.fx_usd_cny.json"
FX_URL = "https://open.er-api.com/v6/latest/USD"
FX_FALLBACK = 7.10          # only used when the rate cannot be fetched at all, and always reported loudly


# ── Price list ────────────────────────────────────────────────
def _load_yaml(path: Path) -> dict:
    try:
        import yaml
    except ImportError:                              # extreme case: fall back to manual parsing
        return {}
    if not path.exists():
        return {}
    with open(path, encoding="utf-8") as f:
        return yaml.safe_load(f) or {}


def usd_cny(force: bool = False) -> tuple[float, str]:
    """USD -> CNY exchange rate. Returns (rate, source description).

    Order: today's cache -> live network -> last stale cache -> hardcoded fallback.
    When the live rate cannot be fetched this is **not silent**: the source description says so,
    and the caller is responsible for printing it.
    """
    import urllib.request

    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")

    def _cached() -> dict:
        try:
            return json.loads(FX_CACHE.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return {}

    if not force:
        c = _cached()
        if c.get("date") == today and c.get("rate"):
            return float(c["rate"]), f"today's cache ({today})"

    try:
        with urllib.request.urlopen(FX_URL, timeout=8) as r:
            data = json.loads(r.read().decode())
        rate = float(data["rates"]["CNY"])
        stamp = data.get("time_last_update_utc", "")
        FX_CACHE.parent.mkdir(parents=True, exist_ok=True)
        FX_CACHE.write_text(json.dumps(
            {"date": today, "rate": rate, "source": FX_URL, "stamp": stamp},
            ensure_ascii=False, indent=2), encoding="utf-8")
        return rate, f"live ({stamp})"
    except Exception as e:                                    # noqa: BLE001
        c = _cached()
        if c.get("rate"):
            return float(c["rate"]), f"⚠️ stale cache ({c.get('date')}, network failed: {e})"
        return FX_FALLBACK, f"⚠️ fallback constant (network failed: {e})"


def load_prices(force_fx: bool = False) -> dict[str, dict]:
    """{model_id: {"provider":…, "input":CNY/1M, "output":CNY/1M}}

    Foreign-currency quotes are converted to CNY in place, carrying the original currency,
    original price and FX rate along, so the `prices` command and ledger detail rows can
    trace back "where this number came from".
    """
    data = _load_yaml(PROVIDERS)
    out: dict[str, dict] = {}
    for pkey, pdata in (data.get("providers") or {}).items():
        cur = str(pdata.get("currency") or "CNY").upper()
        fx, fx_src = (usd_cny(force_fx) if cur == "USD" else (1.0, ""))
        for model, price in (pdata.get("pricing") or {}).items():
            if isinstance(price, dict) and "input" in price:
                out[model] = {
                    "provider": pkey,
                    "currency": cur,
                    "fx": fx,
                    "fx_src": fx_src,
                    "orig_input": float(price["input"]),
                    "orig_output": float(price["output"]),
                    "input": round(float(price["input"]) * fx, 6),
                    "output": round(float(price["output"]) * fx, 6),
                }
    return out


def default_model() -> str:
    cfg = _load_yaml(GEN_CONFIG)
    return str(((cfg.get("api") or {}).get("model")) or "deepseek-v4-pro")


def price_of(prices: dict, model: str, fallback: str) -> dict:
    """Look up the unit price for a model; if missing, **report it loudly**, never silently apply
    someone else's price.

    That is exactly where the 2026-10-25 accounting error came from: Gemini was not in the price
    list -> DeepSeek's price was quietly used -> the report said "Gemini is cheaper" when it was
    actually 5x more expensive. The numbers looked completely normal, which is what made it scary.
    """
    if model in prices:
        return {**prices[model], "exact": True}
    if fallback in prices:
        print(f"⚠️ {model} is not in the price list, tentatively estimating with the price of "
              f"{fallback} -- **the money on this row is unreliable**, please add it to "
              f"providers.yaml", file=sys.stderr)
        return {**prices[fallback], "exact": False}
    print(f"⚠️ the price list has neither {model} nor {fallback} -- this row is recorded as 0 CNY "
          f"(not free)",
          file=sys.stderr)
    return {"provider": "?", "currency": "CNY", "fx": 1.0, "fx_src": "",
            "orig_input": 0.0, "orig_output": 0.0,
            "input": 0.0, "output": 0.0, "exact": False}


def money(x: float) -> str:
    """Small amounts must stay visible -- 4 decimals when under 1 CNY."""
    return f"{x:.4f}" if abs(x) < 1 else f"{x:.2f}"


# ── Recording ─────────────────────────────────────────────────
def _seen_keys() -> tuple[set[str], set[tuple]]:
    """Calls already recorded: primary key = report path#index; plus a "content fingerprint" copy
    to prevent duplicates.

    Why a second copy (2026-11-01): copying the output directory with `--outdir` also copies the old
    run_report_*.json files, paths change -> all primary keys are new -> the same batch of calls gets
    **recorded again**. Fingerprint = start time + index + tag; copying does not change those three.
    """
    if not LEDGER.exists():
        return set(), set()
    keys, prints = set(), set()
    with open(LEDGER, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                r = json.loads(line)
                keys.add(r["key"])
                prints.add((r.get("at"), r.get("idx"), r.get("tag")))
            except (json.JSONDecodeError, KeyError):
                continue
    return keys, prints


def _norm_word(tag: str) -> str:
    """cleave_1 -> cleave (trees split off from a polysemous spelling go back to the base word)."""
    return re.sub(r"_\d+$", "", tag or "?")


def scan_reports(model_override: str | None = None, quiet: bool = False) -> dict:
    """Scan reports -> record. Returns {"new", "skipped", "cost", "files"}.

    Deliberately does not swallow exceptions for the caller (the pipeline tail calls it), but **it
    does raise** -- whether to wrap it in try is the caller's business. With quiet=True nothing is
    printed.
    """
    prices = load_prices()
    dflt = model_override or default_model()
    seen, seen_prints = _seen_keys()

    files: list[Path] = []
    for g in REPORT_GLOBS:
        files.extend(Path(p) for p in glob.glob(str(ROOT / g)))
    files = sorted(set(files))
    if not files:
        if not quiet:
            print("No run_report_*.json found -- this pipeline has not been billed for real yet.")
        return {"new": 0, "skipped": 0, "cost": 0.0, "files": 0}

    rows, skipped = [], 0
    for path in files:
        rel = str(path.relative_to(ROOT))
        try:
            report = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            print(f"⚠️ skipped (not valid JSON): {rel}")
            continue
        calls = report.get("calls") or []
        # the gate rows in the report have no model field -> fill in with the model that appears
        # most often in the same report
        models = [c.get("model") for c in calls if c.get("model")]
        rep_model = max(set(models), key=models.count) if models else dflt
        for idx, call in enumerate(calls):
            key = f"{rel}#{idx}"
            fp = (report.get("started_at") or "", idx, call.get("tag") or "?")
            if key in seen or fp in seen_prints:
                skipped += 1
                continue
            model = call.get("model") or rep_model
            p = price_of(prices, model, dflt)
            pt = int(call.get("prompt_tokens") or 0)
            ct = int(call.get("completion_tokens") or 0)
            cost = pt / 1e6 * p["input"] + ct / 1e6 * p["output"]
            rows.append({
                "key": key,
                "at": report.get("started_at") or "",
                "report": rel,
                "idx": idx,
                "tag": call.get("tag") or "?",
                "word": _norm_word(call.get("tag")),
                "step": call.get("step"),
                "stage": call.get("stage") or "",
                "attempt": call.get("attempt") or 1,
                "model": model,
                "pt": pt,
                "ct": ct,
                "pin": p["input"],
                "pout": p["output"],
                "cost": round(cost, 6),
                "pcur": p.get("currency", "CNY"),
                "fx": p.get("fx", 1.0),
                "px": p.get("exact", True),
                "prompt_ver": report.get("prompt") or "",
            })

    if rows:
        LEDGER.parent.mkdir(parents=True, exist_ok=True)
        with open(LEDGER, "a", encoding="utf-8") as f:
            for r in rows:
                f.write(json.dumps(r, ensure_ascii=False) + "\n")

    total = sum(r["cost"] for r in rows)
    if not quiet:
        print(f"📒 recorded {len(rows)} new calls, total {money(total)} CNY"
              f" (skipped {skipped} already present)")
        if rows:
            print(f"   ledger: {LEDGER.relative_to(ROOT)}")
    return {"new": len(rows), "skipped": skipped, "cost": total, "files": len(files)}


def cmd_scan(args) -> int:
    scan_reports(model_override=args.default_model)
    return 0


# ── Aggregation ───────────────────────────────────────────────
def load_ledger() -> list[dict]:
    if not LEDGER.exists():
        return []
    out = []
    with open(LEDGER, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                try:
                    out.append(json.loads(line))
                except json.JSONDecodeError:
                    continue
    return out


def _table(title: str, pairs: list[tuple[str, float, int]], total: float) -> None:
    if not pairs:
        return
    width = max(len(k) for k, _, _ in pairs)
    print(f"\n{title}")
    for name, cost, n in pairs:
        share = (cost / total * 100) if total else 0
        print(f"  {name:<{width}}  {money(cost):>10} CNY   {n:>4} calls   {share:5.1f}%")
    print(f"  {'total':<{width}}  {money(total):>10} CNY")


def cmd_report(args) -> int:
    rows = load_ledger()
    if not rows:
        print("The ledger is empty -- run `python3 src/cost_ledger.py scan` first.")
        return 0
    if args.since:
        rows = [r for r in rows if (r.get("at") or "") >= args.since]
    if args.until:
        rows = [r for r in rows if (r.get("at") or "") <= args.until + "￿"]
    if not rows:
        print(f"The ledger has records, but none in this range ({args.since or '...'} -> {args.until or '...'}).")
        return 0

    total = sum(r["cost"] for r in rows)
    pt = sum(r["pt"] for r in rows)
    ct = sum(r["ct"] for r in rows)
    print(f"💰 total spend {money(total)} CNY | {len(rows)} calls | "
          f"input {pt:,} tokens / output {ct:,} tokens")

    by_day: dict[str, list] = {}
    by_word: dict[str, list] = {}
    by_step: dict[str, list] = {}
    by_model: dict[str, list] = {}
    for r in rows:
        day = (r.get("at") or "")[:10] or "unknown"
        by_day.setdefault(day, []).append(r)
        by_word.setdefault(r.get("word") or "?", []).append(r)
        step = r.get("step")
        label = "0 gate" if step == 0 else (
            f"{step} steps" if step else "appendix · validation (no tokens)")
        by_step.setdefault(label, []).append(r)
        by_model.setdefault(r.get("model") or "?", []).append(r)

    def agg(d):  # dict[str, list[row]] -> (name, money, count) sorted by amount descending
        return sorted(((k, sum(x["cost"] for x in v), len(v)) for k, v in d.items()),
                      key=lambda t: -t[1])

    _table("📅 by day", agg(by_day), total)
    _table("📝 by word", agg(by_word), total)
    _table("🪜 by step", agg(by_step), total)
    _table("🤖 by model", agg(by_model), total)

    first = min(((r.get("at") or "")[:10] for r in rows), default="")
    if first and first < BASELINE_DAY:
        print(f"\n⚠️ records before {BASELINE_DAY} are incomplete (some reports were not kept)"
              f" -> the totals above are a **lower bound**, not all historical spend.")
        print(f"   From {BASELINE_DAY} on, every pipeline run records itself automatically; only "
              f"after that is it complete.")

    if args.detail:
        print("\nDetail (top 30 by amount, descending)")
        for r in sorted(rows, key=lambda x: -x["cost"])[:30]:
            print(f"  {r['at'][:10]}  {r['word']:<9} step{r.get('step'):<2} "
                  f"{money(r['cost']):>8} CNY  in={r['pt']:,} out={r['ct']:,}  {r['model']}")
    return 0


# ── Up-front estimation ───────────────────────────────────────
def _heuristic_tokens(text: str) -> int:
    """Rough token estimate: ASCII about 4 chars/token, CJK about 1.5 chars/token."""
    ascii_n = sum(1 for ch in text if ord(ch) < 128)
    cjk_n = len(text) - ascii_n
    return int(ascii_n / 4 + cjk_n / 1.5)


def cmd_estimate(args) -> int:
    prices = load_prices()
    dflt = default_model()
    model = args.model or dflt
    p = price_of(prices, model, dflt)
    pin = args.price_input if args.price_input is not None else p["input"]
    pout = args.price_output if args.price_output is not None else p["output"]

    words = [w.strip() for w in (args.words or "").split(",") if w.strip()]
    if not words:
        print("Give me a --words, e.g.: --words light,bank")
        return 2
    trees = args.trees or len(words)

    rows = [r for r in load_ledger() if (r.get("step") or 0) >= 1]
    per_tree = {}
    for r in rows:
        d = per_tree.setdefault(r["tag"], {"pt": 0, "ct": 0})
        d["pt"] += r["pt"]
        d["ct"] += r["ct"]

    print(f"🔮 estimate: {len(words)} words -> at {trees} trees | model {model}")
    print(f"   unit price: input {pin} CNY/1M · output {pout} CNY/1M")

    if per_tree:
        toks = list(per_tree.values())
        pts = sorted(t["pt"] for t in toks)
        cts = sorted(t["ct"] for t in toks)
        avg_pt, avg_ct = sum(pts) / len(pts), sum(cts) / len(cts)
        lo = (pts[0] / 1e6 * pin + cts[0] / 1e6 * pout) * trees
        mid = (avg_pt / 1e6 * pin + avg_ct / 1e6 * pout) * trees
        hi = (pts[-1] / 1e6 * pin + cts[-1] / 1e6 * pout) * trees
        print(f"   historical sample: {len(toks)} trees (average per tree input {avg_pt:,.0f} / output {avg_ct:,.0f})")
    else:
        prompts = sorted(PROMPT_DIR.glob(f"*{args.prompt or 'e3sharp'}*.md"))
        base = _heuristic_tokens(prompts[0].read_text(encoding="utf-8")) if prompts else 3000
        avg_pt, avg_ct = base * 6, 10000               # six steps, frozen content re-injected each step
        mid = (avg_pt / 1e6 * pin + avg_ct / 1e6 * pout) * trees
        lo, hi = mid * 0.6, mid * 1.8
        print(f"   historical sample: none (rough estimate from prompt length, wide error bar)")

    print(f"   estimate: {money(lo)} – {money(hi)} CNY, median about {money(mid)} CNY")
    if args.budget is not None:
        if mid > args.budget:
            print(f"   ⚠️ over the limit you gave, {money(args.budget)} CNY -- try --dry-run first or cut words")
        else:
            print(f"   ✅ within the limit of {money(args.budget)} CNY")
    print("   note: spellings judged to be homographs are split and produce 2–3 trees, so the real cost can be higher.")
    return 0


def cmd_prices(args) -> int:
    prices = load_prices(force_fx=getattr(args, "refresh_fx", False))
    if not prices:
        print("Cannot read the price list: src/generator/providers.yaml")
        return 1
    print("Current prices (CNY / million tokens)")
    w = max(len(m) for m in prices)
    for m, v in sorted(prices.items()):
        line = (f"  {m:<{w}}  input {v['input']:>7.3f}  output {v['output']:>7.3f}   [{v['provider']}]")
        if v["currency"] != "CNY":
            line += (f"\n  {'':<{w}}  ↳ original ${v['orig_input']:.2f} / ${v['orig_output']:.2f}"
                     f" × {v['fx']:.4f} ({v['fx_src']})")
        print(line)
    print(f"\nDefault model: {default_model()}")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="VerbSphere cost ledger")
    sub = ap.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("scan", help="scan run_report_*.json -> record")
    s.add_argument("--default-model", default=None, help="which model to use when a report names none")
    s.set_defaults(func=cmd_scan)

    r = sub.add_parser("report", help="read the ledger")
    r.add_argument("--since", default=None, help="start date YYYY-MM-DD")
    r.add_argument("--until", default=None, help="end date YYYY-MM-DD")
    r.add_argument("--detail", action="store_true", help="append the 30 most expensive calls")
    r.set_defaults(func=cmd_report)

    e = sub.add_parser("estimate", help="estimate cost before running")
    e.add_argument("--words", default="", help="comma separated, e.g. light,bank")
    e.add_argument("--trees", type=int, default=None, help="expected number of trees (default = word count)")
    e.add_argument("--model", default=None)
    e.add_argument("--prompt", default=None, help="prompt version keyword, only used to estimate length when there is no history")
    e.add_argument("--price-input", type=float, default=None)
    e.add_argument("--price-output", type=float, default=None)
    e.add_argument("--budget", type=float, default=None, help="amount limit (CNY)")
    e.set_defaults(func=cmd_estimate)

    pr = sub.add_parser("prices", help="show the current price list")
    pr.add_argument("--refresh-fx", action="store_true", help="force a fresh FX rate fetch")
    pr.set_defaults(func=cmd_prices)

    args = ap.parse_args()
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
