#!/usr/bin/env python3
"""VerbSphere Atlas -- gate v0.1

Duty: answer one question -- **how many trees does the generation layer need for this spelling?**

Normative basis
---------------
- `spec/DIRECTION-v1.1.md` §9.5 (homograph handling MVP: split by default, merge downstream, isolation, allow failure)
- `notes/2026-09-25_pipeline-decisions.md` (pipeline: 0 probe -> 1 gate -> 2 blind root tracing -> 3 root validation -> 4 full-text run -> 5 evaluation layer)
- 2026-09-28 the project owner decided: the gate is a precondition of generation, **it cannot be
  bolted on afterwards**; this version follows that decision with a **pure-LLM minimal version**
  (the dictionary-evidence path is deferred).

Design (pure-LLM minimal version)
---------------------------------
- Signal = **synchronic sense enumeration** + **synchronic semantic bridgeability**
- ⚠️ **Zero etymology commitment**: the gate never asks and never answers "where does this word
  come from"; nothing the gate produces may carry etymological information (the generation layer
  must trace the root hypothesis blind).
- The three anti-hallucination levers in practice:
  ① Isolation -- after the senses are obtained, the generation layer **sees only one sense at a
     time** (guaranteed by run_pipeline)
  ② Allow failure -- the model may answer `uncertain`; there is a legal exit
  ③ Merge by default, split only true homographs -- when unsure, merge into one article
   ⚠️ 2026-11-13 v0.2 **reversed v0.1**: v0.1 said "when unsure, split (a wrong split is cheap and
   reversible)"; measurement showed the opposite -- the cost of a wrong split is double the money
   plus an article about a different word. See notes/2026-11-13_闸门v02.md.
   The criterion also moved from "how an ordinary speaker feels" (v0.2) to "how a dictionary would
   print it" (v0.3); the project owner rejected v0.2 on the evening of 2026-11-13.

Decision rule (deterministic code, not whatever the model says)
---------------------------------------------------------------
| Case | Result |
|---|---|
| model decision = split **and** bridgeability = none | split (homographs, split by number of entries) |
| everything else (single / uncertain / weak / missing fields / 0 entries) | single (merge into one article) |
| judgement self-contradictory or vague | still single, but quarantine=True flagged for review |

Usage
-----
    python gate.py --word light --pos "noun/adjective"
    python gate.py --word bat --pos noun
    python gate.py --self-test          # test the decision rule only, no API, no money
    python gate.py --word light --fixture fixtures/light_gate_llm.json   # replay existing LLM output

Output: `spec/smoke/<word>_gate.json`
"""
import argparse
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

GENERATOR_DIR = Path(__file__).resolve().parent
PROJECT_DIR = GENERATOR_DIR.parent.parent
SPEC_DIR = PROJECT_DIR / "spec"
SMOKE_DIR = SPEC_DIR / "smoke"

GATE_VERSION = "0.3"
MAX_ENTRIES = 4

# input/output of the most recent gate call (added 2026-11-03, for full-pipeline visualization; the caller may read it)
LAST_IO: dict = {}

