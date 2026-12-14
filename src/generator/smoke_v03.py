#!/usr/bin/env python3
"""VerbSphere v0.3 smoke test (one-shot mode).

Runs the v0.3 research-article generation prompt (with the E1–E7
Exhaustiveness Mandate) against the DeepSeek profile,
produces a single JSON, validates it, renders it to markdown, and reports
word count + rule checks.

Alignment baseline (2026-10-03, P0-1): current versions of SCHEMA-v0.3.md / STRUCTURE-CONTRACT-v0.3.md.
Stale checks removed: certainty_band (removed 09-13), density_report (removed 09-13),
the 4–8 hypotheses lower bound (removed 09-13; now "any number of items, 0 is legal"), the hard word-count budget (removed 09-13,
contract §7 "no hard word-count target"). Added: reconstruction.root.falsification (added 10-03).

Usage:
  python smoke_v03.py --word actually --pos adverb
  python smoke_v03.py --word computer --pos noun --max-tokens 48000
"""
import argparse
import json
import difflib
import os
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

from cryptography.fernet import Fernet
import requests

GENERATOR_DIR = Path(__file__).resolve().parent
WEBAPP_DIR = GENERATOR_DIR.parent / "webapp"
SPEC_DIR = GENERATOR_DIR.parent.parent / "spec"
SMOKE_DIR = SPEC_DIR / "smoke"
PROMPT_FILE = SPEC_DIR / "GENERATION-PROMPT-v0.3.md"
# 2026-10-25: allow the VS_PROFILE_ID environment variable to override the profile (used for cross-vendor comparison, e.g. gemini31pro-rq).
# The default is unchanged; zero impact on the webapp and existing scripts.
PROFILE_ID = __import__("os").environ.get("VS_PROFILE_ID", "95bbc73d-898")
# Model override for this run (2026-10-12): set by run_pipeline.py --model; None = use the profile's model_id.
# It lives here rather than in the profile file because the profile is shared by the webapp generation entry point, so editing it would affect that too.
MODEL_OVERRIDE = None

LEGAL_EDGE_BASE = {"G", "M", "B", "C", "R", "S", "P"}
SENTENCE_STATUS = {"write", "na", "weakened"}
# Top-level fields = 14 (SCHEMA-v0.3.md §1). density_report was deleted in commit 7b4554f on 2026-09-13.
TOP_FIELDS = [
    "$meta", "abstract", "object_of_reconstruction", "evidence_scope_certainty",
    "reconstruction", "cross_disciplinary", "borrowing_transmission",
    "phonology_orthography", "semantic_trajectory", "network",
    "collateral_family", "hypotheses", "rejected_hypotheses", "conclusion",
]
CONDITIONAL = [
    "cross_disciplinary", "borrowing_transmission",
    "phonology_orthography", "collateral_family",
]
# Stale fields (removed from the schema on 2026-09-13): their presence means the input is the output of an old prompt.
STALE_FIELDS = ["certainty_band", "density_report"]

