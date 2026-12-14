#!/usr/bin/env python3
"""VerbSphere Atlas — batch pipeline orchestrator v0.1

This is the "orchestrator" script that the pipeline was missing. It chains three stages:

    gate (gate.py)  →  six-step batch generation (freeze + inject)  →  validate + render (smoke_v03.py)

Spec basis
--------
- `spec/STRUCTURE-CONTRACT-v0.3.md` §5 "batch generation order (freeze + inject)" = the six-step table
- `spec/DIRECTION-v1.1.md` §9.5 = gate (same form, different origin) MVP
- `notes/2026-09-25_pipeline-decisions.md` = the five-step pipeline
- 2026-09-28 the project owner decided: build the generation layer first; **keep the gate**; eval layer / root verification deferred

Five-step pipeline ↔ mapping onto this script (spelled out, so it stays clear later)
------------------------------------------------------
| pipeline | what it is in this script |
|---|---|
| 0 probe / 1 gate | `gate.py` (minimal pure-LLM version), yields one sense_id per tree |
| 2 blind root tracing | this script's **step1 + step2** (network + root hypothesis, network first then root, both in the same batch chain)|
| 3 root verification | ⏸ deferred (09-28), this script does not do it |
| 4 full run | this script's steps 3–6 (semantic trajectory / conditional section / hypotheses / conclusion+abstract)|
| 5 eval layer | ⏸ deferred, this script does not do it |

⚠️ zero-source generation layer (hard rule): the gate hands over only one **synchronic** gloss to help the model pin down which sense it is,
**never any etymological information**; each tree blindly traces its root hypothesis in its own context.

Usage
----
    # no money spent: only assemble the prompt, check credentials, print lengths
    python run_pipeline.py --words light --dry-run
    # run the gate only (the gate also determines part of speech, see below)
    python run_pipeline.py --words light,bank,cleave --gate-only
    # real generation (spends the project owner's DeepSeek key)
    python run_pipeline.py --words actually --max-tokens 48000
    # resume (existing step files are read straight back, no money spent twice)
    python run_pipeline.py --words actually --resume

Where part of speech comes from (2026-10-06 correction)
----
    Not pre-filled by the caller. Part of speech is **a product of the gate**: while enumerating senses the gate also gives the part of speech of each entry,
    and the generation layer uses that entry's part of speech. `--pos` / `--pos-map` are only **explicit overrides**, left for manual experiments
    (pre-filling part of speech amounts to deciding for the test, and would contaminate boundary cases like "same form, different origin across parts of speech").

Outputs
----
    spec/smoke/batch/<word>[_<sense>]_batch.json          merged, validated full JSON
    spec/smoke/batch/<word>[_<sense>]_batch_rendered.md   rendered readable article
    spec/smoke/batch/steps/<word>[_<sense>]_step<k>.json  frozen snapshot of each step
    spec/smoke/batch/run_report_<ts>.json                 token / elapsed / drift record for each call
"""
import argparse
import json
import re
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

SRC_DIR = Path(__file__).resolve().parent
GENERATOR_DIR = SRC_DIR / "generator"
PROJECT_DIR = SRC_DIR.parent
SPEC_DIR = PROJECT_DIR / "spec"
SMOKE_DIR = SPEC_DIR / "smoke"
BATCH_DIR = SMOKE_DIR / "batch"
STEPS_DIR = BATCH_DIR / "steps"

sys.path.insert(0, str(GENERATOR_DIR))
sys.path.insert(0, str(SRC_DIR))
import gate as gate_mod  # noqa: E402
import smoke_v03 as sm  # noqa: E402
from repair import bridge as bridge_mod  # noqa: E402  bridge repair (into the pipeline 2026-11-14)