# ---------------------------------------------------------------- LLM instruction
# Note: all English (same style as GENERATION-PROMPT). Two core lines: zero etymology + lean toward splitting.
GATE_SYSTEM = """You are a descriptive lexicographer working on **present-day English only**.

This is a purely SYNCHRONIC task. Do not use, mention, or reason from etymology, word origins,
language history, cognates, or donor languages. If you notice yourself thinking about where a word
came from, stop: that is out of scope here, and the answer must come from present-day meaning alone.

Spelling under test: "{word}"
Part-of-speech hint from the caller (may be empty = "unspecified"; you are the authority here): {pos}

TASK
1. Decide how many distinct lexical entries (dictionary headwords) this spelling covers in
   present-day English. **The expected answer is ONE entry.** Two is already unusual;
   three or more needs meanings that are genuinely unrelated.
   - One word with several related senses -> list ONE entry.
   - Split ONLY when you can state two meanings that an ordinary speaker, hearing them side
     by side, would call **different words that happen to look the same**.
   - At most {max_entries} entries.

THE TEST YOU MUST USE (lexicographic, not folk intuition)
The question is the standard one a historical dictionary answers: **would this be printed as
two headwords because the senses descend from different etyma (homographs), or as ONE headword
with numbered senses (polysemy)?**
   - Same etymon, extended or figurative or technical sense -> ONE entry. This covers
     zero-derivation ("to spirit", "to light a candle"), phrasal verbs built on the same word
     ("spirit away"), and idioms ("a window of opportunity").
   - Different etyma that happened to converge in spelling and sound -> SEPARATE entries
     (e.g. "cleave" split vs adhere; "light" brightness vs not-heavy).
   - You may use your own knowledge of word origins to answer THIS question. That knowledge is
     only a signal for counting headwords: it must not appear in the article text itself
     (no donor languages, no dates, no reconstructed forms there).
   - If you cannot tell whether the origins are shared -> ONE entry, and say so in "reason".
   - Proper names, brand names, abbreviations are not lexical entries here.
2. For each entry give: "label" (short disambiguating tag, e.g. "light (illumination)"),
   "pos" (the part of speech of THIS entry, in your own judgement — e.g. "noun", "verb",
   "adjective"; use a slash only if one entry genuinely spans two), "gloss" (one line,
   present-day meaning), "example" (a short example phrase).
3. Judge "bridgeability": could the listed entries be connected by a plausible PRESENT-DAY
   semantic link? One of:
   - "strong"  -> clearly the same word; the senses are ordinary polysemy
   - "weak"    -> a link exists but it is stretched or only historically motivated
   - "none"    -> no plausible present-day link; these look like homonyms
4. Give "decision": "single" | "split" | "uncertain".

RULES
- No etymology, no history, no donor languages anywhere in your output.
- When genuinely unsure, prefer ONE entry. Do NOT split "to be safe": every extra entry costs a
  whole extra article, and that article is about a word the reader did not ask about.
  A wrong merge can be repaired later; a wrong split silently invents a second word.
- If you do split, "bridgeability" must be "none" — a link you can state means ONE entry.
- Do not claim dictionary authority: state what you judge, not what "the dictionary says".

Return ONLY a JSON object, exactly this shape:
{{
  "word": "{word}",
  "entries": [{{"label": "...", "pos": "...", "gloss": "...", "example": "..."}}],
  "bridgeability": "strong" | "weak" | "none",
  "decision": "single" | "split" | "uncertain",
  "rationale": "one or two sentences, present-day meaning only"
}}
"""


def _load_llm_helpers():
    """Reuse smoke_v03's profile loading + API call so both paths share one set of credentials/config."""
    sys.path.insert(0, str(GENERATOR_DIR))
    import smoke_v03 as sm  # noqa: E402
    return sm


def call_gate_llm(word: str, pos: str, max_tokens: int = 8000, retries: int = 1,
                  model: str | None = None):
    """Gate call. thinking is on by default, and reasoning tokens can eat the whole budget leaving the
    body empty -- so: give a generous budget + auto-retry with a doubled budget on empty body + report
    usage on failure (fixed 2026-10-06).
    v0.2 (2026-11-13): temperature pinned to 0 -- this is a classification judgement, it should not
    have randomness; --model is also added to make cheap-model comparison easy."""
    sm = _load_llm_helpers()
    if model:
        sm.MODEL_OVERRIDE = model
    api_key, meta = sm.load_profile()
    meta = dict(meta)
    meta["temperature"] = 0.0
    system = GATE_SYSTEM.format(word=word, pos=pos, max_entries=MAX_ENTRIES)
    user = (f'Enumerate the present-day lexical entries for "{word}" ({pos}). '
            f'Return only the JSON object.')
    budget, last = max_tokens, None
    for attempt in range(retries + 1):
        content, usage = sm.call_llm(api_key, meta, system, user, max_tokens=budget)
        # Side-channel record (2026-11-03, for full-pipeline visualization): no signature change, no
        # return change, only hang "the prompt sent + the raw answer" onto module-level LAST_IO so the
        # caller may read it.
        try:
            LAST_IO.clear()
            LAST_IO.update({"system": system, "user": user, "response": content,
                            "usage": usage, "model": meta.get("model_id"),
                            "attempt": attempt + 1})
        except Exception:  # noqa: BLE001
            pass
        try:
            return sm.extract_json(content), usage, meta
        except Exception as exc:  # noqa: BLE001
            last = (content, usage, exc)
            rt = usage.get("completion_tokens_details", {}).get("reasoning_tokens")
            print(f"    ⚠️  gate attempt {attempt + 1} returned something unparseable as JSON"
                  f" (completion={usage.get('completion_tokens')}, reasoning={rt})"
                  f"{' -> retrying with doubled budget' if attempt < retries else ' -> giving up'}")
            budget *= 2
    content, usage, exc = last
    rt = usage.get("completion_tokens_details", {}).get("reasoning_tokens")
    raise RuntimeError(
        f"gate call failed: empty/non-JSON body (completion={usage.get('completion_tokens')}, reasoning={rt}); "
        f"first 200 chars of raw content: {content[:200]!r}") from exc


