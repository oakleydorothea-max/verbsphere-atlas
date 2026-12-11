#!/usr/bin/env python3
"""VerbSphere 评估器 — 对照 ground truth 给生成输出打分."""
import json, os, sys, yaml
from pathlib import Path

SCRIPT_DIR = Path(__file__).parent
GT_DIR = SCRIPT_DIR / "ground_truth"
PROJECT_DIR = SCRIPT_DIR.parent.parent  # evaluate → src → verbsphere
OUTPUT_DIR = PROJECT_DIR / "src" / "generator" / "output"


def load_ground_truth(root_id: str) -> dict | None:
    path = GT_DIR / f"{root_id}.yaml"
    if path.exists():
        with open(path) as f:
            return yaml.safe_load(f)
    # Try matching just the root form
    for fpath in GT_DIR.glob("*.yaml"):
        with open(fpath) as f:
            gt = yaml.safe_load(f)
        if gt.get("root_id") == root_id:
            return gt
    return None


def load_generated(root_id: str) -> dict | None:
    """Load latest generated JSON for a root_id."""
    files = sorted(OUTPUT_DIR.glob(f"{root_id}_v4_*.json"), reverse=True)
    if files:
        with open(files[0]) as f:
            return json.load(f)
    return None


def score_pie(generated: dict, gt: dict) -> dict:
    """Score PIE root accuracy."""
    root = generated.get("root", {})
    gen_pie = root.get("root_pie")
    gen_gloss = root.get("root_pie_gloss")
    exp_pie = gt["pie"]["expected"]
    exp_gloss = gt["pie"].get("expected_gloss")

    score = 0
    max_score = 2
    details = []

    # Null check
    if exp_pie is None:
        if gen_pie is None:
            score += 2
            details.append("✅ PIE 正确为 null")
        else:
            details.append(f"❌ PIE 应为 null，实际输出: {gen_pie}")
        return {"score": score, "max": max_score, "details": details, "verdict": "PASS" if score == max_score else "FAIL"}

    # Value check
    if gen_pie and exp_pie and gen_pie.strip("*") == exp_pie.strip("*"):
        score += 1
        details.append(f"✅ PIE 根匹配: {gen_pie}")
    elif gen_pie and exp_pie:
        # Partial match — same consonants
        gen_clean = gen_pie.replace("*","").replace("(","").replace(")","")
        exp_clean = exp_pie.replace("*","").replace("(","").replace(")","")
        if gen_clean[:4] == exp_clean[:4]:
            score += 0.5
            details.append(f"⚠️ PIE 近似匹配: {gen_pie} vs {exp_pie}")
        else:
            details.append(f"❌ PIE 不匹配: {gen_pie} vs {exp_pie}")

    if gen_gloss and exp_gloss:
        if gen_gloss.lower() in exp_gloss.lower() or exp_gloss.lower() in gen_gloss.lower():
            score += 1
            details.append(f"✅ PIE 释义匹配: {gen_gloss}")
        else:
            details.append(f"⚠️ PIE 释义不完全匹配: {gen_gloss} vs {exp_gloss}")
    elif gen_gloss and not exp_gloss:
        score += 1
        details.append(f"   PIE 释义: {gen_gloss} (GT 未标注)")

    return {"score": score, "max": max_score, "details": details, "verdict": "PASS" if score >= max_score * 0.75 else "FAIL"}


def score_evolution(generated: dict, gt: dict) -> dict:
    """Score evolution chain accuracy."""
    evo = generated.get("data", {}).get("full_evolution_chain", [])
    expected = gt.get("evolution_chain", {}).get("expected_steps", [])
    min_steps = gt.get("evolution_chain", {}).get("check_min_steps", len(expected))

    score = 0
    max_score = len(expected)
    details = []

    gen_forms = {s.get("word_form", "").lower() for s in evo}
    gen_langs = {s.get("language", "").lower() for s in evo}

    for exp in expected:
        exp_form = exp["word_form"].lower()
        exp_lang = exp["language"].lower()
        if exp_form in gen_forms or exp_lang in gen_langs:
            score += 1
            details.append(f"✅ {exp['language']} {exp['word_form']} 出现在演化链中")
        else:
            details.append(f"❌ 缺少: {exp['language']} {exp['word_form']}")

    if len(evo) < min_steps:
        details.append(f"⚠️ 演化链只有 {len(evo)} 步，期望 ≥ {min_steps}")

    return {"score": score, "max": max_score, "details": details, "verdict": "PASS" if score >= max_score * 0.6 else "FAIL"}


