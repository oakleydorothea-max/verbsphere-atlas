#!/usr/bin/env python3
"""VerbSphere 花销记账（cost ledger）

三个用途
--------
1. `scan`      把管线吐出来的 run_report_*.json 折算成钱，记进总账（可重复跑，不重复记）
2. `report`    看总账：一共花了多少、哪个词最贵、哪一步最贵
3. `estimate`  跑之前先算「这次大概要花多少」

为什么账本要自己存单价
----------------------
管线只记 token，不记钱。而**价格是会变的**（2026-10-21 起 项目负责人 明确开始关心这件事）。
所以每一行都**把当时用的单价一起钉下来** —— 以后价目表改了，历史花销不会被偷偷改写。

单位
----
金额一律 **元（人民币）**；单价 = **元 / 百万 token**（与 `src/webapp/server.py` 的
`estimate_cost()` 同一口径：pt/1e6*input + ct/1e6*output）。

用法
----
    python3 src/cost_ledger.py scan                     # 扫报告 → 记账
    python3 src/cost_ledger.py report                   # 汇总
    python3 src/cost_ledger.py report --since 2026-10-0 # 只看某段
    python3 src/cost_ledger.py estimate --words light,bank
    python3 src/cost_ledger.py estimate --words light --trees 3 --budget 20
    python3 src/cost_ledger.py prices                   # 看现价

    # 涨价了？不改代码、不改 yaml，临时按新价试算：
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
# 从这天起账本才算完整：之前只有零星几份报告留档，历史总额是下界。
# （2026-10-21 项目负责人: 「以前的就不管了，从今往后的注意就行」）
BASELINE_DAY = "2026-10-21"
PROVIDERS = ROOT / "src/generator/providers.yaml"
GEN_CONFIG = ROOT / "src/generator/config.yaml"
PROMPT_DIR = ROOT / "spec"

# ── 汇率（2026-10-25 加）────────────────────────────────────
# 有些厂商按美元报价（Requesty 就是）。价目表里照**原币种**填，在这里折算。
# 为什么不在 yaml 里手填人民币：汇率会动，手换算出来的数会悄悄过期，
# 而且过期的数看起来和新鲜的长得一模一样。2026-10-25 就因为这个错报过一次账。
FX_CACHE = ROOT / "spec/smoke/.fx_usd_cny.json"
FX_URL = "https://open.er-api.com/v6/latest/USD"
FX_FALLBACK = 7.10          # 只在完全拿不到汇率时用，且一定大声报出来


# ── 价目表 ────────────────────────────────────────────────
def _load_yaml(path: Path) -> dict:
    try:
        import yaml
    except ImportError:                              # 极端情况下退化成手工解析
        return {}
    if not path.exists():
        return {}
    with open(path, encoding="utf-8") as f:
        return yaml.safe_load(f) or {}


def usd_cny(force: bool = False) -> tuple[float, str]:
    """美元→人民币汇率。返回 (汇率, 来源说明)。

    顺序：当天缓存 → 联网实时 → 上一条旧缓存 → 硬编码兜底。
    取不到实时汇率时**不静默**：来源说明里会写明，调用方负责打印出来。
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
            return float(c["rate"]), f"今日缓存（{today}）"

    try:
        with urllib.request.urlopen(FX_URL, timeout=8) as r:
            data = json.loads(r.read().decode())
        rate = float(data["rates"]["CNY"])
        stamp = data.get("time_last_update_utc", "")
        FX_CACHE.parent.mkdir(parents=True, exist_ok=True)
        FX_CACHE.write_text(json.dumps(
            {"date": today, "rate": rate, "source": FX_URL, "stamp": stamp},
            ensure_ascii=False, indent=2), encoding="utf-8")
        return rate, f"实时（{stamp}）"
    except Exception as e:                                    # noqa: BLE001
        c = _cached()
        if c.get("rate"):
            return float(c["rate"]), f"⚠️ 旧缓存（{c.get('date')}，联网失败：{e}）"
        return FX_FALLBACK, f"⚠️ 兜底常量（联网失败：{e}）"