# ---------------------------------------------------------------- Decision rule
def decide(raw: dict, word: str, pos: str) -> dict:
    """Compress the LLM's synchronic judgement + fixed rules into a "how many trees to generate"
    decision. Pure function, offline-testable."""
    entries = raw.get("entries") or []
    bridge = (raw.get("bridgeability") or "").strip().lower()
    decision = (raw.get("decision") or "").strip().lower()
    rationale = (raw.get("rationale") or "").strip()

    # clean up + number (when each sense gets its own JSON, sense_id / parent_word link back to the parent word)
    clean = []
    for i, e in enumerate(entries[:MAX_ENTRIES], start=1):
        if not isinstance(e, dict):
            continue
        clean.append({
            "sense_id": f"{word}_{i}",
            "parent_word": word,
            "label": (e.get("label") or f"sense {i}").strip(),
            # part of speech is decided by the gate, not pre-filled by the caller (2026-10-06 the project owner pointed out: pre-filling the POS decides the test for it)
            "pos": (e.get("pos") or "").strip(),
            "gloss": (e.get("gloss") or "").strip(),
            "example": (e.get("example") or "").strip(),
        })

    notes = []
    if not clean:
        # the model gave nothing: do not guess, take the conservative 1-entry state of
        # "unsure -> split by default"
        notes.append("model returned no usable entries -> treated as 1 entry, but flagged quarantine for human review")
        clean = [{"sense_id": f"{word}_1", "parent_word": word, "label": word,
                  "pos": pos, "gloss": "", "example": ""}]
        quarantine = True
        final = "single"
        bridge = bridge or "unknown"
    elif len(clean) == 1:
        final, quarantine = "single", False
    elif decision == "split" and bridge == "none":
        final, quarantine = "split", False
    elif decision == "split":
        final, quarantine = "single", True
        notes.append(f"model wants a split, but bridgeability={bridge or 'missing'} (it can itself state a link)"
                     f" -> merged into 1 tree per the v0.2 rule")
    elif decision == "single":
        final = "single"
        quarantine = (bridge == "none")
        notes.append("model judged it as one polysemous word -> merged into one tree"
                     + (" (but it also reports no bridgeability, self-contradictory -> flagged quarantine for review)" if quarantine else ""))
    else:
        final = "single"
        quarantine = True
        notes.append(f"not a clear-cut judgement (decision={decision or 'missing'}, bridgeability={bridge or 'missing'})"
                     f" -> 1 tree by default + quarantine (v0.2: do not split when unsure)")

    return {
        "word": word,
        "pos": pos,
        "gate_version": GATE_VERSION,
        "checked_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "signal": "pure-llm-synchronic (dictionary path deferred, per 2026-09-28)",
        "decision": final,
        "n": len(clean) if final == "split" else 1,
        "quarantine": quarantine,
        "bridgeability": bridge or "unknown",
        "llm_decision": decision or "missing",
        "rationale": rationale,
        "notes": notes,
        "entries": clean,
    }


# ---------------------------------------------------------------- Output / self-test
def print_summary(g: dict):
    icon = {"split": "✂️  split", "single": "🌳 single tree"}[g["decision"]]
    print(f"\n=== gate result: {g['word']} ({g['pos']}) ===")
    print(f"decision: {icon} -> generate {g['n']} trees")
    print(f"signal: {g['signal']}")
    print(f"bridgeability: {g['bridgeability']} | model decision: {g['llm_decision']}"
          f" | quarantine (isolated, pending review): {'yes' if g['quarantine'] else 'no'}")
    for e in g["entries"]:
        print(f"  - {e['sense_id']}: {e['label']}| pos: {e.get('pos') or '(not given by the gate)'}"
              f" -- {e['gloss']}")
    if g.get("rationale"):
        print(f"rationale: {g['rationale']}")
    for n in g.get("notes", []):
        print(f"  ⚠️  {n}")


