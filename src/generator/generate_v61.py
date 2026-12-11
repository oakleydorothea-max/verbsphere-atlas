#!/usr/bin/env python3
"""VerbSphere v6.2 word-entry generator (word-centric, replaces deprecated v5.3/v4 flow).

Reads the v6.2 story-engine prompt, fills its placeholders from a ground-truth
root file (roots/<root_id>.json), calls the DeepSeek profile, validates the
result against schema-v6.2, and writes words/<word_id>.json.

This module is dual-purpose:
  * CLI —    python generate_v61.py word --word spirit --root lat-spirare
  * Library — imported by src/webapp/server.py (the /api/generate route).

Usage (CLI):
  python generate_v61.py word --word spirit --root lat-spirare
  python generate_v61.py word --word salient --root lat-salire
  python generate_v61.py word --word pace_1 --spelling pace --disamb "step" --root lat-passus
"""
import argparse
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

from cryptography.fernet import Fernet
import requests

GENERATOR_DIR = Path(__file__).resolve().parent
WEBAPP_DIR = GENERATOR_DIR.parent / "webapp"
SPEC_DIR = GENERATOR_DIR.parent.parent / "spec"
ROOTS_DIR = GENERATOR_DIR / "roots"
WORDS_DIR = GENERATOR_DIR / "words"
PROMPT_FILE = SPEC_DIR / "story-engine-prompt-v6.2.md"
PROFILE_ID = "95bbc73d-898"

sys.path.insert(0, str(SPEC_DIR))
from schema_v6 import validate, validate_root  # noqa: E402

TARGET_LANGUAGE = "Chinese"
TARGET_LANGUAGE_CODE = "zh"


def load_profile(profile_id: str = PROFILE_ID):
    """Load (decrypted) API key + profile meta for a profile id."""
    prof_dir = WEBAPP_DIR / "profiles"
    fernet = Fernet((prof_dir / ".fernet_key").read_bytes())
    api_key = fernet.decrypt((prof_dir / f"{profile_id}.key").read_bytes()).decode()
    meta = json.loads((prof_dir / f"{profile_id}.json").read_text(encoding="utf-8"))
    return api_key, meta


def render(template: str, **vars_) -> str:
    out = template
    for k, v in vars_.items():
        out = out.replace("{{" + k + "}}", str(v))
    return out


def load_root(root_id: str) -> dict:
    p = ROOTS_DIR / f"{root_id}.json"
    if not p.exists():
        raise FileNotFoundError(
            f"root file not found: {p}  (create roots/{root_id}.json first)")
    return json.loads(p.read_text(encoding="utf-8"))


def list_roots() -> list:
    """Return a lightweight summary of every roots/*.json (for the webapp dropdown)."""
    roots = []
    if not ROOTS_DIR.is_dir():
        return roots
    for fp in sorted(ROOTS_DIR.glob("*.json")):
        try:
            d = json.loads(fp.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            continue
        if not isinstance(d, dict):
            continue
        roots.append({
            "root_id": d.get("root_id", fp.stem),
            "root_language": d.get("root_language", ""),
            "root_language_code": d.get("root_language_code", ""),
            "root_form": d.get("root_form", ""),
            "root_gloss": d.get("root_gloss", ""),
            "root_pie": d.get("root_pie"),
            "root_pie_gloss": d.get("root_pie_gloss"),
        })
    return roots


def call_llm(api_key: str, meta: dict, system: str, user: str, max_tokens: int = 16384) -> tuple:
    """Call the chat-completions API. Returns (content, usage_dict)."""
    url = meta["base_url"].rstrip("/") + "/chat/completions"
    payload = {
        "model": meta["model_id"],
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ],
        "temperature": meta.get("temperature", 0.65),
        "max_tokens": max_tokens,
        "response_format": {"type": "json_object"},
    }
    resp = requests.post(
        url,
        headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
        json=payload,
        timeout=600,
    )
    if resp.status_code != 200:
        raise RuntimeError(f"API {resp.status_code}: {resp.text[:500]}")
    data = resp.json()
    usage = data.get("usage", {})
    return data["choices"][0]["message"]["content"], usage


def extract_json(text: str) -> dict:
    m = re.search(r"```(?:json)?\s*(\{.*\})\s*```", text, re.DOTALL)
    if m:
        text = m.group(1)
    else:
        start, end = text.find("{"), text.rfind("}")
        if start != -1 and end != -1 and end > start:
            text = text[start:end + 1]
    return json.loads(text)