def load_prices(force_fx: bool = False) -> dict[str, dict]:
    """{model_id: {"provider":…, "input":元/1M, "output":元/1M}}

    外币报价在这里就地折成元，并把原币种/原价/汇率一起带上，
    方便 `prices` 命令和账本明细回查「这个数是怎么来的」。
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
    """按模型取单价；取不到就**大声报**，绝不静默套用别人的价。

    2026-10-25 的账错就错在这里：Gemini 不在价目表里 → 悄悄套了 DeepSeek 的价
    → 报出来「Gemini 更便宜」，实际贵 5 倍多。数字看起来完全正常，所以才可怕。
    """
    if model in prices:
        return {**prices[model], "exact": True}
    if fallback in prices:
        print(f"⚠️ 价目表里没有 {model}，暂按 {fallback} 的价估算 —— "
              f"**这一行的钱不可信**，请补 providers.yaml", file=sys.stderr)
        return {**prices[fallback], "exact": False}
    print(f"⚠️ 价目表里既没有 {model} 也没有 {fallback} —— 这一行记 0 元（不是免费）",
          file=sys.stderr)
    return {"provider": "?", "currency": "CNY", "fx": 1.0, "fx_src": "",
            "orig_input": 0.0, "orig_output": 0.0,
            "input": 0.0, "output": 0.0, "exact": False}


def money(x: float) -> str:
    """小金额也要看得见 —— 小于 1 元时给 4 位小数。"""
    return f"{x:.4f}" if abs(x) < 1 else f"{x:.2f}"


# ── 记账 ──────────────────────────────────────────────────
def _seen_keys() -> tuple[set[str], set[tuple]]:
    """已记过的调用：主键 = 报告路径#序号；另有一份「内容指纹」防重复。

    为什么要有第二份（2026-11-01）：`--outdir` 复制产物目录时会把旧的
    run_report_*.json 一起复制过去，路径变了 → 主键全是新的 → 同一批调用
    被**再记一遍**。指纹 = 起始时间 + 序号 + tag，复制不改这三样。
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
    """cleave_1 → cleave（多义拆分出来的树归回原词）。"""
    return re.sub(r"_\d+$", "", tag or "?")