# E1–E7 exhaustiveness lower-bound thresholds (warn-only, yellow light → manual review; see notes/2026-09-04_threshold-calibration.md)
# ⚠️ LESSONS #32: these numbers exist only in the validator (the QA checker); they must never appear in the prompt.
# Better to raise a yellow light for the project owner to review manually than to use numbers to force the model to pad and hallucinate.
THRESHOLD_WARN = {
    "edges": 20,   # E2b network edge count (fail < 14)
    "blocks": 3,   # E3 cross-disciplinary layer count (fail < 2)
}
# E1 `stages` was ruled by the project owner on 2026-10-12 to be **the same disease, the same cure → downgraded to an observation item** (see THRESHOLD_OBSERVE).
# The reasoning is exactly parallel to nodes: stages in current batched runs are typically 3–6 stations, always below the warn line of 7;
# and E1 itself requires every stage to be an **independently attested** intermediate state, while stuffing reconstructed forms into the
# semantic trajectory is precisely a **violation** (TOBO "E1 warn 7 / fail 5" was rewarding the violation).
# Same as above: the numbers exist only in the validator and never flow back into the prompt (LESSONS #32).
# Observation items (since 2026-10-11; E1 joined on 10-12): **not counted in warnings, no effect on PASS/FAIL**, only printed in the result for humans.
# Why "nodes ≥ 24" was downgraded: this line **was never once reached by any run** — even the 2026-09-04 calibration note's
# own admitted "good version" fails it (v03=16 nodes, v04=20 nodes), and the 09-04 conclusion was already "cannot be mechanically lowered".
# Meanwhile the 2026-10-10 A/B showed that under the same prompt nodes actually rose to 26/27 (thicker than v04's 20).
# That is: what kept dropping was never "node thickness" but something else (stage count, mechanism = node-type labelling / E2 bijection rule).
# Conclusion: the numbers themselves are an expired ruler; keeping them to watch the trend is fine, using them as a grading item is not.
# The criterion is now "chain completeness + freeze consistency" (see notes/2026-10-11_门槛降级.md).
# ⚠️ LESSONS #32 applies equally: these numbers exist only in the validator and must never flow back into the prompt.
THRESHOLD_OBSERVE = {
    "nodes": 24,   # E2 network node count (reference line, print only; downgraded 2026-10-11)
    "stages": 7,   # E1 semantic stage count (reference line, print only; downgraded 2026-10-12)
}
# ── connectivity (added 2026-11-05)────────────────────────────
# Before adding the check, historical artifacts were measured (`python3 scratch/probe_connectivity.py`, covering
# `spec/smoke/**/*_batch.json` + `spec/smoke/*_v0*.json`):
#   **31 of 56 have disconnected networks, 17 have isolated nodes with zero edges.**
# In other words "a connected graph" was never the model's default behaviour — and **the prompt had never asked for it**.
# Step one: warn only (say clearly "where it breaks and which nodes are islands"), and at the same time add this
# requirement to E2(f) of `GENERATION-PROMPT-v0.6-NOLEAK.md`.
# ✅ 2026-11-05 tightened to "error": rerunning cleave_2 with the new prompt carrying E2(f) gave
#    **31 nodes / 30 edges / 1 connected component / 0 islands** (same word under the old prompt was 18/15/3 components + N18 island),
#    and all 6 steps had errors=0, not a single E2c/E2d. → "the prompt states the requirement, the model does it" now has empirical backing.
#    The cost still kept: a genuinely disconnected tree later takes the C2 path "error → rerun → whole tree FAILs",
#    burning at most two rounds of money to get a clean graph — money worth spending, because a broken graph is a **structural error**,
#    not a style problem (a node that is listed but never wired into the history has not been explained: why is it there at all).
CONNECTIVITY_LEVEL = "error"   # "warn" | "error" (tightened from warn on 2026-11-05)
# ── word lists for the C1 hard assertions (2026-10-30)────────
# Why word lists: A1's flaw is "a station just says 'via Arabic transmission' without naming the form", A4's flaw is
# "one sentence of prose dismisses four pragmatic functions". Both **can be judged mechanically**, so give them teeth; E1's granularity
# honestly admits no reliable mechanical criterion exists (a machine does not know which station is missing), so it still relies on humans reading samples.
# The word lists are used only for **negative checks** (does the title name a language/tradition), not to judge whether the content is true.
LANGUAGE_NAMES = [
    "proto-indo-european", "pie", "greek", "latin", "syriac", "aramaic", "arabic",
    "hebrew", "persian", "sanskrit", "avestan", "old norse", "gothic", "german",
    "dutch", "french", "anglo-norman", "norman", "italian", "spanish", "portuguese",
    "slavic", "russian", "celtic", "welsh", "irish", "tokharian", "hittite", "armenian",
    "medieval latin", "late latin", "vulgar latin", "middle english", "old english",
    "early modern english", "scholastic", "patristic", "theological", "legal",
    "common law", "ecclesiastical", "medical", "scientific", "mathematical",
    "philosophical", "grammatical", "rhetorical", "computational", "liturgical",
]
# A4: keywords for the four pragmatic functions (case-insensitive; a bold label or a subheading both count as a hit)
SENTENCE_FUNCTION_MARKERS = {
    "mitigation / face": r"mitigat|face[- ]?(?:management|threat|saving)",
    "self-repair / postposed": r"self[- ]repair|postpos|afterthought",
    "negation / interrogation": r"negati|interrogat|question",
    "turn-initial / position": r"turn[- ]?initial|utterance[- ]?initial|sentence[- ]?initial|position[- ]?effect",
}
# E7 (testability of hypotheses) was settled by the project owner on 2026-10-08: **drop the hard requirement to name a specific corpus**,
# replacing it with "must state the evidence-source type + what data to look at"; naming a specific corpus = optional, not required (the generation layer has no query tools, so naming a corpus = inviting fabrication).
# The validator side still **deliberately does not** implement a numeric/word-list check for E7: a regex over a list of corpus names is exactly what we want to avoid; leave real evidence-source checking to the evaluation layer.
# See TODO.md "E7 corpus deadlock" (closed on this basis).


def load_profile(profile_id: str = PROFILE_ID):
    """Load the API key plus the endpoint.

    Two sources, in this order:
      1. environment variables: VS_API_KEY (or DEEPSEEK_API_KEY), optionally
         VS_BASE_URL and VS_MODEL. A public checkout has nothing else.
      2. the local profile store of the original private web app
         (src/webapp/profiles/<id>.key, encrypted with .fernet_key). Not shipped.
    """
    env_key = os.environ.get("VS_API_KEY") or os.environ.get("DEEPSEEK_API_KEY")
    if env_key:
        return env_key, {
            "base_url": os.environ.get("VS_BASE_URL", "https://api.deepseek.com/v1"),
            "model_id": MODEL_OVERRIDE or os.environ.get("VS_MODEL", "deepseek-chat"),
        }
    prof_dir = WEBAPP_DIR / "profiles"
    if not (prof_dir / ".fernet_key").exists():
        raise SystemExit(
            "No API key found. Set VS_API_KEY (or DEEPSEEK_API_KEY); optionally VS_BASE_URL and "
            f"VS_MODEL. There is also no local profile store at {prof_dir}."
        )
    fernet = Fernet((prof_dir / ".fernet_key").read_bytes())
    api_key = fernet.decrypt((prof_dir / f"{profile_id}.key").read_bytes()).decode()
    meta = json.loads((prof_dir / f"{profile_id}.json").read_text(encoding="utf-8"))
    if MODEL_OVERRIDE:
        # 2026-10-12: override only this run's model name, **do not touch the profile file** (the web app keeps the original value).
        meta["model_id"] = MODEL_OVERRIDE
    return api_key, meta


def call_llm(api_key, meta, system, user, max_tokens=48000):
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
        timeout=900,
    )
    if resp.status_code != 200:
        raise RuntimeError(f"API {resp.status_code}: {resp.text[:800]}")
    data = resp.json()
    content = data["choices"][0]["message"]["content"]
    usage = data.get("usage", {})
    # Empty-body / empty-object guard (2026-10-08 bug 1): with response_format=json_object enabled,
    # when the model genuinely has nothing to write (reasoning budget exhausted / degenerate) it emits the minimal legal JSON `{}`.
    # Such "empty but legal" returns must be caught here and raised, letting call_step's retry take over;
    # otherwise `{}` is written to disk as a normal result, later steps lose the frozen network reference, the model invents nodes,
    # and a chain of dangling-reference errors detonates (the root cause of the 11 errors in the empty computer tree).
    stripped = (content or "").strip()
    if not stripped:
        raise RuntimeError("empty content from API (reasoning budget likely exhausted)")
    if stripped in ("{}", "[]"):
        raise RuntimeError(f"degenerate empty JSON from API: {stripped}")
    return content, usage


