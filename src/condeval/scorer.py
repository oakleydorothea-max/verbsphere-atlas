#!/usr/bin/env python3
"""scorer.py — pure code: evidence → tier.

Input is the evidence list written to disk by run_evidence.py (the LLM handed
over verdict / source_type / what / quote only, no scores). Output is one of the
four tiers + a one-line reason + the original evidence array.

Hard rules:
- **no model calls** here.
- **no decimal scores** here. Only the four tier labels:
  未知 (unknown) / 弱 (weak) / 较稳 (fairly solid) / 稳 (solid).
- every tier must be traceable through evidence[] back to a concrete statement
  and quote.
"""
from __future__ import annotations

import json
from typing import Iterable

import config as C


# ── cleaning a single evidence record ────────────────────────
FORBIDDEN_KEYS = {"score", "confidence", "probability", "weight", "rating", "tier"}


def audit_record(rec: dict) -> list[str]:
    """Check whether the LLM stepped out of bounds (reporting its own score/tier). Out-of-bounds values are not used, but are logged."""
    bad = []
    for k in rec:
        if str(k).lower() in FORBIDDEN_KEYS:
            bad.append(f"out-of-bounds field {k}")
    v = str(rec.get("verdict") or "").lower()
    if v not in C.VERDICTS:
        bad.append(f"invalid verdict: {v or 'empty'}")
    st = str(rec.get("source_type") or "").lower()
    if st not in C.SOURCE_STRENGTH:
        bad.append(f"invalid source_type: {st or 'empty'}")
    return bad


def clean_record(rec: dict) -> dict:
    """Keep only the five allowed fields; drop everything else (including scores the model sneaked in)."""
    return {
        "id": rec.get("id"),
        "verdict": str(rec.get("verdict") or "silent").lower(),
        "source_type": str(rec.get("source_type") or "none").lower(),
        "what": " ".join(str(rec.get("what") or "").split())[:200],
        "quote": " ".join(str(rec.get("quote") or "—").split())[:200],
    }


# ── core: one claim → tier ──────────────────────────────────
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

    # ── one-line reason (evidence only, no inflation)──────────
    if not supports and not contradicts:
        reason = f"{len(evs)} evidence records produced nothing traceable (silent/none) → 未知"
    elif not supports and contradicts:
        reason = (f"only refuting evidence: {len(contradicts)} contradicting records, no support"
                  f" ({contradicts[0]['source_type']}) → {tier}")
    else:
        best = max(supports, key=lambda e: C.SOURCE_STRENGTH.get(e["source_type"], 0))
        reason = (f"strongest evidence is {best['source_type']}"
                  f"({best['what'][:40] or 'unspecified'})")
        if corroborated:
            reason += f", plus {len(strong_types) - 1} more strong types corroborating"
        if had_contradiction:
            reason += f", but {len(contradicts)} contradicting records ({contradicts[0]['source_type']}) drop it one tier"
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


# ── whole tree: aggregate per scope ─────────────────────────
# tier labels stay in the project's working language: they appear in saved reports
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