SELF_TEST_CASES = [
    # (description, raw LLM output, expected decision, expected n, expected quarantine)
    ("one meaning -> single tree",
     {"entries": [{"label": "beef (meat)", "pos": "noun", "gloss": "meat of a cow"}],
      "bridgeability": "strong", "decision": "single"},
     "single", 1, False),
    ("clean split (bat)",
     {"entries": [{"label": "bat (animal)", "pos": "noun"}, {"label": "bat (club)", "pos": "noun"}],
      "bridgeability": "none", "decision": "split"},
     "split", 2, False),
    ("model says unsure -> merge into 1 tree + quarantine (v0.2 reversal: do not split when unsure)",
     {"entries": [{"label": "cleave (split)", "pos": "verb"}, {"label": "cleave (adhere)", "pos": "verb"}],
      "bridgeability": "weak", "decision": "uncertain"},
     "single", 1, True),
    ("model says merge but no bridgeability -> still merge as the model says, but flag quarantine for review",
     {"entries": [{"label": "bank (riverside)", "pos": "noun"}, {"label": "bank (institution)", "pos": "noun"}],
      "bridgeability": "none", "decision": "single"},
     "single", 1, True),
    ("one polysemous word -> single tree",
     {"entries": [{"label": "head (body part)", "pos": "noun"}, {"label": "head (leader)", "pos": "noun"}],
      "bridgeability": "strong", "decision": "single"},
     "single", 1, False),
    ("cross-POS homographs (light) -> split, and POS follows each entry",
     {"entries": [{"label": "light (illumination)", "pos": "noun"},
                  {"label": "light (not heavy)", "pos": "adjective"}],
      "bridgeability": "none", "decision": "split"},
     "split", 2, False),
    ("the spirit case (includes phrasal verb / noun-turned-verb) -> 1 tree (new in v0.2)",
     {"entries": [{"label": "spirit (soul)", "pos": "noun"},
                  {"label": "spirit (alcohol)", "pos": "noun"},
                  {"label": "spirit (carry secretly)", "pos": "verb"}],
      "bridgeability": "weak", "decision": "split"},
     "single", 1, True),
]


def self_test() -> int:
    print("Gate decision rule self-test (no API calls, no money)")
    bad = 0
    for desc, raw, want_d, want_n, want_q in SELF_TEST_CASES:
        g = decide(raw, "testword", "noun")
        ok = (g["decision"], g["n"], g["quarantine"]) == (want_d, want_n, want_q)
        print(f"  {'✅' if ok else '❌'} {desc} -> {g['decision']} n={g['n']} "
              f"quarantine={g['quarantine']} (expected {want_d} n={want_n} quarantine={want_q})")
        bad += 0 if ok else 1

    # POS follows each entry (no longer pre-filled by the caller)
    g = decide(SELF_TEST_CASES[5][1], "light", "")
    poss = [e["pos"] for e in g["entries"]]
    ok = g["decision"] == "split" and poss == ["noun", "adjective"]
    print(f"  {'✅' if ok else '❌'} per-entry POS is given by the gate -> {poss}")
    bad += 0 if ok else 1

    print(f"\n{'✅ all passed' if not bad else f'❌ {bad} failed'}")
    return bad


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--word")
    ap.add_argument("--pos", default="",
                    help="[optional] POS hint; empty by default = let the gate decide (the POS should be a product of the gate anyway)")
    ap.add_argument("--max-tokens", type=int, default=8000)
    ap.add_argument("--model", default=None, help="model override (defaults to the model in the profile)")
    ap.add_argument("--fixture", help="replay the decision from existing LLM output JSON (no API call)")
    ap.add_argument("--self-test", action="store_true", help="test the decision rule only, no API")
    ap.add_argument("--outdir", default=str(SMOKE_DIR))
    args = ap.parse_args()

    if args.self_test:
        sys.exit(1 if self_test() else 0)

    if not args.word:
        ap.error("either give --word or use --self-test")

    if args.fixture:
        raw = json.loads(Path(args.fixture).read_text(encoding="utf-8"))
        usage, meta = {}, {"model_id": "fixture"}
    else:
        raw, usage, meta = call_gate_llm(args.word, args.pos, args.max_tokens, model=args.model)

    g = decide(raw, args.word, args.pos)
    g["llm_raw"] = raw
    g["llm_usage"] = usage
    g["model"] = meta.get("model_id")

    out = Path(args.outdir)
    out.mkdir(parents=True, exist_ok=True)
    path = out / f"{args.word}_gate.json"
    path.write_text(json.dumps(g, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    print_summary(g)
    if usage:
        print(f"tokens: prompt={usage.get('prompt_tokens', 0)} "
              f"completion={usage.get('completion_tokens', 0)}")
    print(f"\ngate file: {path}")


if __name__ == "__main__":
    main()