def extract_json(text):
    if not text or not text.strip():
        raise ValueError("empty response text — cannot extract JSON")
    m = re.search(r"```(?:json)?\s*(\{.*\})\s*```", text, re.DOTALL)
    if m:
        text = m.group(1)
    else:
        start, end = text.find("{"), text.rfind("}")
        if start != -1 and end != -1 and end > start:
            text = text[start:end + 1]
    obj = json.loads(text)
    # Empty object / empty array = degenerate model output, not a legal result (2026-10-08 bug 1).
    if isinstance(obj, dict) and not obj:
        raise ValueError("extracted empty JSON object {} — degenerate model output")
    if isinstance(obj, list) and not obj:
        raise ValueError("extracted empty JSON array [] — degenerate model output")
    return obj


# ── validation ────────────────────────────────────────────
def all_strings(obj, acc=None):
    if acc is None:
        acc = []
    if isinstance(obj, str):
        acc.append(obj)
    elif isinstance(obj, dict):
        for v in obj.values():
            all_strings(v, acc)
    elif isinstance(obj, list):
        for v in obj:
            all_strings(v, acc)
    return acc


def leaf_items(obj, prefix=""):
    """(path, string) pairs — same source as all_strings, but carrying the path so errors point at the field."""
    out = []
    if isinstance(obj, str):
        if obj.strip():
            out.append((prefix, obj))
    elif isinstance(obj, dict):
        for k, v in obj.items():
            out += leaf_items(v, f"{prefix}.{k}" if prefix else k)
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            out += leaf_items(v, f"{prefix}[{i}]")
    return out


# ── E2e: weak-verb class vs suffix notation (added 2026-11-06)───────────
# Why added: klibāną in cleave_2 says "class II weak + *-āną" in three places. The two options a reviewer gave
# were "class II + *-ōną" or "class III + *-ēną"; the revision changed only the label, the suffix did not follow — a half fix.
# This layer is **internal consistency**: not a single external reference needs consulting, a regex can judge it, so it belongs in the validator,
# not in convergence/confidence (convergence handles "is it really class II or III", which is a factual disagreement).
#
# Notation convention (hard-coded here, do not scatter it into the prompt):
#   class I  *-janą   | class II *-ōną   | class IV *-naną
#   class III permits both *-āną and *-ēną — the *klibāną we cite (1sg *klibō / 3sg *klibaiþi)
#   uses *-āną; some handbooks write the class III suffix as *-ēną. So "III + *-āną" is not an error,
#   but "II + *-āną" definitely is: the class II suffix can only be *-ōną.
# ⚠️ The suffix counts only if it carries an asterisk (concrete-language endings like `-on` do not take part).
WEAK_CLASS_SUFFIXES = {
    "I": {"-janą"},
    "II": {"-ōną"},
    "III": {"-āną", "-ēną"},
    "IV": {"-naną"},
}
_CLASS_RE = re.compile(
    r"(?:weak\s+class\s+(IV|III|II|I)\b"
    r"|class\s+(IV|III|II|I)\s+(?:weak|suffix|verb|statives?)\b)", re.I)
_SUFFIX_RE = re.compile(r"\*[-‐]?(janą|ōną|āną|ēną|naną)")


def weak_class_check(entry):
    """Within one field, "class number + suffix notation" must be self-consistent. Returns a list of errors (no warnings).

    Distance assignment: one field may mention two classes at once ("the class II suffix *-ōną replaced the class III
    suffix *-ēną" is a **perfectly correct** sentence). So each suffix is attributed to the nearest class number, rather than
    the crude rule "the first class number stands for the whole passage" — the cost of a false positive is rerunning the whole tree (errors trigger a rerun).
    """
    errs = []
    for path, s in leaf_items(entry):
        if path.startswith("$meta"):
            continue
        labels = [(m.start(), (m.group(1) or m.group(2)).upper()) for m in _CLASS_RE.finditer(s)]
        if not labels:
            continue
        sufs = [(m.start(), f"-{m.group(1)}") for m in _SUFFIX_RE.finditer(s)]
        bad = []
        for pos, suf in sufs:
            owner = min(labels, key=lambda L: abs(L[0] - pos))[1]
            if suf not in WEAK_CLASS_SUFFIXES.get(owner, set()):
                bad.append((owner, suf))
        if bad:
            detail = ", ".join(
                f"class {c} takes "
                f"{'/'.join('*' + x.lstrip('-') for x in sorted(WEAK_CLASS_SUFFIXES[c]))}"
                for c, _ in bad)
            errs.append(
                f"E2e weak-class/suffix mismatch at {path}: cites "
                f"{'/'.join('*' + b[1].lstrip('-') for b in bad)} next to "
                f"{'/'.join('class ' + b[0] for b in bad)} — {detail}. "
                f"Either fix the class label or fix the ending; do not change only one of them")
    return errs


def has_key(obj, name):
    """Recursively check whether a dict key exists anywhere (stale-field detector)."""
    if isinstance(obj, dict):
        return name in obj or any(has_key(v, name) for v in obj.values())
    if isinstance(obj, list):
        return any(has_key(v, name) for v in obj)
    return False