def scan_reports(model_override: str | None = None, quiet: bool = False) -> dict:
    """扫报告 → 记账。返回 {"new", "skipped", "cost", "files"}。

    刻意不抛异常给调用方用（管线尾巴要调它），但**它自己会抛**——
    包不包 try 是调用方的事。看见 quiet=True 就不打印。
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
            print("没找到 run_report_*.json —— 这条管线还没跑过真账单。")
        return {"new": 0, "skipped": 0, "cost": 0.0, "files": 0}

    rows, skipped = [], 0
    for path in files:
        rel = str(path.relative_to(ROOT))
        try:
            report = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            print(f"⚠️ 跳过（不是合法 JSON）: {rel}")
            continue
        calls = report.get("calls") or []
        # 报告里闸门那几条没有 model 字段 → 用同一份报告里出现最多的模型补上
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
        print(f"📒 新记 {len(rows)} 条调用，合计 {money(total)} 元"
              f"（已存在跳过 {skipped} 条）")
        if rows:
            print(f"   账本：{LEDGER.relative_to(ROOT)}")
    return {"new": len(rows), "skipped": skipped, "cost": total, "files": len(files)}


def cmd_scan(args) -> int:
    scan_reports(model_override=args.default_model)
    return 0


# ── 汇总 ──────────────────────────────────────────────────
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
        print(f"  {name:<{width}}  {money(cost):>10} 元   {n:>4} 次   {share:5.1f}%")
    print(f"  {'合计':<{width}}  {money(total):>10} 元")


def cmd_report(args) -> int:
    rows = load_ledger()
    if not rows:
        print("账本是空的 —— 先跑 `python3 src/cost_ledger.py scan`。")
        return 0
    if args.since:
        rows = [r for r in rows if (r.get("at") or "") >= args.since]
    if args.until:
        rows = [r for r in rows if (r.get("at") or "") <= args.until + "￿"]
    if not rows:
        print(f"账本里有记录，但这个区间（{args.since or '…'} → {args.until or '…'}）没有。")
        return 0

    total = sum(r["cost"] for r in rows)
    pt = sum(r["pt"] for r in rows)
    ct = sum(r["ct"] for r in rows)
    print(f"💰 总花销 {money(total)} 元 ｜ {len(rows)} 次调用 ｜ "
          f"输入 {pt:,} tokens ／ 输出 {ct:,} tokens")

    by_day: dict[str, list] = {}
    by_word: dict[str, list] = {}
    by_step: dict[str, list] = {}
    by_model: dict[str, list] = {}
    for r in rows:
        day = (r.get("at") or "")[:10] or "未知"
        by_day.setdefault(day, []).append(r)
        by_word.setdefault(r.get("word") or "?", []).append(r)
        step = r.get("step")
        label = "0 闸门" if step == 0 else (
            f"{step} 步" if step else "附录·校验（无 token）")
        by_step.setdefault(label, []).append(r)
        by_model.setdefault(r.get("model") or "?", []).append(r)

    def agg(d):  # dict[str, list[row]] → 按金额降序的 (名, 钱, 次数)
        return sorted(((k, sum(x["cost"] for x in v), len(v)) for k, v in d.items()),
                      key=lambda t: -t[1])

    _table("📅 按天", agg(by_day), total)
    _table("📝 按词", agg(by_word), total)
    _table("🪜 按步骤", agg(by_step), total)
    _table("🤖 按模型", agg(by_model), total)

    first = min(((r.get("at") or "")[:10] for r in rows), default="")
    if first and first < BASELINE_DAY:
        print(f"\n⚠️ {BASELINE_DAY} 之前的记录不全（部分报告没留档）"
              f"→ 上面的总额是**下界**，不是全部历史花费。")
        print(f"   从 {BASELINE_DAY} 起每次跑完管线会自动记账，那之后才是完整的。")

    if args.detail:
        print("\n明细（金额降序前 30）")
        for r in sorted(rows, key=lambda x: -x["cost"])[:30]:
            print(f"  {r['at'][:10]}  {r['word']:<9} 步{r.get('step'):<2} "
                  f"{money(r['cost']):>8} 元  in={r['pt']:,} out={r['ct']:,}  {r['model']}")
    return 0


# ── 事前估算 ──────────────────────────────────────────────
def _heuristic_tokens(text: str) -> int:
    """粗估 token：ASCII 约 4 字符/token，中日韩约 1.5 字符/token。"""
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
        print("给个 --words，比如：--words light,bank")
        return 2
    trees = args.trees or len(words)

    rows = [r for r in load_ledger() if (r.get("step") or 0) >= 1]
    per_tree = {}
    for r in rows:
        d = per_tree.setdefault(r["tag"], {"pt": 0, "ct": 0})
        d["pt"] += r["pt"]
        d["ct"] += r["ct"]

    print(f"🔮 估算：{len(words)} 个词 → 按 {trees} 棵树算 ｜ 模型 {model}")
    print(f"   单价：输入 {pin} 元/1M · 输出 {pout} 元/1M")

    if per_tree:
        toks = list(per_tree.values())
        pts = sorted(t["pt"] for t in toks)
        cts = sorted(t["ct"] for t in toks)
        avg_pt, avg_ct = sum(pts) / len(pts), sum(cts) / len(cts)
        lo = (pts[0] / 1e6 * pin + cts[0] / 1e6 * pout) * trees
        mid = (avg_pt / 1e6 * pin + avg_ct / 1e6 * pout) * trees
        hi = (pts[-1] / 1e6 * pin + cts[-1] / 1e6 * pout) * trees
        print(f"   历史样本：{len(toks)} 棵树（每棵平均 输入 {avg_pt:,.0f} / 输出 {avg_ct:,.0f}）")
    else:
        prompts = sorted(PROMPT_DIR.glob(f"*{args.prompt or 'e3sharp'}*.md"))
        base = _heuristic_tokens(prompts[0].read_text(encoding="utf-8")) if prompts else 3000
        avg_pt, avg_ct = base * 6, 10000               # 六步，每步把冻结内容重新注入
        mid = (avg_pt / 1e6 * pin + avg_ct / 1e6 * pout) * trees
        lo, hi = mid * 0.6, mid * 1.8
        print(f"   历史样本：无（按 prompt 篇幅粗估，误差大）")

    print(f"   预计：{money(lo)} – {money(hi)} 元，中位约 {money(mid)} 元")
    if args.budget is not None:
        if mid > args.budget:
            print(f"   ⚠️ 超过你给的上限 {money(args.budget)} 元 —— 建议先 --dry-run 或减词")
        else:
            print(f"   ✅ 在上限 {money(args.budget)} 元以内")
    print("   注：同形异源被判拆分的词会生成 2–3 棵，实际可能比这个高。")
    return 0


def cmd_prices(args) -> int:
    prices = load_prices(force_fx=getattr(args, "refresh_fx", False))
    if not prices:
        print("读不到价目表：src/generator/providers.yaml")
        return 1
    print("现价（元 / 百万 token）")
    w = max(len(m) for m in prices)
    for m, v in sorted(prices.items()):
        line = (f"  {m:<{w}}  输入 {v['input']:>7.3f}  输出 {v['output']:>7.3f}   [{v['provider']}]")
        if v["currency"] != "CNY":
            line += (f"\n  {'':<{w}}  ↳ 原价 ${v['orig_input']:.2f} / ${v['orig_output']:.2f}"
                     f" × {v['fx']:.4f}（{v['fx_src']}）")
        print(line)
    print(f"\n默认模型：{default_model()}")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="VerbSphere 花销记账")
    sub = ap.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("scan", help="扫 run_report_*.json → 记账")
    s.add_argument("--default-model", default=None, help="报告里没写模型时用哪个")
    s.set_defaults(func=cmd_scan)

    r = sub.add_parser("report", help="看总账")
    r.add_argument("--since", default=None, help="起始日期 YYYY-MM-DD")
    r.add_argument("--until", default=None, help="结束日期 YYYY-MM-DD")
    r.add_argument("--detail", action="store_true", help="附最贵的 30 次调用")
    r.set_defaults(func=cmd_report)

    e = sub.add_parser("estimate", help="跑之前估算花费")
    e.add_argument("--words", default="", help="逗号分隔，如 light,bank")
    e.add_argument("--trees", type=int, default=None, help="预计几棵树（默认=词数）")
    e.add_argument("--model", default=None)
    e.add_argument("--prompt", default=None, help="prompt 版本关键词，仅无历史时用于估长度")
    e.add_argument("--price-input", type=float, default=None)
    e.add_argument("--price-output", type=float, default=None)
    e.add_argument("--budget", type=float, default=None, help="金额上限（元）")
    e.set_defaults(func=cmd_estimate)

    pr = sub.add_parser("prices", help="看现价表")
    pr.add_argument("--refresh-fx", action="store_true", help="强制重新拉汇率")
    pr.set_defaults(func=cmd_prices)

    args = ap.parse_args()
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