# --------------------------------------------------------------- six-step table (contract §5)
STEPS = [
    {
        "k": 1,
        "fields": ["network"],
        "note": ("Produce the formal network first: `nodes`, `edge_types_used`, `edges`, "
                 "`proposed_new_edge_types`. This is the skeleton; every later batch must obey it. "
                 "Every attested form gets a node (E2). Every edge carries id/source/target/type/"
                 "mechanism/interpretation, with mechanism naming a sound law or typological tendency."),
    },
    {
        "k": 2,
        "fields": ["object_of_reconstruction", "evidence_scope_certainty", "reconstruction"],
        "note": ("Frame and chain, plus the backbone root. Narration must use exactly the frozen "
                 "nodes and edges — introduce nothing new. `reconstruction.root.falsification` is "
                 "REQUIRED when `root.present` is true: state the condition only (evidence type + "
                 "source + form), never a status and never any confidence. Every `chain[].from` must "
                 "be non-empty (write 'uncertain origin' rather than an empty string)."),
    },
    {
        "k": 3,
        "fields": ["semantic_trajectory"],
        "note": ("Semantic trajectory (E1). **One stage, one job**: if the label or the prose needs "
                 "'or'/'and' to say what a stage does (e.g. 'correction or contradiction'), that is two "
                 "stages compressed into one — split them. **Do not merge**: adjacent senses that each "
                 "have independent attestation each take a stage; if you merge, state why the record "
                 "cannot separate them. **Every stage you split out must still be independently "
                 "attestable** — never manufacture a stage out of a reconstructed form chain "
                 "(*PIE → *PGmc → …). Self-test: put the merged-away stage back — does it stand? Then "
                 "you should not have merged. Then apply the presence/absence TEST for "
                 "`sentence_function` (write / na / weakened); when status is `write`, the prose must "
                 "answer all FOUR sub-functions under labelled headings (mitigation/face, "
                 "self-repair/postposed, negation/interrogation, turn-initial position) — say 'no "
                 "instance' rather than omitting one."),
    },
    {
        "k": 4,
        "fields": ["cross_disciplinary", "borrowing_transmission", "phonology_orthography",
                   "collateral_family"],
        "note": ("Cross-disciplinary stations (E3). This section is **not skippable by silence**: "
                 "enumerate every mediating tradition through which the concept passed and give "
                 "`stations`: `[{language, term, gloss, event}]` — the actual lexical form in that "
                 "language and what happened to it there. A station without a form is not a station. "
                 "If the word really did not pass through a specialised register, write `present:false` "
                 "with a **bounded negative**: name the traditions you checked, what the form would "
                 "have looked like in each, and why the transmission did not occur. "
                 "Borrowing/transmission (E4), phonology (E5), collateral family: decide each by its "
                 "trigger and do not force content; a section that does not fire is still present as "
                 "`{\"present\": false, \"reason\": \"...\"}`. When a section DOES fire, its "
                 "exhaustiveness rule applies in full — concretely, every register you name must come "
                 "with at least one actual collocation or lexeme from that register."),
    },
    {
        "k": 5,
        "fields": ["hypotheses", "rejected_hypotheses"],
        "note": ("Hypotheses derived from the frozen network (zero is a legitimate answer; do not "
                 "manufacture a quota). Each needs `prediction`, `falsified_by`, and "
                 "`derivation_from_network` with ids that resolve to frozen nodes/edges. "
                 "`rejected_hypotheses` = competing hypotheses whose falsification condition is "
                 "already met — never reject without evidence."),
    },
    {
        "k": 6,
        "fields": ["conclusion", "abstract"],
        "note": ("Write the conclusion and, last of all, the abstract (it is rendered at the top, "
                 "but written now, once everything else is frozen)."),
    },
]

BATCH_HEADER = """
## BATCH MODE — STEP {k} of 6 (frozen-injection protocol)

This article is produced in six batches. Each batch is FROZEN as soon as it is produced, and the
frozen batches are injected into the later batches as ground truth. You may not modify, contradict,
or re-open anything that is already frozen.

In THIS batch, produce ONLY these top-level fields:

{fields}

Return ONLY a JSON object containing exactly those keys — nothing else, and do not restate the
frozen fields.

STEP-SPECIFIC INSTRUCTION
{note}
"""

SENSE_BLOCK = """
## SENSE DISAMBIGUATION (supplied by the gate — synchronic only)

The spelling "{word}" ({pos}) is being treated as {n} separate lexical entries, because its senses
cannot be plausibly linked in present-day English. This run covers ONE of them:

  sense_id: {sense_id}
  label:    {label}
  pos:      {entry_pos}
  gloss:    {gloss}
  example:  {example}

Write the article for THIS sense only. Do not describe, mention, or merge the other senses of the
spelling; ignore them entirely. The gloss above is a present-day, synchronic gloss supplied by the
caller. No etymological information whatsoever has been supplied to you, and none may be assumed —
trace the root yourself.

"""

# Part of speech is not pre-filled by the caller (pointed out by the project owner 2026-10-06): the gate determines the part of speech of each entry.
# These two are only "explicit overrides"; empty by default = let the gate speak.
POS_DEFAULT: dict = {}


def prompt_path(which: str) -> Path:
    if which == "e3sharp":
        return SPEC_DIR / "GENERATION-PROMPT-v0.3-E3SHARP.md"
    if which == "v0.4spec":
        return SPEC_DIR / "GENERATION-PROMPT-v0.4-SPEC.md"
    if which == "gaps":
        return SPEC_DIR / "GENERATION-PROMPT-v0.5-GAPS.md"
    if which == "noleak":
        return SPEC_DIR / "GENERATION-PROMPT-v0.6-NOLEAK.md"
    return SPEC_DIR / "GENERATION-PROMPT-v0.3.md"


def build_system(prompt_text: str, word: str, pos: str, entry: dict, n_entries: int, step: dict):
    system = prompt_text.replace("{word}", word).replace("{pos}", pos)
    if n_entries > 1 and entry:
        system += SENSE_BLOCK.format(
            word=word, pos=pos, n=n_entries,
            sense_id=entry["sense_id"], label=entry["label"],
            entry_pos=entry.get("pos") or pos,
            gloss=entry["gloss"] or "(not supplied)", example=entry["example"] or "(not supplied)",
        )
    system += BATCH_HEADER.format(
        k=step["k"],
        fields="\n".join(f"- `{f}`" for f in step["fields"]),
        note=step["note"],
    )
    return system


def build_user(word: str, pos: str, step: dict, frozen: dict):
    if not frozen:
        return (f'Word: "{word}" ({pos})\n'
                f'Produce batch {step["k"]} of 6: {", ".join(step["fields"])}. '
                f'Return only those keys as a JSON object.')
    return (
        f'Word: "{word}" ({pos})\n\n'
        f"FROZEN GROUND TRUTH — batches 1..{step['k'] - 1} (do not modify, do not restate):\n"
        f"```json\n{json.dumps(frozen, ensure_ascii=False, indent=2)}\n```\n\n"
        f'Now produce batch {step["k"]} of 6: {", ".join(step["fields"])}. '
        f"Return only those keys as a JSON object. If you believe a frozen item is wrong, do NOT "
        f"change it — record the doubt inside the fields you are producing now."
    )


