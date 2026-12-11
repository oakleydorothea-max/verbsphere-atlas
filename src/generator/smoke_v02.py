#!/usr/bin/env python3
"""VerbSphere v0.2 smoke test (one-shot mode).

Runs the v0.2 research-article generation prompt against the DeepSeek profile,
produces a single JSON, validates it against SCHEMA-v0.2, renders it to
markdown, and reports word count + rule checks.

Usage:
  python smoke_v02.py --word actually --pos adverb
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
SMOKE_DIR = SPEC_DIR / "smoke"
PROMPT_FILE = SPEC_DIR / "archive" / "GENERATION-PROMPT-v0.2.md"
PROFILE_ID = "95bbc73d-898"

LEGAL_EDGE_BASE = {"G", "M", "B", "C", "R", "S", "P"}
BANDS = {"ESTABLISHED", "HYPOTHESIZED", "CONJECTURE"}
SENTENCE_STATUS = {"write", "na", "weakened"}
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


def load_profile(profile_id: str = PROFILE_ID):
    prof_dir = WEBAPP_DIR / "profiles"
    fernet = Fernet((prof_dir / ".fernet_key").read_bytes())
    api_key = fernet.decrypt((prof_dir / f"{profile_id}.key").read_bytes()).decode()
    meta = json.loads((prof_dir / f"{profile_id}.json").read_text(encoding="utf-8"))
    return api_key, meta


def call_llm(api_key, meta, system, user, max_tokens=16384):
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
    return data["choices"][0]["message"]["content"], data.get("usage", {})


def extract_json(text):
    m = re.search(r"```(?:json)?\s*(\{.*\})\s*```", text, re.DOTALL)
    if m:
        text = m.group(1)
    else:
        start, end = text.find("{"), text.rfind("}")
        if start != -1 and end != -1 and end > start:
            text = text[start:end + 1]
    return json.loads(text)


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


def collect_prose(entry):
    """Collect all prose-ish string fields for the prose word-count budget."""
    parts = []
    for f in ("abstract", "conclusion"):
        v = entry.get(f)
        if isinstance(v, str):
            parts.append(v)
    for key in ("object_of_reconstruction", "evidence_scope_certainty",
                "borrowing_transmission", "phonology_orthography", "collateral_family"):
        obj = entry.get(key)
        if isinstance(obj, dict) and isinstance(obj.get("prose"), str):
            parts.append(obj["prose"])
    recon = entry.get("reconstruction", {})
    root = recon.get("root", {})
    if isinstance(root, dict) and isinstance(root.get("prose"), str):
        parts.append(root["prose"])
    for c in recon.get("chain", []):
        if isinstance(c, dict) and isinstance(c.get("prose"), str):
            parts.append(c["prose"])
    cd = entry.get("cross_disciplinary", {})
    for b in cd.get("blocks", []):
        if isinstance(b, dict) and isinstance(b.get("prose"), str):
            parts.append(b["prose"])
    st = entry.get("semantic_trajectory", {})
    for s in st.get("stages", []):
        if isinstance(s, dict) and isinstance(s.get("prose"), str):
            parts.append(s["prose"])
    sf = st.get("sentence_function", {})
    if isinstance(sf, dict) and isinstance(sf.get("prose"), str):
        parts.append(sf["prose"])
    for h in (entry.get("hypotheses") or []):
        if isinstance(h, dict) and isinstance(h.get("prose"), str):
            parts.append(h["prose"])
    return parts


def validate(entry):
    errors, warnings = [], []

    # top-level fields
    for f in TOP_FIELDS:
        if f not in entry:
            errors.append(f"missing top-level field: {f}")

    # conditional present:false needs reason
    for f in CONDITIONAL:
        obj = entry.get(f)
        if isinstance(obj, dict) and obj.get("present") is False and not obj.get("reason"):
            warnings.append(f"{f} present:false but no 'reason' given")

    # hypotheses count + shape
    hyps = entry.get("hypotheses")
    if not isinstance(hyps, list):
        errors.append("hypotheses is not a list")
    else:
        if not (4 <= len(hyps) <= 8):
            warnings.append(f"hypotheses count={len(hyps)} (contract wants 4–8)")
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
        for k in ("id", "label", "type", "definition", "certainty_band"):
            if not n.get(k):
                errors.append(f"node {n.get('id','?')} missing '{k}'")
        if n.get("certainty_band") and n["certainty_band"] not in BANDS:
            errors.append(f"node {n.get('id')} bad band {n.get('certainty_band')}")
    for e in edges:
        if not (e.get("id") and e.get("source") and e.get("target") and e.get("type") and e.get("certainty_band")):
            errors.append(f"edge missing required field: {e}")
        if not (e.get("mechanism") and e.get("interpretation")):
            errors.append(f"edge {e.get('id','?')} missing mechanism/interpretation")
        t = e.get("type", "")
        parts = [p for p in t.split("/") if p]
        if not parts or any(p not in LEGAL_EDGE_BASE for p in parts):
            errors.append(f"edge illegal type '{t}' (source {e.get('source')}->{e.get('target')})")
        if e.get("certainty_band") and e["certainty_band"] not in BANDS:
            errors.append(f"edge {e.get('source')}->{e.get('target')} bad band")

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
        for k in ("form", "gloss", "certainty_band", "prose"):
            if not root.get(k):
                errors.append(f"reconstruction.root missing '{k}'")
        if root.get("certainty_band") not in BANDS:
            errors.append(f"root bad band {root.get('certainty_band')}")
    chain = recon.get("chain", [])
    for c in chain:
        for k in ("stage", "form", "gloss", "from", "to", "mechanism", "certainty_band", "prose"):
            if not c.get(k):
                errors.append(f"chain stage {c.get('stage','?')} missing '{k}'")

    # semantic trajectory sentence_function status
    st = entry.get("semantic_trajectory", {})
    sf = st.get("sentence_function", {})
    if isinstance(sf, dict) and sf.get("status") and sf["status"] not in SENTENCE_STATUS:
        errors.append(f"sentence_function bad status {sf.get('status')}")
    if isinstance(sf, dict) and sf.get("status") == "na" and not sf.get("reason"):
        errors.append("sentence_function status=na but no 'reason'")

    # numeric confidence scan (iron rule 1)
    strings = all_strings(entry)
    joined = "\n".join(strings)
    num_conf = re.findall(r"(?i)(?:confidence|certainty|probability|likelihood|weight)[^\n]{0,30}\d", joined)
    pct = re.findall(r"\b\d{1,3}(?:\.\d+)?\s*%", joined)
    if num_conf:
        errors.append(f"numeric confidence detected near: {num_conf[:3]}")
    if pct:
        warnings.append(f"percentage literals present (may be prose, not weights): {pct[:5]}")

    # (iron rule 6 removed — generation schema has no graph-metric fields,
    #  so "model narrates centrality/degree" cannot occur structurally; the
    #  keyword scan only produced false positives on ordinary English like
    #  "degree of certainty". See notes on 2026-09-01.)

    # prose budget (all prose fields + abstract + conclusion >= 2400 words)
    prose_wc = len(re.findall(r"[A-Za-z][A-Za-z'\-]*", " ".join(collect_prose(entry))))
    if prose_wc < 2400:
        warnings.append(f"prose word count={prose_wc} (< 2400 budget)")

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
        L.append(root.get("prose", ""))
    L.append("\n## §4–8 Derivational & transmission chain\n")
    for c in r.get("chain", []):
        L.append(f"**{c.get('stage')}. {c.get('form','')}** ({c.get('gloss','')}) — `{c.get('from','')} → {c.get('to','')}` [{c.get('certainty_band','')}]")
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
    L.append("| id | label | type | definition | band |")
    L.append("|---|---|---|---|---|")
    for n in net.get("nodes", []):
        L.append(f"| {n.get('id')} | {n.get('label')} | {n.get('type')} | {n.get('definition')} | {n.get('certainty_band')} |")
    L.append("\n### §11.2 Edge types used\n")
    L.append(", ".join(net.get("edge_types_used", [])))
    L.append("\n### §11.3 Edge list\n")
    L.append("| id | source | target | type | band | mechanism | interpretation |")
    L.append("|---|---|---|---|---|---|---|")
    for ed in net.get("edges", []):
        L.append(f"| {ed.get('id')} | {ed.get('source')} | {ed.get('target')} | {ed.get('type')} | {ed.get('certainty_band')} | {ed.get('mechanism','')} | {ed.get('interpretation','')} |")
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
    ap.add_argument("--max-tokens", type=int, default=16384)
    args = ap.parse_args()

    api_key, meta = load_profile()
    template = PROMPT_FILE.read_text(encoding="utf-8")
    # replace {word} and {pos} placeholders (the prompt uses "{word}" and ({pos}))
    system = template.replace("{word}", args.word).replace("{pos}", args.pos)

    print(f"🚀 smoke test: {args.word} ({args.pos}) via {meta['model_id']}")
    content, usage = call_llm(api_key, meta, system,
                              f"Generate the v0.2 research-article JSON for {args.word}. "
                              f"Return only the JSON object.",
                              max_tokens=args.max_tokens)
    entry = extract_json(content)

    errors, warnings = validate(entry)
    md = render_md(entry)
    wc = word_count(md)

    SMOKE_DIR.mkdir(parents=True, exist_ok=True)
    json_path = SMOKE_DIR / f"{args.word}_v02.json"
    md_path = SMOKE_DIR / f"{args.word}_v02_rendered.md"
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
    print(f"\nJSON: {json_path}")
    print(f"MD:   {md_path}")
    print(f"\n{'✅ PASS' if not errors else '❌ FAIL'} (smoke: JSON parsed + rendered; errors listed above are contract violations)")


if __name__ == "__main__":
    main()
