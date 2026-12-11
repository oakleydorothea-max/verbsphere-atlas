#!/usr/bin/env python3
"""scorer.py — 纯代码：证据 → 档位。

输入是 run_evidence.py 落盘的证据清单（LLM 只交了 verdict / source_type /
what / quote，没有交任何分数）。输出是四档之一 + 一句话理由 + 原证据数组。

铁律：
- 这里**不调用模型**。
- 这里**不产生小数点分数**。只有 未知 / 弱 / 较稳 / 稳。
- 每条档位都必须能顺着 evidence[] 回到具体说法与引文。
"""
from __future__ import annotations

import json
from typing import Iterable

import config as C


# ── 单条 evidence 的清洗 ─────────────────────────────────────
FORBIDDEN_KEYS = {"score", "confidence", "probability", "weight", "rating", "tier"}


def audit_record(rec: dict) -> list[str]:
    """检查 LLM 有没有越界（自己报分数/档位）。越界不采用，但留痕。"""
    bad = []
    for k in rec:
        if str(k).lower() in FORBIDDEN_KEYS:
            bad.append(f"越界字段 {k}")
    v = str(rec.get("verdict") or "").lower()
    if v not in C.VERDICTS:
        bad.append(f"verdict 非法：{v or '空'}")
    st = str(rec.get("source_type") or "").lower()
    if st not in C.SOURCE_STRENGTH:
        bad.append(f"source_type 非法：{st or '空'}")
    return bad


def clean_record(rec: dict) -> dict:
    """只保留允许的五个字段，其他一律丢掉（包括模型偷偷给的分数）。"""
    return {
        "id": rec.get("id"),
        "verdict": str(rec.get("verdict") or "silent").lower(),
        "source_type": str(rec.get("source_type") or "none").lower(),
        "what": " ".join(str(rec.get("what") or "").split())[:200],
        "quote": " ".join(str(rec.get("quote") or "—").split())[:200],
    }


# ── 核心：一条 claim → 档位 ──────────────────────────────────
def score_claim(claim_id: str, evs: Iterable[dict]) -> dict:
    evs = [clean_record(e) for e in evs]
    supports = [e for e in evs if e["verdict"] == "supports"]
    contradicts = [e for e in evs if e["verdict"] == "contradicts"]
    silent = [e for e in evs if e["verdict"] == "silent"]

    strengths = [C.SOURCE_STRENGTH.get(e["source_type"], 0) for e in supports]
    base = max(strengths) if strengths else 0

    strong_types = {
        e["source_type"] for e in supports
        if C.SOURCE_STRENGTH.get(e["source_type"], 0) >= C.CORROBORATION_MIN_STRENGTH
    }
    corroborated = len(strong_types) >= C.CORROBORATION_MIN_TYPES
    if corroborated and base >= C.CORROBORATION_MIN_STRENGTH:
        base = min(max(C.SOURCE_STRENGTH.values()), base + C.CORROBORATION_BONUS)

    had_contradiction = bool(contradicts)
    if had_contradiction:
        base = max(0, base - C.CONTRADICTION_PENALTY)

    tier = C.TIERS[base]

    # ── 一句话理由（只用证据说事，不吹）──────────────────────
    if not supports and not contradicts:
        reason = f"{len(evs)} 条取证全部没拿到可回溯证据（silent/none）→ 未知"
    elif not supports and contradicts:
        reason = (f"有 {len(contradicts)} 条反证、无支持证据"
                  f"（{contradicts[0]['source_type']}）→ {tier}")
    else:
        best = max(supports, key=lambda e: C.SOURCE_STRENGTH.get(e["source_type"], 0))
        reason = (f"最强证据为 {best['source_type']}"
                  f"（{best['what'][:40] or '未说明'}）")
        if corroborated:
            reason += f"，另有 {len(strong_types) - 1} 类强证据互证"
        if had_contradiction:
            reason += f"，但有 {len(contradicts)} 条反证（{contradicts[0]['source_type']}）降一档"
        reason += f" → {tier}"

    return {
        "id": claim_id,
        "tier": tier,
        "reason": reason,
        "support_count": len(supports),
        "contradict_count": len(contradicts),
        "silent_count": len(silent),
        "strong_types": sorted(strong_types),
        "had_contradiction": had_contradiction,
        "evidence": evs,
    }


# ── 整棵树：分 scope 汇总 ────────────────────────────────────
def _min_tier(rows: list[dict], extra_penalty: bool = False) -> str:
    if not rows:
        return "未知"
    lvl = min(C.LEVEL[r["tier"]] for r in rows)
    if extra_penalty and any(r["had_contradiction"] for r in rows):
        lvl = max(0, lvl - 1)
    return C.TIERS[lvl]


def score_tree(claims: list[dict], evidence_by_id: dict[str, list[dict]]) -> dict:
    scored = []
    missing = []
    for c in claims:
        evs = evidence_by_id.get(c["id"])
        if not evs:
            missing.append(c["id"])
            evs = []
        row = score_claim(c["id"], evs)
        row.update({"kind": c["kind"], "text": c["text"], "ref": c["ref"],
                    "falsification": c.get("falsification", "")})
        scored.append(row)

    def rows(pred):
        return [r for r in scored if pred(r)]

    chain = rows(lambda r: r["id"].startswith("C-stage") or r["ref"].startswith("phonology_orthography"))
    network_edges = rows(lambda r: r["ref"].startswith("network.edges"))
    root = rows(lambda r: r["kind"] == "root")
    borrow = rows(lambda r: r["kind"] == "borrow")
    hyps = rows(lambda r: r["kind"] == "hyp")
    sem = rows(lambda r: r["kind"] == "sem")
    cogs = rows(lambda r: r["kind"] == "cognate")

    chain_tier = _min_tier(chain, extra_penalty=True)

    core = root + chain + borrow
    overall_lvl = min((C.LEVEL[r["tier"]] for r in core), default=0)
    if any(r["had_contradiction"] for r in core):
        overall_lvl = max(0, overall_lvl - 1)
    overall = C.TIERS[overall_lvl]

    dist: dict[str, int] = {t: 0 for t in C.TIERS}
    for r in scored:
        dist[r["tier"]] += 1

    return {
        "claims": scored,
        "scopes": {
            "root": _min_tier(root),
            "chain": chain_tier,
            "overall": overall,
            "borrow": _min_tier(borrow),
            "network_edges": {r["id"]: r["tier"] for r in network_edges},
            "semantic": _min_tier(sem),
            "cognates": _min_tier(cogs),
            "hypotheses": {r["id"]: r["tier"] for r in hyps},
        },
        "distribution": dist,
        "missing_evidence_ids": missing,
    }


if __name__ == "__main__":
    import sys
    claims = json.loads(open(sys.argv[1], encoding="utf-8").read())
    ev = json.loads(open(sys.argv[2], encoding="utf-8").read())
    print(json.dumps(score_tree(claims, ev), ensure_ascii=False, indent=1))