def detect_drift(frozen: dict, resp: dict) -> list:
    """Drift detection: did the model restate and change frozen fields in a later step? (the drift rate contract §6 wants)"""
    drift = []
    for k, v in frozen.items():
        if k in resp and resp[k] != v:
            drift.append(k)
    return drift


def save_trace(tag: str, step: dict, attempt: int, system: str, user: str,
               content: str, usage: dict, meta: dict, elapsed: float) -> None:
    """Write "the prompt actually sent + the model's raw answer" to disk, for the full-pipeline visualisation to show station by station.

    Only adds files, never modifies any existing artifact; a write failure must not affect generation either (wrapped in try).
    """
    try:
        trace_dir = BATCH_DIR / "trace"
        trace_dir.mkdir(parents=True, exist_ok=True)
        rec = {
            "tag": tag,
            "kind": "step",
            "k": step["k"],
            "fields": step["fields"],
            "note": step.get("note", ""),
            "attempt": attempt,
            "model": meta.get("model_id"),
            "system": system,
            "user": user,
            "system_chars": len(system),
            "user_chars": len(user),
            "response": content,
            "response_chars": len(content or ""),
            "usage": usage,
            "elapsed_sec": round(elapsed, 1),
            "at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        }
        out = trace_dir / f"{tag}_step{step['k']}.json"
        if out.exists():   # if it was retried, keep the record, don't overwrite the previous answer
            out = trace_dir / f"{tag}_step{step['k']}_try{attempt}.json"
        out.write_text(json.dumps(rec, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    except Exception as e:  # noqa: BLE001
        print(f"    ⚠️  trace write failed (does not affect generation): {e}")


def call_step(system: str, user: str, max_tokens: int, retries: int = 1):
    """Return (parsed, content, usage, meta, elapsed).

    📌 from 2026-11-03 the **raw body content is returned as well** (it used to be discarded),
    purely so that the "full-pipeline visualisation" can show what the model actually replied; the parsing logic is unchanged word for word.
    """
    api_key, meta = sm.load_profile()
    last_err = None
    for attempt in range(retries + 1):
        t0 = time.time()
        try:
            # call_llm goes inside the try too: the empty-object/empty-body guard (bug 1) raises here,
            # and, like a JSON parse failure, it triggers a retry instead of bubbling all the way up and killing the whole batch.
            content, usage = sm.call_llm(api_key, meta, system, user, max_tokens=max_tokens)
            return sm.extract_json(content), content, usage, meta, time.time() - t0
        except Exception as e:
            last_err = e
            print(f"    ⚠️  step generation failed (attempt {attempt + 1}): {e}")
    raise RuntimeError(f"step generation failed repeatedly: {last_err}")


def generate_entry(word: str, pos: str, entry: dict, n_entries: int, prompt_text: str,
                   args, report: list, tag: str) -> dict:
    """One tree: step1→step6, freezing and injecting step by step, merged at the end."""
    frozen, per_step = {}, {}
    step_range = args.steps or [s["k"] for s in STEPS]
    for step in STEPS:
        if step["k"] not in step_range:
            continue
        part_file = STEPS_DIR / f"{tag}_step{step['k']}.json"

        if args.resume and part_file.exists():
            part = json.loads(part_file.read_text(encoding="utf-8"))
            print(f"  ↺ step{step['k']}: reading back existing snapshot (no money spent)")
        else:
            system = build_system(prompt_text, word, pos, entry, n_entries, step)
            user = build_user(word, pos, step, frozen)
            if args.dry_run:
                print(f"  · step{step['k']} (dry-run) system={len(system)} chars "
                      f"user={len(user)} chars fields={step['fields']}")
                continue
            # Step-level retry + missing-field fallback (2026-10-08 bug 1 fix): the empty object is already
            # caught by call_llm/extract_json and goes through the call_step retry; this adds one more layer for
            # "the model returned something non-empty but missing fields". At most 2 attempts; still missing fields → abort this tree —
            # never write a half-finished part to disk and keep going, otherwise later steps lose the frozen network reference,
            # the model invents nodes, and a string of dangling-reference errors goes off.
            part = None
            missing = []
            for attempt in range(2):
                print(f"  → step{step['k']}: generating {', '.join(step['fields'])} …"
                      + (f" (attempt {attempt + 1})" if attempt else ""))
                part, content, usage, meta, elapsed = call_step(system, user, args.max_tokens)
                report.append({
                    "tag": tag, "step": step["k"], "fields": step["fields"],
                    "attempt": attempt + 1,
                    "prompt_tokens": usage.get("prompt_tokens", 0),
                    "completion_tokens": usage.get("completion_tokens", 0),
                    "elapsed_sec": round(elapsed, 1), "model": meta.get("model_id"),
                })
                # For the full-pipeline visualisation: write "the prompt actually sent" and "the model's raw answer" to disk
                save_trace(tag, step, attempt + 1, system, user, content,
                           usage, meta, elapsed)
                missing = [f for f in step["fields"] if f not in part]
                if not missing:
                    print(f"    ✅ done {elapsed:.0f}s  tokens: prompt={usage.get('prompt_tokens', 0)} "
                          f"completion={usage.get('completion_tokens', 0)}")
                    break
                print(f"    ⚠️  this step is missing fields: {missing} → rerun")
            if missing:
                raise RuntimeError(
                    f"step{step['k']} still missing fields {missing} after 2 retries — aborting this tree (no half-finished part written)")

        # Only trust the fields this step declares; extra keys are not trusted (the model may have restated frozen content on the side)
        extra = [k for k in part if k not in step["fields"] and k != "$meta"]
        if extra:
            print(f"    ⚠️  the model gave undeclared keys: {extra} → only the fields declared by this step are taken")
        drift = detect_drift(frozen, part)
        if drift:
            print(f"    ⚠️  drift: the model changed frozen fields {drift} (change ignored, frozen version kept)")
            report.append({"tag": tag, "step": step["k"], "drift_fields": drift})

        clean = {k: part[k] for k in step["fields"] if k in part}
        missing = [f for f in step["fields"] if f not in clean]
        if missing:
            raise RuntimeError(
                f"step{step['k']} missing fields {missing} — aborting this tree (no half-finished part written). "
                f"If this is an old snapshot read back by --resume, delete that step file first and regenerate.")
        STEPS_DIR.mkdir(parents=True, exist_ok=True)
        part_file.write_text(json.dumps(clean, ensure_ascii=False, indent=2) + "\n",
                             encoding="utf-8")
        frozen.update(clean)
        per_step[step["k"]] = clean

    return frozen, per_step


def _steps_for_errors(errors):
    """Attribute the validator's errors to "which step should be rerun" (2026-10-30, for C2).

    Tagged one by one; anything not attributable falls to "rerun all steps" — better to spend
    more money than to treat a draft that knowingly reports errors as an artifact.
    """
    field_step = {}
    for s in STEPS:
        for f in s["fields"]:
            field_step[f] = s["k"]
    # Order matters: the more specific patterns are tested first; "stage … not resolvable to a network node" belongs to step3,
    # and must not be attributed to step1 just because the word network appears (that would pointlessly rerun everything).
    keys = [
        (3, r"stage|sentence_function|semantic_trajectory"),
        (5, r"hypothes|derivation_from_network|rejected"),
        (4, r"cross.disciplin|stations|E3 |E4 |E5 |borrowing|phonology|collateral"),
        (6, r"conclusion|abstract"),
        (2, r"reconstruction|chain|\.root|evidence_scope|object_of_reconstruction"),
        (1, r"network|edge|node"),
    ]
    hit = set()
    for e in errors:
        m = re.search(r"missing top-level field: (\S+)", e)
        if m and m.group(1) in field_step:
            hit.add(field_step[m.group(1)])
            continue
        for k, pat in keys:
            if re.search(pat, e, re.I):
                hit.add(k)
                break
        else:
            hit.add(0)          # not attributable → rerun all steps
    if 0 in hit or 1 in hit:
        # step1 is the skeleton, its output is frozen into the context of every later step → rerunning step1 means redoing everything
        return {s["k"] for s in STEPS}
    return hit



def _root_steps(errors):
    """Root-cause steps vs collateral steps (2026-11-05, used by step 6).

    Why computed separately: cutting step1's network breaks it, and that makes **downstream** checks such as
    "semantic trajectory cannot resolve a node" report errors too, so per-item attribution becomes "steps 1,2,3,4,5,6 all need rerunning" — true,
    but looking at that line a person does not know what to fix first.

    Structured root cause wins: if E2c/E2d (graph disconnected / islands) is reported, the root cause is step1 (drawing the skeleton),
    and the other errors are treated as collateral. Fix step1 and rerun, and most of them usually clear up together.
    """
    if any(e.startswith(("E2c", "E2d")) for e in errors):
        return [1]
    return sorted(_steps_for_errors(errors))

def _post_evalfix(tag: str, bdir: Path, report: list, reuse: str = "", judges: str = "") -> bool:
    """Step 3: hook up "model evaluation" (src/evalfix/run.py): judges find faults → collect → revise the draft.

    When it finishes, <tag>_batch.json / <tag>_batch_rendered.md have been overwritten by the revised version.
    Failure **does not block** the later web page — if the revision did not succeed, the page renders the unrevised
    version, so one command still shows something. The verdict goes into report.
    When judges is non-empty, forward `--judges` (e.g. flash = use only one cheap model).
    """
    print(f"\n  ⚙️  model evaluation (judges find faults → collect → revise → re-render → validate)…")
    t0 = time.time()
    cmd = [sys.executable, str(SRC_DIR / "evalfix" / "run.py"),
           "--batch", str(bdir), "--tag", tag]
    if judges:
        cmd += ["--judges", judges]
    if reuse:
        cmd += ["--reuse-judges", reuse]
    rc = subprocess.run(cmd, cwd=str(PROJECT_DIR)).returncode
    secs = round(time.time() - t0)
    ok = rc == 0
    # The API cost of the revision step does not go through run_report → the ledger cannot see it.
    # So read out the amount evalfix recorded itself and print it, so "where did the money go" is not unclear.
    cost_usd = None
    try:
        dirs = sorted((bdir / "_evalfix").glob("*/run.json"), key=lambda p: p.stat().st_mtime)
        if dirs:
            cost_usd = json.loads(dirs[-1].read_text(encoding="utf-8")).get("cost_usd")
    except Exception:                                  # noqa: BLE001
        pass
    if cost_usd is not None:
        print(f"  ⚙️  revision cost ${cost_usd:.4f} ≈ ¥{cost_usd * 6.671:.2f}"
              f" (from {dirs[-1].relative_to(bdir)}; the ledger does not scan this step)")
    print(f"  ⚙️  evaluated revision {'done ✅' if ok else 'not passed/error ❌'} ({secs}s, exit={rc})")
    report.append({"tag": tag, "stage": "evalfix", "status": "PASS" if ok else "FAIL",
                   "exit": rc, "secs": secs, "cost_usd": cost_usd})
    return ok


def _post_web(tag: str, bdir: Path, report: list, outdir: str = "") -> str:
    """Step 3: hook up step 2's display layer (src/display/paper.py), producing a single-file web page."""
    dest = Path(outdir) if outdir else (bdir / "display")
    out = dest / f"{tag}_paper.html"
    print(f"\n  🖥  web page: {out}")
    rc = subprocess.run(
        [sys.executable, str(SRC_DIR / "display" / "paper.py"),
         "--batch", str(bdir), "--tag", tag, "--out", str(out)],
        cwd=str(PROJECT_DIR),
    ).returncode
    ok = rc == 0 and out.exists()
    print(f"  🖥  web page {'generated ✅' if ok else 'generation failed ❌'} (exit={rc})")
    report.append({"tag": tag, "stage": "web", "status": "PASS" if ok else "FAIL",
                   "exit": rc, "file": str(out) if ok else "",
                   "bytes": out.stat().st_size if ok else 0})
    return str(out) if ok else ""


def main():
    global BATCH_DIR, STEPS_DIR
    ap = argparse.ArgumentParser()
    ap.add_argument("--words", default="actually",
                    help="comma-separated word list")
    ap.add_argument("--pos", default="", help="[optional override] one part-of-speech hint for all words; empty by default = decided by the gate")
    ap.add_argument("--pos-map", default="", help="[optional override] per-word part-of-speech hint, e.g. actually=adverb; empty by default = decided by the gate")
    ap.add_argument("--prompt", choices=["v0.3", "e3sharp", "v0.4spec", "gaps", "noleak"], default="e3sharp",
                    help="default e3sharp (2026-10-06 the project owner decided: E3SHARP was created precisely to fix the defects of the plain version, so tests use E3SHARP directly)")
    ap.add_argument("--gate-only", action="store_true", help="run the gate only, do not generate")
    ap.add_argument("--no-gate", action="store_true", help="skip the gate, generate as a single tree")
    ap.add_argument("--steps", default="", help="run only the given steps, e.g. 1,2")
    ap.add_argument("--sense", help="generate only one sense_id")
    ap.add_argument("--max-entries", type=int, default=4)
    ap.add_argument("--max-tokens", type=int, default=48000)
    ap.add_argument("--max-retries", type=int, default=2,
                    help="maximum number of reruns when the validator reports errors (0 = do not rerun, fall back to old behaviour); "
                         "beyond that the whole tree is marked FAIL and no formal artifact is written (2026-10-30 C2)")
    ap.add_argument("--resume", action="store_true", help="existing step snapshots are read straight back, no money spent twice")
    ap.add_argument("--evalfix", action="store_true",
                    help="after generation passes, hook up \"model evaluation\" (judges find faults → collect → revise, costs money)")
    ap.add_argument("--judges", default="",
                    help="judge list, comma-separated (e.g. flash = use only one cheap model). "
                         "empty = the default three (astra / gemini31 / argon)")
    ap.add_argument("--no-bridge", action="store_true",
                    help="turn off bridge repair (on by default: when the validator reports errors, spend a few cents on one repair first, then consider rerunning)")
    ap.add_argument("--no-bridge-check", action="store_true",
                    help="do not call a second model to double-check whether \"the repaired links hold up\" during bridge repair")
    ap.add_argument("--web", action="store_true",
                    help="after generation passes, hook up step 2's display layer, producing a single-file web page")
    ap.add_argument("--full", action="store_true", help="= --evalfix + --web, one command all the way to the web page")
    ap.add_argument("--web-out", default="", help="web page output directory; default <artifact dir>/display")
    ap.add_argument("--reuse-judges", default="",
                    help="pass an existing judge report directory to the evaluated revision, so the judges' money is not spent (for debugging / reruns)")
    ap.add_argument("--dry-run", action="store_true", help="only assemble the prompt, do not call the API")
    ap.add_argument("--model", default="",
                    help="override the profile's model_id (e.g. deepseek-v4-flash); empty = use the profile's value. "
                         "The profile file itself is not modified, only this run is overridden.")
    ap.add_argument("--outdir", default="",
                    help="artifact directory; default spec/smoke/batch. "
                         "⚠️ when comparing models **always give a separate directory**, otherwise old results are overwritten.")
    args = ap.parse_args()

    # Model override (2026-10-12): written into smoke_v03's module-level switch; gate.py goes through the same path
    # (gate.py calls sm.load_profile internally), so the gate and generation use the same model.
    sm.MODEL_OVERRIDE = (args.model or None)
    if sm.MODEL_OVERRIDE:
        print(f"⚠️  model override: {sm.MODEL_OVERRIDE} (the profile's model_id is ignored for this run)")
    # Artifact directory override: only BATCH_DIR / STEPS_DIR move; SMOKE_DIR stays as is,
    # so gate snapshots (<word>_gate.json) can still be read back, the tree set is unchanged → the only variable left is the model.
    if args.outdir:
        BATCH_DIR = Path(args.outdir)
        STEPS_DIR = BATCH_DIR / "steps"
        print(f"⚠️  artifact directory override: {BATCH_DIR}")

    pos_map = dict(POS_DEFAULT)
    for pair in filter(None, args.pos_map.split(",")):
        k, _, v = pair.partition("=")
        pos_map[k.strip()] = v.strip()
    words = [w.strip() for w in args.words.split(",") if w.strip()]
    if args.pos:
        for w in words:
            pos_map[w] = args.pos
    args.steps = [int(x) for x in args.steps.split(",") if x.strip()]
    prompt_text = prompt_path(args.prompt).read_text(encoding="utf-8")
    print(f"orchestrator started | prompt={args.prompt} ({len(prompt_text)} chars)"
          f" | max_tokens={args.max_tokens} | dry-run={args.dry_run}")

    BATCH_DIR.mkdir(parents=True, exist_ok=True)
    report, started = [], datetime.now(timezone.utc)

    for word in words:
        pos_hint = pos_map.get(word, "")   # empty by default = let the gate decide the part of speech; non-empty only for explicit overrides
        print(f"\n################ {word}"
              f"{' (pos hint: ' + pos_hint + ')' if pos_hint else ' (pos: decided by the gate)'} ################")

        gate_file = SMOKE_DIR / f"{word}_gate.json"
        if args.no_gate:
            g = {"decision": "single", "n": 1, "quarantine": False, "entries": [
                {"sense_id": f"{word}_1", "parent_word": word, "label": word, "pos": pos_hint,
                 "gloss": "", "example": ""}]}
            print("(--no-gate: skip the gate, treat as a single tree)")
        elif gate_file.exists() and not args.dry_run and not args.gate_only:
            g = json.loads(gate_file.read_text(encoding="utf-8"))
            print(f"gate: read back {gate_file.name} → {g['decision']} / {g['n']} trees")
        else:
            if args.dry_run:
                g = {"decision": "single", "n": 1, "quarantine": False, "entries": [
                    {"sense_id": f"{word}_1", "parent_word": word, "label": word, "pos": pos_hint,
                     "gloss": "", "example": ""}]}
                print("(dry-run: gate not run, assembled as a single tree)")
            else:
                print("gate: pure-LLM synchronic judgement in progress …")
                raw, usage, meta = gate_mod.call_gate_llm(word, pos_hint)
                g = gate_mod.decide(raw, word, pos_hint)
                g["llm_raw"], g["llm_usage"], g["model"] = raw, usage, meta.get("model_id")
                gate_file.write_text(json.dumps(g, ensure_ascii=False, indent=2) + "\n",
                                     encoding="utf-8")
                report.append({"tag": word, "step": 0, "stage": "gate",
                               "prompt_tokens": usage.get("prompt_tokens", 0),
                               "completion_tokens": usage.get("completion_tokens", 0)})
                # For the full-pipeline visualisation: the prompt / raw answer of the gate station
                try:
                    io = dict(getattr(gate_mod, "LAST_IO", {}) or {})
                    io.update({"tag": word, "kind": "gate", "word": word,
                               "fields": ["entries", "bridgeability", "decision", "rationale"]})
                    td = BATCH_DIR / "trace"
                    td.mkdir(parents=True, exist_ok=True)
                    (td / f"{word}_step0_gate.json").write_text(
                        json.dumps(io, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
                except Exception as e:  # noqa: BLE001
                    print(f"    ⚠️  gate trace write failed (does not affect generation): {e}")
                gate_mod.print_summary(g)

        if args.sense:
            g["entries"] = [e for e in g["entries"] if e["sense_id"] == args.sense]
            g["n"] = len(g["entries"])
        if args.gate_only:
            continue

        for entry in g["entries"]:
            # On a --sense single-tree rerun g["n"] has already been filtered to 1, but the tag still needs the sense id,
            # otherwise a single-tree artifact lands on disk under the whole word's name and downstream cannot tell "half a word" from "the whole word".
            single_sense_rerun = bool(args.sense)
            tag = entry["sense_id"] if (g["n"] > 1 or single_sense_rerun) else word
            entry_pos = entry.get("pos") or pos_hint or "unspecified (determine it yourself)"
            print(f"\n--- {tag} | pos: {entry_pos}"
                  f" ({g['decision']}, {g['n']} trees in total) ---")
            # ── C2: an error must have a consequence (2026-10-30)───────────────────────
            # Previously errors were only printed with ❌ and then **json and md were written as usual** — that is exactly how the
            # 2026-10-25 actually with a numeric-confidence error got out, and it was later used for comparison.
            # Now: the steps that can be attributed are rerun, at most args.max_retries times; still failing → the whole tree is marked FAIL
            # and **no formal artifact is written** (only <tag>_batch.FAIL.json is left for humans), so downstream cannot misuse it again.
            attempt = 0
            while True:
                merged, _ = generate_entry(word, entry_pos, entry, g["n"], prompt_text, args, report, tag)
                if args.dry_run:
                    break

                merged["$meta"] = {
                    "schema_version": "0.3",
                    "word": word, "pos": entry_pos, "language": "English",
                    "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                    "mode": "batch",
                    "prompt_version": f"GENERATION-PROMPT-{args.prompt}",
                    "attempt": attempt + 1,
                    "gate": {"decision": g["decision"], "n": g["n"],
                             "quarantine": g.get("quarantine", False)},
                }
                if g["n"] > 1 or single_sense_rerun:
                    merged["$meta"]["sense_id"] = entry["sense_id"]
                    merged["$meta"]["parent_word"] = word

                obs = []
                errors, warnings = sm.validate(merged, observations=obs)

                # ── bridge repair (into the pipeline 2026-11-14)────────────────────────────
                # Broken link / missing cross-disciplinary station = structural error, the model missed one line; rerunning the whole tree costs ¥0.5–1.9 and may miss it again.
                # Let bridge repair fix it first (a few cents): only adds edges, only fills stations, touches no existing field.
                # Then run the full validator once more — not just a connectivity check.
                # Only if bridge repair cannot fix it either (e.g. the form does not match) fall back to a rerun.
                if errors and not args.no_bridge and attempt == 0 and not args.dry_run:
                    print(f"  🦴 trying bridge repair once ({len(errors)} errors, a few cents vs. a few dimes for a rerun)")
                    try:
                        repairs = bridge_mod.repair_entry(
                            merged, tag,
                            check=not args.no_bridge_check,
                            out=lambda *a: print("     ", *a))
                        report.append({"tag": tag, "stage": "bridge",
                                       "before": repairs.get("before"),
                                       "after": repairs.get("after"),
                                       "review": (repairs.get("review") or {}).get("counts"),
                                       "review_verdicts": (repairs.get("review") or {}).get("verdicts") or [],
                                       "steps": [{k: s.get(k) for k in
                                                  ("tag", "seconds", "usage", "edges_added",
                                                   "stations_added")}
                                                 for s in repairs.get("steps") or []],
                                       "after_errors": (repairs.get("after_errors") or [])[:8]})
                        obs = []
                        errors, warnings = sm.validate(merged, observations=obs)
                        if not errors:
                            print("     ✅ errors cleared after bridge repair, no rerun")
                    except Exception as exc:                     # noqa: BLE001
                        print(f"     ⚠️  bridge repair itself errored, ignoring it and rerunning as usual: {exc!r}"[:300])
                        report.append({"tag": tag, "stage": "bridge",
                                       "status": "ERROR", "error": repr(exc)[:400]})

                if not errors or attempt >= args.max_retries:
                    break
                attempt += 1
                steps_todo = _steps_for_errors(errors)
                cleared = []
                for k in sorted(steps_todo):
                    f = STEPS_DIR / f"{tag}_step{k}.json"
                    if f.exists():
                        f.unlink()
                        cleared.append(k)
                print(f"  🔁 rerun {attempt}/{args.max_retries}: {len(errors)} errors "
                      f"→ regenerating steps {sorted(steps_todo)} (cleared snapshots {cleared})")
                for e in errors:
                    print(f"       ↳ {e}")
                report.append({"tag": tag, "stage": "retry", "attempt": attempt,
                               "errors": errors, "regenerate_steps": sorted(steps_todo)})
            if args.dry_run:
                continue

            # Which step each error is attributed to (step 6, 2026-11-05): on FAIL this also goes into the FAIL file,
            # so the artifact itself carries "which step is broken" and nobody has to dig through logs again.
            failed_steps = sorted(_steps_for_errors(errors)) if errors else []
            root_steps = _root_steps(errors) if errors else []

            md = sm.render_md(merged)
            # Zero-cost document self-consistency check (2026-11-01): JSON ↔ rendered Markdown aligned item by item.
            # Costs nothing, calls no model; only written into the run report, **does not block** publishing (what blocks is the validator's error).
            try:
                sys.path.insert(0, str(Path(__file__).resolve().parent))
                import check_doc as _cd
                _rep = _cd.check(merged, md)
                _fails = _rep.fails()
                _obs_warn = [r for r in _rep.rows if not r["ok"] and r["warn"]]
                report.append({"tag": tag, "stage": "doccheck",
                               "status": "FAIL" if _fails else "PASS",
                               "fail": [f"{r['tag']}: {r['detail']}" for r in _fails],
                               "look": [f"{r['tag']}: {r['detail']}" for r in _obs_warn]})
                for _f in _fails:
                    print(f"    🔎 {_f['tag']}: {_f['detail']}")
                for _w in _obs_warn:
                    print(f"    🔎(to look at) {_w['tag']}: {_w['detail']}")
            except Exception as _exc:                     # noqa: BLE001 — a broken checker must not block generation
                report.append({"tag": tag, "stage": "doccheck", "status": "SKIP",
                               "why": repr(_exc)})
                print(f"    🔎 doccheck skipped: {_exc!r}")
            json_file = BATCH_DIR / f"{tag}_batch.json"
            md_file = BATCH_DIR / f"{tag}_batch_rendered.md"
            passed = not errors
            if passed:
                json_file.write_text(json.dumps(merged, ensure_ascii=False, indent=2) + "\n",
                                     encoding="utf-8")
                md_file.write_text(md + "\n", encoding="utf-8")
            else:
                fail_file = BATCH_DIR / f"{tag}_batch.FAIL.json"
                fail_file.write_text(json.dumps(
                    {"attempts": attempt + 1, "errors": errors, "warnings": warnings,
                     "observations": obs, "failed_steps": failed_steps,
                     "root_steps": root_steps, "entry": merged},
                    ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
                # Do not leave the previous round's (accidentally) successful artifact behind, so nobody mistakes it for the real one
                for stale in (json_file, md_file):
                    if stale.exists():
                        stale.unlink()

            print(f"\n  === {tag} result ===")
            print(f"  errors={len(errors)} warnings={len(warnings)} "
                  f"observations={len(obs)} words={sm.word_count(md)} attempts={attempt + 1} times")
            for e in errors:
                print(f"    ❌ {e}")
            for w in warnings:
                print(f"    ⚠️  {w}")
            for o in obs:
                print(f"    👁 {o}")

            # ── step 6 (2026-11-05): build the checks into the system ───────────────────────
            # Previously "which step is broken" was only printed to the screen during retries; once it FAILed, a person had to dig through logs.
            # Now two things go to disk: ① connectivity numbers ② which step each error is attributed to.
            conn = {}
            try:
                _c = sm.connectivity(merged)
                conn = {"nodes": _c["n_nodes"], "edges": _c["n_edges"],
                        "components": _c["n_components"],
                        "isolated": _c["isolated"],
                        "ok": _c["n_components"] <= 1 and not _c["isolated"]}
            except Exception as _exc:                     # noqa: BLE001 — a broken check must not block generation
                conn = {"ok": None, "why": repr(_exc)}
            check_rec = {"tag": tag, "status": "PASS" if passed else "FAIL",
                         "attempts": attempt + 1,
                         "errors": errors, "warnings": warnings,
                         "observations": obs, "connectivity": conn,
                         "failed_steps": failed_steps, "root_steps": root_steps,
                         "checked_at": datetime.now(timezone.utc).isoformat(timespec="seconds")}
            try:
                (BATCH_DIR / f"{tag}_check.json").write_text(
                    json.dumps(check_rec, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            except Exception as _exc:                     # noqa: BLE001
                print(f"    ⚠️  check.json could not be written: {_exc!r}")
            if conn.get("ok") is False:
                print(f"    ⚠️  connectivity: {conn['components']} components / "
                      f"islands {conn['isolated'] or 'none'}")
            report.append({"tag": tag, "stage": "validate", "status": "PASS" if passed else "FAIL",
                           "attempts": attempt + 1,
                           "errors": errors, "warnings": warnings,
                           "observations": obs,
                           "connectivity": conn,
                           "failed_steps": failed_steps, "root_steps": root_steps,
                           "rendered_words": sm.word_count(md)})
            if passed:
                print(f"  JSON: {json_file}\n  MD:   {md_file}")

                # ── step 3 (2026-11-01): one command all the way to the web page ───────────────────
                # generate → evaluated revision → web page. A failure in the revision step is only reported, not fatal,
                # so at least the unrevised version can still be rendered and a person always sees something.
                if args.evalfix or args.full:
                    _post_evalfix(tag, BATCH_DIR, report, args.reuse_judges, args.judges)
                if args.web or args.full:
                    _post_web(tag, BATCH_DIR, report, args.web_out)
            else:
                print(f"  ❌ FAIL: {attempt} reruns still left {len(errors)} errors → "
                      f"no formal artifact written, only {fail_file}")
                def _fields_of(k):
                    return ", ".join(f for s in STEPS if s["k"] == k for f in s["fields"])

                print(f"  🎯 root cause in step {root_steps}: "
                      + "; ".join(f"step{k}={_fields_of(k)}" for k in root_steps))
                if sorted(root_steps) != sorted(failed_steps):
                    print(f"     collateral steps {failed_steps} (fix the root-cause step first, most of the rest usually follow)")
                print("     fix: delete the snapshots of the root-cause steps and rerun (`--resume` regenerates only the deleted steps)")

    if report and not args.dry_run:
        stamp = started.strftime("%Y%m%d_%H%M%S")
        rep = BATCH_DIR / f"run_report_{stamp}.json"
        pt = sum(r.get("prompt_tokens", 0) for r in report)
        ct = sum(r.get("completion_tokens", 0) for r in report)
        rep.write_text(json.dumps({"started_at": started.isoformat(timespec="seconds"),
                                   "prompt": args.prompt, "words": words,
                                   "model": sm.MODEL_OVERRIDE or "profile-default",
                                   "outdir": str(BATCH_DIR),
                                   "total_prompt_tokens": pt, "total_completion_tokens": ct,
                                   "calls": report}, ensure_ascii=False, indent=2) + "\n",
                       encoding="utf-8")
        print(f"\n=== run total: prompt={pt} tokens / completion={ct} tokens "
              f"| model={sm.MODEL_OVERRIDE or 'profile-default'} ===")
        print(f"run report: {rep}")

        # Also record the cost on the way out (2026-10-21 the project owner: "just be careful from now on")
        # Deliberately wrapped in try — a broken ledger must never drag generation down. The tokens are already in the report,
        # so `python3 src/cost_ledger.py scan` can backfill them at any time.
        try:
            import cost_ledger
            got = cost_ledger.scan_reports(quiet=True)
            if got["new"]:
                print(f"💰 ledger: {got['new']} new calls ≈ {cost_ledger.money(got['cost'])} yuan"
                      f" (unit price src/generator/providers.yaml)")
            print("   " + "—" * 8 + " see the total: python3 src/cost_ledger.py report")
        except Exception as exc:                    # noqa: BLE001 — the ledger must not block generation
            print(f"💰 ledger skipped (does not affect this run's result): {exc}")


if __name__ == "__main__":
    main()
