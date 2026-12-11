#!/usr/bin/env python3
"""A/B test: original E3 vs sharpened E3 (name-each-term), same model.

Runs deepseek-v4-pro on 'actually' twice, differing ONLY in the E3 wording.
Outputs to spec/smoke/actually_v05_{tag}.json + rendered md, so the
existing actually_v04.json baseline is never overwritten.
"""
import argparse
import json
from pathlib import Path

import smoke_v03 as S


def run(prompt_file, tag, word="actually", pos="adverb"):
    api_key, meta = S.load_profile()
    template = Path(prompt_file).read_text(encoding="utf-8")
    system = template.replace("{word}", word).replace("{pos}", pos)

    print(f"🚀 A/B [{tag}] prompt={Path(prompt_file).name} model={meta['model_id']}", flush=True)
    content, usage = S.call_llm(
        api_key, meta, system,
        f"Generate the v0.3 research-article JSON for {word}. Return only the JSON object.",
        max_tokens=48000,
    )
    entry = S.extract_json(content)
    errors, warnings = S.validate(entry)
    md = S.render_md(entry)
    wc = S.word_count(md)

    S.SMOKE_DIR.mkdir(parents=True, exist_ok=True)
    jp = S.SMOKE_DIR / f"{word}_v05_{tag}.json"
    mp = S.SMOKE_DIR / f"{word}_v05_{tag}_rendered.md"
    jp.write_text(json.dumps(entry, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    mp.write_text(md + "\n", encoding="utf-8")

    print(f"\n=== [{tag}] DONE model={meta['model_id']} wc={wc} errors={len(errors)} warnings={len(warnings)} ===", flush=True)
    print(f"    JSON={jp}", flush=True)
    for e in errors:
        print(f"    ❌ {e}", flush=True)

    # print the cross_disciplinary section — the exact thing E3 governs
    cd = entry.get("cross_disciplinary", {})
    blocks = cd.get("blocks", []) if isinstance(cd.get("blocks"), list) else []
    print(f"\n    --- [{tag}] cross_disciplinary blocks={len(blocks)} ---", flush=True)
    for b in blocks:
        print(f"    ### {b.get('title','')}", flush=True)
        print("    " + b.get("prose", "").replace("\n", "\n    ")[:2200], flush=True)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--prompt", required=True)
    ap.add_argument("--tag", required=True)
    a = ap.parse_args()
    run(a.prompt, a.tag)