def score_cognates(generated: dict, gt: dict) -> dict:
    """Score cognate accuracy."""
    cog_data = gt.get("cognates", {})
    required = cog_data.get("required", [])
    forbidden = cog_data.get("forbidden", [])
    max_missing = cog_data.get("max_missing", 1)

    all_cognates = generated.get("data", {}).get("all_cognates", [])
    gen_words = {c.get("word", "").lower() for c in all_cognates}
    # Also check data.word_family (plain word list)
    wf_plain = generated.get("data", {}).get("word_family", [])
    gen_words.update(w.lower() for w in wf_plain if isinstance(w, str))
    # Also check evidence.word_family (detailed entries)
    wf_detailed = generated.get("evidence", {}).get("word_family", [])
    gen_words.update(w.get("word", "").lower() for w in wf_detailed)

    score = 0
    max_score = len(required)
    details = []

    for req in required:
        if req["word"].lower() in gen_words:
            score += 1
            details.append(f"✅ {req['word']} 在输出中")
        else:
            details.append(f"❌ 缺少: {req['word']} ({req.get('relationship','')})")

    for fb in forbidden:
        if fb["word"].lower() in gen_words:
            details.append(f"⚠️ 禁止但出现: {fb['word']} — {fb.get('note','')}")

    # Check if too many missing
    missing = max_score - score
    if missing > max_missing:
        details.append(f"❌ 缺失过多: {missing}/{max_score}, 允许最多 {max_missing}")

    return {"score": score, "max": max_score, "details": details, "verdict": "PASS" if missing <= max_missing else "FAIL"}


def evaluate(root_id: str) -> dict:
    """Run full evaluation for a root_id."""
    gt = load_ground_truth(root_id)
    gen = load_generated(root_id)

    if not gt:
        return {"root_id": root_id, "status": "NO_GROUND_TRUTH"}
    if not gen:
        return {"root_id": root_id, "status": "NO_GENERATED_DATA"}

    pie = score_pie(gen, gt)
    evo = score_evolution(gen, gt)
    cog = score_cognates(gen, gt)

    total_score = pie["score"] + evo["score"] + cog["score"]
    total_max = pie["max"] + evo["max"] + cog["max"]

    return {
        "root_id": root_id,
        "status": "OK",
        "scores": {
            "pie": pie,
            "evolution": evo,
            "cognates": cog,
        },
        "total": f"{total_score}/{total_max}",
        "pct": round(total_score / total_max * 100, 1) if total_max > 0 else 0,
    }


def main():
    args = sys.argv[1:]
    if not args:
        # Evaluate all roots that have ground truth
        root_ids = [p.stem for p in GT_DIR.glob("*.yaml")]
    else:
        root_ids = args

    if not root_ids:
        print("❌ 没有可评估的词根。先创建 ground_truth/*.yaml")
        return

    print(f"{'='*60}")
    print(f"🔍 VerbSphere 评估 — {len(root_ids)} 个词根")
    print(f"{'='*60}\n")

    total_pct = 0
    for rid in root_ids:
        result = evaluate(rid)
        if result["status"] != "OK":
            print(f"⚠️ {rid}: {result['status']}")
            continue

        s = result["scores"]
        print(f"▶ {rid}")
        print(f"  PIE:     {s['pie']['verdict']:5s} ({s['pie']['score']}/{s['pie']['max']})")
        print(f"  演化链:  {s['evolution']['verdict']:5s} ({s['evolution']['score']}/{s['evolution']['max']})")
        print(f"  同源词:  {s['cognates']['verdict']:5s} ({s['cognates']['score']}/{s['cognates']['max']})")
        print(f"  📊 总分: {result['total']} ({result['pct']}%)")
        
        # Show failures
        for cat in ["pie", "evolution", "cognates"]:
            if s[cat]["verdict"] == "FAIL":
                for d in s[cat]["details"]:
                    if d.startswith("❌") or d.startswith("⚠️"):
                        print(f"    {d}")
        print()
        total_pct += result["pct"]

    if len(root_ids) > 1:
        avg = total_pct / len([r for r in root_ids if evaluate(r)["status"]=="OK"])
        print(f"📊 平均得分: {avg:.1f}%")


if __name__ == "__main__":
    main()