def connectivity(entry):
    """Network connectivity health check — fully deterministic, zero API, no third-party graph library (added 2026-11-05).

    Returns a dict:
        n_nodes / n_edges / n_components
        components   [[id, …], …] node ids in each connected component (largest first)
        isolated     [id, …] nodes with not a single edge
        labels       {id: label} contains only those in the smallest components (named in errors, to avoid flooding the output)
        stranded     [{id, label, comp_size}] nodes stuck in small subgraphs (not islands, but far from the trunk)
    Returns n_nodes=0 when there are no nodes.
    """
    net = entry.get("network") or {}
    nodes = net.get("nodes") or []
    edges = net.get("edges") or []
    ids = [n.get("id") for n in nodes if isinstance(n, dict) and n.get("id")]
    labels = {n.get("id"): (n.get("label") or "") for n in nodes if isinstance(n, dict)}
    adj = {i: set() for i in ids}
    for e in edges:
        if not isinstance(e, dict):
            continue
        s, t = e.get("source"), e.get("target")
        if s in adj and t in adj:
            adj[s].add(t)
            adj[t].add(s)
    seen, comps = set(), []
    for i in ids:
        if i in seen:
            continue
        stack, comp = [i], []
        seen.add(i)
        while stack:
            cur = stack.pop()
            comp.append(cur)
            for nb in adj[cur]:
                if nb not in seen:
                    seen.add(nb)
                    stack.append(nb)
        comps.append(comp)
    comps.sort(key=len, reverse=True)
    isolated = [i for i in ids if not adj[i]]
    stranded = []
    if len(comps) > 1:
        for comp in comps[1:]:                      # apart from the largest component, all the rest are "stragglers"
            for i in comp:
                stranded.append({"id": i, "label": labels.get(i, ""), "comp_size": len(comp)})
    return {
        "n_nodes": len(ids), "n_edges": len(edges), "n_components": len(comps),
        "components": comps, "isolated": isolated,
        "labels": {i: labels.get(i, "") for i in
                   sorted({s["id"] for s in stranded} | set(isolated))},
        "stranded": stranded,
    }


def _describe_comps(c):
    """Render the connected components as one human-readable sentence: 2 components [N1,N2…](25 nodes) | [N18](1 node)."""
    parts = []
    for comp in c["components"]:
        head = ",".join(comp[:3]) + ("…" if len(comp) > 3 else "")
        parts.append(f"[{head}]({len(comp)})")
    return " | ".join(parts)



