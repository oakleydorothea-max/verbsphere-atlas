#!/usr/bin/env python3
"""Generate display data + manifest from v6.2 generator output.

Reads the word-centric pipeline (src/generator/words/*.json + roots/*.json) and
produces the artifacts the static display consumes:

  data/<word_id>.json   — copy of each v6.2 word entry
  data/_roots.json      — summary of every root file (feeds the root drawer)
  manifest.json         — word list for the display index

Run after generating new word entries:
  python3 build_manifest.py
"""
import json
import shutil
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent           # src/display
PROJECT_DIR = SCRIPT_DIR.parent.parent                  # verbsphere
WORDS_DIR = PROJECT_DIR / "src" / "generator" / "words"
ROOTS_DIR = PROJECT_DIR / "src" / "generator" / "roots"
DATA_DIR = SCRIPT_DIR / "data"


def load_json(p: Path):
    return json.loads(p.read_text(encoding="utf-8"))


def main():
    DATA_DIR.mkdir(parents=True, exist_ok=True)

    # 1. Clean stale v4 build artifacts (safe — they are regenerated outputs)
    for old in DATA_DIR.glob("*_v4_*.json"):
        old.unlink()

    # 2. Copy each v6.2 word entry into data/, collect manifest rows
    words = []
    for wf in sorted(WORDS_DIR.glob("*.json")):
        try:
            entry = load_json(wf)
        except (json.JSONDecodeError, OSError):
            continue
        if not isinstance(entry, dict) or "word" not in entry:
            continue

        wid = entry.get("word_id") or wf.stem
        shutil.copy2(wf, DATA_DIR / f"{wid}.json")

        w = entry.get("word", {})
        meta = entry.get("meta", {})
        label = entry.get("story", {}).get("label", {})
        cards = entry.get("story", {}).get("narrative", {}).get("cards", [])
        roots_ref = entry.get("roots", [])

        words.append({
            "word_id": wid,
            "spelling": w.get("spelling", wid),
            "pos": w.get("pos", ""),
            "gloss": w.get("gloss", ""),
            "label": label.get("main", ""),
            "sub": label.get("sub", ""),
            "word_level": meta.get("word_level", "?"),
            "publishing_level": meta.get("publishing_level", "?"),
            "card_count": len(cards),
            "root_ids": [r.get("root_id") for r in roots_ref if isinstance(r, dict)],
            "generated_at": meta.get("generated_at", ""),
            "file": f"{wid}.json",
        })

    # 3. Build roots summary (for the root drawer)
    roots_summary = {}
    for rf in sorted(ROOTS_DIR.glob("*.json")):
        try:
            root = load_json(rf)
        except (json.JSONDecodeError, OSError):
            continue
        if not isinstance(root, dict):
            continue
        rid = root.get("root_id") or rf.stem
        roots_summary[rid] = {
            "root_id": rid,
            "root_form": root.get("root_form", ""),
            "root_gloss": root.get("root_gloss", ""),
            "root_language": root.get("root_language", ""),
            "root_language_code": root.get("root_language_code", ""),
            "root_pie": root.get("root_pie"),
            "root_pie_gloss": root.get("root_pie_gloss"),
            "shared_upstream": root.get("shared_upstream", []),
            "notes": root.get("notes", ""),
        }
    (DATA_DIR / "_roots.json").write_text(
        json.dumps(roots_summary, ensure_ascii=False, indent=2), encoding="utf-8")

    # 4. Write manifest (newest first)
    words.sort(key=lambda x: x.get("generated_at") or "", reverse=True)
    (SCRIPT_DIR / "manifest.json").write_text(
        json.dumps(words, ensure_ascii=False, indent=2), encoding="utf-8")

    print(f"✅ Manifest: {len(words)} words, {len(roots_summary)} roots")
    for wd in words:
        print(f"  {wd['word_id']:20s} [{wd['word_level']}] {wd['spelling']:12s} — {wd['label'][:36]}")


if __name__ == "__main__":
    main()