def now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def build_system_prompt(word_id: str, root_id: str, spelling: str = None,
                        disamb: str = "", model_name: str = "") -> str:
    """Render the v6.2 prompt template for a (word, root) pair.

    Public so the webapp dry-run can preview the prompt without calling the LLM.
    Raises FileNotFoundError if the root file is missing.
    """
    spelling = spelling or word_id
    root = load_root(root_id)
    template = PROMPT_FILE.read_text(encoding="utf-8")

    shared_upstream = json.dumps(root.get("shared_upstream", []), ensure_ascii=False, indent=2)
    root_pie = root.get("root_pie") or ""
    root_pie_gloss = root.get("root_pie_gloss") or ""

    return render(
        template,
        WORD_ID=word_id,
        WORD_SPELLING=spelling,
        DISAMBIGUATION=disamb,
        ROOT_ID=root_id,
        ROOT_FORM=root.get("root_form", ""),
        ROOT_GLOSS=root.get("root_gloss", ""),
        ROOT_LANGUAGE=root.get("root_language", ""),
        ROOT_LANGUAGE_CODE=root.get("root_language_code", ""),
        ROOT_PIE=root_pie,
        ROOT_PIE_GLOSS=root_pie_gloss,
        SHARED_UPSTREAM=shared_upstream,
        TARGET_LANGUAGE=TARGET_LANGUAGE,
        TARGET_LANGUAGE_CODE=TARGET_LANGUAGE_CODE,
        OUTPUT_TYPE="word",
        MODEL_NAME=model_name,
        GENERATED_AT=now_iso(),
    )


def generate_word(word_id: str, root_id: str, spelling: str = None,
                  disamb: str = "", profile_id: str = PROFILE_ID,
                  max_tokens: int = 16384) -> dict:
    """Generate a v6.2 word entry. Returns a structured result dict.

    Raises FileNotFoundError (missing root file), RuntimeError (API failure),
    or json.JSONDecodeError (unparseable output) — the caller decides how to
    surface each.
    """
    spelling = spelling or word_id
    api_key, meta = load_profile(profile_id)
    root = load_root(root_id)
    system = build_system_prompt(word_id, root_id, spelling, disamb, meta["model_id"])

    content, usage = call_llm(
        api_key, meta, system, f"Generate the v6.2 word entry for {word_id}.",
        max_tokens=max_tokens)
    entry = extract_json(content)

    # Validate (pass roots dict to enable §11 hard rules)
    roots = {root_id: root}
    passed, errors, warnings = validate(entry, roots=roots, ground_truth={
        "word_spelling": spelling, "root_ids": [root_id],
    })

    WORDS_DIR.mkdir(parents=True, exist_ok=True)
    out_path = WORDS_DIR / f"{word_id}.json"
    out_path.write_text(json.dumps(entry, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    return {
        "word_id": word_id,
        "root_id": root_id,
        "spelling": spelling,
        "model": meta["model_id"],
        "passed": passed,
        "errors": errors,
        "warnings": warnings,
        "entry": entry,
        "output_file": str(out_path),
        "output_filename": out_path.name,
        "usage": usage,
    }


def _print_result(res: dict) -> None:
    print(f"\n{'✅ PASS' if res['passed'] else '❌ FAIL'}  →  {res['output_file']}")
    for e in res["errors"]:
        print(f"  ❌ {e.strip()}")
    for w in res["warnings"]:
        print(f"  ⚠️  {w.strip()}")


def main():
    ap = argparse.ArgumentParser(description="VerbSphere v6.2 word-entry generator")
    sub = ap.add_subparsers(dest="cmd", required=True)

    w = sub.add_parser("word", help="generate a word entry")
    w.add_argument("--word", required=True, help="word_id (e.g. spirit, salient, pace_1)")
    w.add_argument("--root", required=True, help="root_id (e.g. lat-spirare)")
    w.add_argument("--spelling", default=None, help="word.spelling if different from word_id")
    w.add_argument("--disamb", default="", help="disambiguation text (empty = null)")

    args = ap.parse_args()

    if args.cmd == "word":
        print(f"🔍  generating word entry: {args.word} (root={args.root})")
        res = generate_word(args.word, args.root, args.spelling, args.disamb)
        _print_result(res)


if __name__ == "__main__":
    main()