def validate(entry, observations=None):
    """Returns (errors, warnings). If observations is passed a list, "observation" strings are appended
    (e.g. node counts) — these **take no part in the verdict**, they are for printing only. The 2-tuple return value is kept unchanged
    so existing callers do not break (smoke_e3_ab.py / test_validator_alignment.py / run_pipeline.py)."""
    errors, warnings = [], []

    # top-level fields
    for f in TOP_FIELDS:
        if f not in entry:
            errors.append(f"missing top-level field: {f}")

    # Extra top-level fields (most likely the wrong prompt was used, or the JSON was hand-edited)
    unknown = [k for k in entry if k not in TOP_FIELDS]
    if unknown:
        warnings.append(f"unexpected top-level field(s): {unknown}")

    # Stale-field detector (certainty_band / density_report were both removed from the schema on 2026-09-13)
    stale = [k for k in STALE_FIELDS if has_key(entry, k)]
    if stale:
        warnings.append(
            f"stale field(s) present: {stale} — removed from schema on 2026-09-13 (7b4554f); "
            "output likely came from an outdated prompt (see spec/archive/GENERATION-PROMPT-v0.2.md)"
        )

    # conditional present:false needs reason
    for f in CONDITIONAL:
        obj = entry.get(f)
        if isinstance(obj, dict) and obj.get("present") is False and not obj.get("reason"):
            warnings.append(f"{f} present:false but no 'reason' given")

    # hypotheses shape (no lower bound on count: contract §13 "any number of items, 0 is legal";
    # the old 4–8 lower bound was removed on 2026-09-13 — it pushed the model to pad the list with hypotheses)
    hyps = entry.get("hypotheses")
    if not isinstance(hyps, list):
        errors.append("hypotheses is not a list")
    else:
        for h in hyps:
            for k in ("id", "title", "prose", "prediction", "falsified_by"):
                if not h.get(k):
                    errors.append(f"hypothesis {h.get('id','?')} missing '{k}'")
            dn = h.get("derivation_from_network")
            if not isinstance(dn, list) or not dn:
                errors.append(f"hypothesis {h.get('id','?')} missing/empty derivation_from_network")

    # rejected hypotheses
    rej = entry.get("rejected_hypotheses")
    if not isinstance(rej, list):
        errors.append("rejected_hypotheses is not a list")
    else:
        for r in rej:
            for k in ("statement", "reason_rejected"):
                if not r.get(k):
                    errors.append(f"rejected hypothesis missing '{k}'")

    # network
    net = entry.get("network", {})
    nodes = net.get("nodes", [])
    edges = net.get("edges", [])
    for n in nodes:
        for k in ("id", "label", "type", "definition"):
            if not n.get(k):
                errors.append(f"node {n.get('id','?')} missing '{k}'")
    for e in edges:
        if not (e.get("id") and e.get("source") and e.get("target") and e.get("type")):
            errors.append(f"edge missing required field: {e}")
        if not (e.get("mechanism") and e.get("interpretation")):
            errors.append(f"edge {e.get('id','?')} missing mechanism/interpretation")
        t = e.get("type", "")
        parts = [p for p in t.split("/") if p]
        if not parts or any(p not in LEGAL_EDGE_BASE for p in parts):
            errors.append(f"edge illegal type '{t}' (source {e.get('source')}->{e.get('target')})")

    # derivation_from_network id resolvability
    node_ids = {n.get("id") for n in nodes}
    edge_ids = {e.get("id") for e in edges}
    for h in (hyps or []):
        for ref in (h.get("derivation_from_network") or []):
            if ref not in node_ids and ref not in edge_ids:
                errors.append(f"hypothesis {h.get('id','?')} derivation ref '{ref}' not resolvable")

    # reconstruction
    recon = entry.get("reconstruction", {})
    root = recon.get("root", {})
    if root.get("present") is True:
        for k in ("form", "gloss", "prose"):
            if not root.get(k):
                errors.append(f"reconstruction.root missing '{k}'")
        # root.falsification (added 2026-10-03): the generation layer writes "the condition itself", frozen together with root.
        # Iron rule 4: a hypothesis with no falsifiable condition = a feeling (same as the SPEC skeleton: a supposed root is not a root).
        fal = root.get("falsification")
        if not fal:
            errors.append("reconstruction.root missing 'falsification' (the condition itself; "
                          "the evaluation layer later judges whether it was triggered)")
        else:
            fal_s = str(fal).strip()
            if len(fal_s) < 20:
                warnings.append(f"root.falsification too short ({len(fal_s)} chars) — likely too vague")
            soft = re.findall(
                r"(?i)(further research|more study|needs? (?:to be )?(?:re)?(?:examined|studied|investigated|reconsidered)"
                r"|new evidence (?:emerges|comes to light)|if new evidence)",
                fal_s,
            )
            if soft:
                warnings.append(f"root.falsification contains placeholder phrasing {soft[:2]} — "
                                "must name evidence type + source + form (anti-performance rule)")
    chain = recon.get("chain", [])
    for c in chain:
        for k in ("stage", "form", "gloss", "from", "to", "mechanism", "prose"):
            if not c.get(k):
                errors.append(f"chain stage {c.get('stage','?')} missing '{k}'")

    # semantic trajectory sentence_function status
    st = entry.get("semantic_trajectory", {})
    sf = st.get("sentence_function", {})
    if isinstance(sf, dict) and sf.get("status") and sf["status"] not in SENTENCE_STATUS:
        errors.append(f"sentence_function bad status {sf.get('status')}")
    if isinstance(sf, dict) and sf.get("status") == "na" and not sf.get("reason"):
        errors.append("sentence_function status=na but no 'reason'")

    # v0.3: stage.node_id bijection check (E2 hard constraint: trajectory ↔ network one-to-one)
    stages = st.get("stages", []) if isinstance(st.get("stages"), list) else []
    stage_refs = []
    for s in stages:
        nid = s.get("node_id")
        if not nid:
            errors.append(f"stage {s.get('id','?')} missing 'node_id'")
        elif nid not in node_ids:
            errors.append(f"stage {s.get('id','?')} node_id '{nid}' not resolvable to a network node")
        else:
            stage_refs.append(nid)
    dup_refs = {nid for nid in stage_refs if stage_refs.count(nid) > 1}
    if dup_refs:
        errors.append(f"node_id referenced by multiple stages (breaks bijection): {sorted(dup_refs)}")

    # Low-cost mechanical hint for A3 (2026-10-30): an "or" / "／" / "/" in a stage label usually self-exposes
    # "two functions crammed into one station" — the model's own wording: "correction or contradiction".
    # Warning only, never an error: legal uses exist ("actually / in fact" is just coordinate synonymous labelling),
    # but every occurrence deserves a human glance. **This is not a stage-count red line**; it does not look at counts, only at how the label is worded.
    for s in stages:
        lab = s.get("label", "") or ""
        two = bool(re.search(r"\bor\b|／", lab, re.I))
        if not two and "/" in lab:
            # Look only at the part after the last colon: before the colon is a category prefix, after it is the function wording
            tail = lab.split(":")[-1].strip() if ":" in lab else lab
            if "/" in tail:
                parts = [p.strip() for p in tail.split("/") if p.strip()]
                # Two words right next to "/" that are literally very similar → spelling variant (actualy/actually), not two functions
                if len(parts) >= 2 and difflib.SequenceMatcher(
                        None, parts[0].lower()[:12], parts[1].lower()[:12]).ratio() < 0.8:
                    two = True
        if two:
            warnings.append(f"E1 stage {s.get('id','?')} label names more than one function: "
                            f"'{lab[:70]}' — one stage, one job (or state why they cannot be separated)")

    # ── C1 hard assertions (2026-10-30)────────────────────────
    # Background (notes/2026-10-30_缺口清单与补法.md §C1): the prompt stated it and the validator checked it,
    # but what was checked **blocked nothing** (E1 only went into observations, blocks only got counted).
    # Here we add only the ones that **can be judged mechanically**; what cannot (E1 granularity, whether E3 forms are real) is honestly left to humans.
    def _names_tradition(text: str) -> list:
        low = (text or "").lower()
        return [n for n in LANGUAGE_NAMES if re.search(rf"(?<![a-z]){re.escape(n)}(?![a-z])", low)]

    # A1: a cross-disciplinary station must carry "language + form + what happened", not just "via Arabic transmission"
    cdx = entry.get("cross_disciplinary", {}) or {}
    cd_stations = cdx.get("stations")
    if cdx.get("present") is True:
        if not isinstance(cd_stations, list) or not cd_stations:
            errors.append("cross_disciplinary.present=true but no 'stations' — every mediating "
                          "station must name language + term + what happened there (A1)")
        else:
            for i, stn in enumerate(cd_stations, 1):
                for k in ("language", "term", "event"):
                    if not (isinstance(stn, dict) and stn.get(k)):
                        errors.append(f"cross_disciplinary.stations[{i}] missing '{k}'")
            if len(cd_stations) < 2:
                warnings.append(f"E3 cross-disciplinary stations={len(cd_stations)} — "
                                "a single station rarely justifies a separate layer")
        blocks_cd = cdx.get("blocks") or []
        for b in blocks_cd:
            title = b.get("title", "") if isinstance(b, dict) else ""
            # 2026-10-30: downgraded to warn. Was meant to be an error, but there is no reliable word list for "names a tradition" —
            # 'Roman administrative computation' / 'Common-law actual' are both good titles,
            # yet they are not in any language-name list. A machine can judge "is the form written" (stations),
            # but not "is the title specific enough"; the latter goes to humans.
            if not _names_tradition(title):
                warnings.append(f"E3 block title names no listed language/tradition: '{title[:60]}' "
                                f"(manual check — is the station locatable?)")
        # A2: if a register is mentioned, give that register's actual collocations (warn; truth is left to humans)
        for b in blocks_cd:
            if isinstance(b, dict) and len((b.get("prose") or "")) < 200:
                warnings.append(f"E5 thin cross-disciplinary block '{str(b.get('title'))[:40]}' "
                                f"({len(b.get('prose') or '')} chars) — expect concrete collocations")
        langs_in_blocks = " ".join(
            f"{b.get('title','')} {b.get('prose','')}" for b in blocks_cd if isinstance(b, dict)).lower()
        for stn in (cd_stations or []):
            if isinstance(stn, dict) and stn.get("language"):
                if stn["language"].split()[0].lower() not in langs_in_blocks:
                    warnings.append(f"station language '{stn['language']}' never discussed in any block")
    elif cdx.get("present") is False:
        # A1 negative conclusions must also carry scope: naming fewer than 2 traditions = no exclusion was done, just not written
        if len(_names_tradition(cdx.get("reason", ""))) < 2:
            warnings.append("cross_disciplinary.present=false with an unbounded reason — "
                            "a negative conclusion must name the traditions it rules out (A1)")

    # A4: four pragmatic functions, report each missing one (missing item = that item was not written)
    if isinstance(sf, dict) and sf.get("status") == "write":
        prose_low = (sf.get("prose") or "").lower()
        missing = [name for name, pat in SENTENCE_FUNCTION_MARKERS.items()
                   if not re.search(pat, prose_low)]
        if missing:
            errors.append(f"sentence_function missing required sub-function(s): {missing} — "
                          f"four items are mandatory (mitigation/face, self-repair/postposed, "
                          f"negation/interrogation, turn-initial); say 'no instance' if true")

    # E2 stage↔node: a node declared a semantic stage must be referenced by some stage (otherwise trajectory and network disagree)
    for n in nodes:
        t = str(n.get("type", "")).lower().replace("-", " ").replace("_", " ")
        if "semantic" in t and n.get("id") not in stage_refs:
            errors.append(f"node {n.get('id')} is typed a semantic stage but no stage references it")

    # numeric confidence scan (iron rule 1)
    strings = all_strings(entry)
    joined = "\n".join(strings)
    # First mask identifiers such as nodes/edges/stages (N15, E3, s1 …), then scan for numeric confidence.
    # Otherwise "weight (N15)" in the prose of a word like light ("light, not heavy") is misjudged as
    # "weight + number = numeric confidence" — 2026-10-08 bug 2, a pure false positive.
    masked = re.sub(r"\b[A-Za-z]+\d+\b", "IDREF", joined)
    # 2026-10-30 bug 3: **list numbering taken as confidence**. In actually, "…cannot be established with
    # certainty from the surviving record. (1) Anglo-Norman actual…" — that "(1)" is an
    # enumeration index, caught by `certainty … \d` as an error. The cost of this error grew from 10-30 on:
    # C2 requires errors to be rerun, so one false positive = burning a whole tree + marking it FAIL at the end.
    # So two tightenings: ① mask enumeration indices ② the number must be decimal/percentage form, plain integers never count.
    masked = re.sub(r"\(\s*\d{1,3}\s*\)", "ENUMREF", masked)       # (1) (2) (iii not included here)
    masked = re.sub(r"(?m)^\s*\d{1,3}[.)]\s", "ENUMREF ", masked)   # line-initial "1. " numbering
    num_conf = re.findall(
        r"(?i)(?:confidence|certainty|probability|likelihood|weight|score)"
        r"[^\n]{0,25}?(?<![\w.])(?:\d+\.\d+|\d{1,3}\s*%)", masked)
    pct = re.findall(r"\b\d{1,3}(?:\.\d+)?\s*%", joined)
    if num_conf:
        errors.append(f"numeric confidence detected near: {num_conf[:3]}")
    if pct:
        warnings.append(f"percentage literals present (may be prose, not weights): {pct[:5]}")

    # (iron rule 6 removed — generation schema has no graph-metric fields,
    #  so "model narrates centrality/degree" cannot occur structurally; the
    #  keyword scan only produced false positives on ordinary English like
    #  "degree of certainty". See notes on 2026-09-01.)

    # The word-count budget has been removed (2026-09-13): contract §7 "no hard word-count target" —
    # a hard budget pushes the model to satisfy the mechanically checkable word count first and sacrifice the truth that cannot be mechanically checked.
    # The rendered word count is printed for information only in main() and takes no part in the verdict.

    # E1–E8 exhaustiveness thresholds (warn-only, yellow light → manual review; never in the prompt, LESSONS #32)
    # E1 stages: on 2026-10-12 the project owner ruled **downgrade to an observation item** (same disease, same cure as E2 nodes).
    if observations is not None and len(stages) < THRESHOLD_OBSERVE["stages"]:
        observations.append(
            f"E1 semantic stages={len(stages)} (< reference line {THRESHOLD_OBSERVE['stages']}; observation item, not decisive)")
    # E2 nodes: on 2026-10-11 the project owner ruled **downgrade to an observation item** (not in warnings / no effect on PASS-FAIL).
    if observations is not None and len(nodes) < THRESHOLD_OBSERVE["nodes"]:
        observations.append(
            f"E2 network nodes={len(nodes)} (< reference line {THRESHOLD_OBSERVE['nodes']}; observation item, not decisive)")
    if len(edges) < THRESHOLD_WARN["edges"]:
        warnings.append(f"E2b network edges={len(edges)} (< warn {THRESHOLD_WARN['edges']}; fail < 14)")

    # E2c/E2d connectivity (added 2026-11-05).
    # Why added: in cleave_2 the formal chain N1→N11 and the semantic chain N12→N14 have **not a single edge** between them,
    # and N18 (biblical marriage covenant) has no edge at all — a node that is "listed but never wired into the history"
    # has not been explained: why is it there. The old validator had no connectivity check at all.
    cn = connectivity(entry)
    if cn["n_nodes"] > 1 and cn["n_components"] > 1:
        msg = (f"E2c network is split into {cn['n_components']} disconnected components: "
               f"{_describe_comps(cn)} — every node must be reachable from every other node "
               f"through the edge list. A node you listed but never linked into the history is "
               f"a form you have not placed: supply the edge (source/target/mechanism/"
               f"interpretation) or drop it from the node list")
        (errors if CONNECTIVITY_LEVEL == "error" else warnings).append(msg)
    if cn["isolated"]:
        names = "; ".join(f"{i} ('{(cn['labels'].get(i) or '')[:40]}')" for i in cn["isolated"][:6])
        more = f" …{len(cn['isolated'])} in total" if len(cn["isolated"]) > 6 else ""
        msg = (f"E2d isolated node(s) with no edge at all: {names}{more} — a listed form or "
               f"system that no edge touches is not part of the reconstruction")
        (errors if CONNECTIVITY_LEVEL == "error" else warnings).append(msg)

    # E2e weak-verb class ↔ suffix notation (added 2026-11-06, zero-cost pure regex, see the comment above weak_class_check)
    errors.extend(weak_class_check(entry))

    cd = entry.get("cross_disciplinary", {})
    if cd.get("present"):
        blocks = cd.get("blocks", []) if isinstance(cd.get("blocks"), list) else []
        if len(blocks) < THRESHOLD_WARN["blocks"]:
            warnings.append(f"E3 cross-disciplinary blocks={len(blocks)} (< warn {THRESHOLD_WARN['blocks']}; fail < 2)")

    # E4/E5 existence lower bounds (moved out of the prompt; warn-only; regex proxies, better too many yellow lights for humans)
    # Note: E7 (naming a corpus) is not implemented here — see the note below THRESHOLD_WARN at the top of the file.
    ph = entry.get("phonology_orthography") or {}
    if ph.get("present"):
        ipa_variants = re.findall(r"/[^/\s][^/]*/", ph.get("prose", ""))
        if len(ipa_variants) < 2:
            warnings.append(f"E4 phonology IPA variants={len(ipa_variants)} (warn < 2)")
    if cd.get("present"):
        reg_markers = set(re.findall(
            r"\b(?:legal|theological|ecclesiastical|scientific|mathematical|computational|medical|grammatical|philosophical)\b",
            " ".join(all_strings(entry)), re.I))
        if len(reg_markers) < 2:
            warnings.append(f"E5 register markers={len(reg_markers)} (warn < 2)")
    # Legacy heuristic (originally labelled E7, actually a proxy for the removed deep_schema): abstraction-level words in the conclusion.
    # Yellow light only, not decisive; E7 now means "naming a corpus" (currently not implemented).
    concl = entry.get("conclusion", "")
    level_words = set(re.findall(
        r"\b(?:root|etymological|technical|ordinary|discourse|lexical|grammatical|level|schema|opposition|abstraction|invariant)\b",
        concl, re.I))
    if len(level_words) < 3:
        warnings.append(f"conclusion abstraction-words={len(level_words)} (warn < 3; legacy deep-schema proxy)")

    return errors, warnings


# ── minimal deterministic renderer (smoke only) ───────────
def render_md(entry):
    L = []
    m = entry.get("$meta", {})
    L.append(f"# {m.get('word','?')} — a reconstruction\n")
    L.append(f"> **Abstract.** {entry.get('abstract','')}\n")
    o = entry.get("object_of_reconstruction", {})
    L.append("## §1 The object of reconstruction\n")
    L.append(o.get("prose", ""))
    L.append("\n**Functions:** " + ", ".join(o.get("functions", [])) + "\n")
    e = entry.get("evidence_scope_certainty", {})
    L.append("## §2 Evidence, scope, and degrees of certainty\n")
    L.append(e.get("prose", ""))
    if e.get("backbone_summary"):
        L.append(f"\n> backbone: {e['backbone_summary']}\n")
    r = entry.get("reconstruction", {})
    root = r.get("root", {})
    if root.get("present"):
        L.append(f"## §3 Earliest reconstructible ancestor: {root.get('form','')}\n")
        if root.get("gloss"):
            L.append(f"*({root.get('gloss')})*\n")
        L.append(root.get("prose", ""))
        # Falsified-by (SCHEMA-v0.3 §4 render mapping: §3 = form/gloss + prose + Falsified-by)
        if root.get("falsification"):
            L.append(f"\n**Falsified by:** {root['falsification']}\n")
    L.append("\n## §4–8 Derivational & transmission chain\n")
    for c in r.get("chain", []):
        L.append(f"**{c.get('stage')}. {c.get('form','')}** ({c.get('gloss','')}) — `{c.get('from','')} → {c.get('to','')}`")
        L.append(c.get("prose", ""))
    for key, title in [
        ("cross_disciplinary", "§5 Cross-disciplinary interface"),
        ("borrowing_transmission", "§7 Borrowing & transmission"),
    ]:
        obj = entry.get(key, {})
        if obj.get("present"):
            L.append(f"\n## {title}\n")
            blocks = obj.get("blocks") or [{"title": "", "prose": obj.get("prose", "")}]
            for b in blocks:
                if b.get("title"):
                    L.append(f"### {b['title']}\n")
                L.append(b.get("prose", ""))
    st = entry.get("semantic_trajectory", {})
    if st.get("present"):
        L.append("\n## §9 Semantic trajectory\n")
        for s in st.get("stages", []):
            L.append(f"**{s.get('id')} — {s.get('label')}**\n")
            L.append(s.get("prose", ""))
        sf = st.get("sentence_function", {})
        if sf.get("status") == "write":
            L.append("\n### Sentence-level function\n")
            L.append(sf.get("prose", ""))
        elif sf.get("status") == "weakened":
            L.append("\n### Semantic role\n")
            L.append(sf.get("prose", ""))
        elif sf.get("status") == "na":
            L.append(f"\n_(sentence-function section N/A — {sf.get('reason','')})_\n")
    po = entry.get("phonology_orthography", {})
    if po.get("present"):
        L.append("\n## §10 Phonological & orthographic development\n")
        L.append(po.get("prose", ""))
    net = entry.get("network", {})
    L.append("\n## §11 Formal network model\n")
    L.append("### §11.1 Node inventory\n")
    L.append("| id | label | type | definition |")
    L.append("|---|---|---|---|")
    for n in net.get("nodes", []):
        L.append(f"| {n.get('id')} | {n.get('label')} | {n.get('type')} | {n.get('definition')} |")
    L.append("\n### §11.2 Edge types used\n")
    L.append(", ".join(net.get("edge_types_used", [])))
    # Edge-type definition table (revision 2026-09-04: previously only abbreviations were listed, not full names, which created the appearance that "R is undefined".
    # The root cause was missing definition text in the render layer, not undefined types in the JSON layer. Added here, aligned with contract §2.)
    EDGE_DEFS = {
        "G": ("Genetic inheritance", "regular sound-change descent (PIE → Latin)"),
        "M": ("Morphological derivation", "affixation/compounding (actus + -ālis → actualis)"),
        "B": ("Borrowing / lexical transmission", "cross-language borrowing (Latin → French → English)"),
        "C": ("Conceptual translation (calque)", "a concept from one tradition loaded onto an existing word (Greek energeia → Latin actus)"),
        "R": ("Semantic reinforcement", "a parallel form in another language models an independent development (Latin actualiter → English actually)"),
        "S": ("Semantic-pragmatic change", "meaning/pragmatics within a language (in fact → counterexpectation)"),
        "P": ("Phonological / orthographic development", "sound/spelling change (yod coalescence)"),
    }
    L.append("| type | name | meaning |")
    L.append("|---|---|---|")
    for t in net.get("edge_types_used", []):
        if t in EDGE_DEFS:
            name, meaning = EDGE_DEFS[t]
            L.append(f"| {t} | {name} | {meaning} |")
        else:
            L.append(f"| {t} | *(unlisted)* | *(composite or proposed type)* |")
    L.append("\n### §11.3 Edge list\n")
    L.append("| id | source | target | type | mechanism | interpretation |")
    L.append("|---|---|---|---|---|---|")
    for ed in net.get("edges", []):
        L.append(f"| {ed.get('id')} | {ed.get('source')} | {ed.get('target')} | {ed.get('type')} | {ed.get('mechanism','')} | {ed.get('interpretation','')} |")
    # §11.4 / §11.5 (2026-10-30): the prompt has said since v0.3 "computed by script from your edge list",
    # but the script never existed → these two sections were silently dropped. Now added: zero tokens, deterministic, recomputable.
    try:
        import sys as _sys
        from pathlib import Path as _Path
        _sys.path.insert(0, str(_Path(__file__).resolve().parent.parent))
        import network_metrics as _nm
        L.append("\n" + _nm.render_graph_block(net.get("nodes", []), net.get("edges", [])))
        L.append("\n" + _nm.render_metrics_block(net.get("nodes", []), net.get("edges", [])))
    except Exception as exc:                      # noqa: BLE001 — metrics failure must not block rendering
        L.append(f"\n_(§11.4 / §11.5 unavailable: {exc})_")
    cf = entry.get("collateral_family", {})
    if cf.get("present"):
        L.append("\n## §12 Collateral family\n")
        L.append(cf.get("prose", ""))
        L.append("\nMembers: " + ", ".join(cf.get("members", [])))
    L.append("\n## §13 Hypotheses\n")
    for h in entry.get("hypotheses", []):
        L.append(f"### {h.get('id')} — {h.get('title')}\n")
        L.append(h.get("prose", ""))
        L.append(f"\n**Prediction:** {h.get('prediction','')}")
        L.append(f"\n**Falsified by:** {h.get('falsified_by','')}")
        L.append(f"\n**Derivation:** " + ", ".join(h.get("derivation_from_network", [])))
        L.append("")
    L.append("\n## §13a Rejected hypotheses\n")
    for r in entry.get("rejected_hypotheses", []):
        L.append(f"**Rejected:** {r.get('statement','')}")
        L.append(f"\n**Reason rejected:** {r.get('reason_rejected','')}\n")
    L.append("## §14 Conclusion\n")
    L.append(entry.get("conclusion", ""))
    return "\n\n".join(L)


def word_count(md):
    words = re.findall(r"[A-Za-z][A-Za-z'\-]*", md)
    return len(words)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--word", default="actually")
    ap.add_argument("--pos", default="adverb")
    ap.add_argument("--max-tokens", type=int, default=48000)
    args = ap.parse_args()

    api_key, meta = load_profile()
    template = PROMPT_FILE.read_text(encoding="utf-8")
    system = template.replace("{word}", args.word).replace("{pos}", args.pos)

    print(f"🚀 smoke test v0.3: {args.word} ({args.pos}) via {meta['model_id']}")
    content, usage = call_llm(api_key, meta, system,
                              f"Generate the v0.3 research-article JSON for {args.word}. "
                              f"Return only the JSON object.",
                              max_tokens=args.max_tokens)
    entry = extract_json(content)

    obs = []
    errors, warnings = validate(entry, observations=obs)
    md = render_md(entry)
    # Word count for information only: contract §7 "no hard word-count target" (the old ≥3000 warning was removed on 2026-09-13).
    wc = word_count(md)

    SMOKE_DIR.mkdir(parents=True, exist_ok=True)
    json_path = SMOKE_DIR / f"{args.word}_v03.json"
    md_path = SMOKE_DIR / f"{args.word}_v03_rendered.md"
    json_path.write_text(json.dumps(entry, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    md_path.write_text(md + "\n", encoding="utf-8")

    print(f"\n=== RESULT ===")
    print(f"model:        {meta['model_id']}")
    print(f"tokens:       prompt={usage.get('prompt_tokens',0)} completion={usage.get('completion_tokens',0)}")
    print(f"word count:   {wc}")
    print(f"errors:       {len(errors)}")
    for e in errors:
        print(f"  ❌ {e}")
    print(f"warnings:     {len(warnings)}")
    for w in warnings:
        print(f"  ⚠️  {w}")
    print(f"observations: {len(obs)}  (reference items, not decisive)")
    for o in obs:
        print(f"  👁  {o}")
    print(f"\nJSON: {json_path}")
    print(f"MD:   {md_path}")
    print(f"\n{'✅ PASS' if not errors else '❌ FAIL'} (smoke: JSON parsed + rendered; errors listed above are contract violations)")


if __name__ == "__main__":
    main()
