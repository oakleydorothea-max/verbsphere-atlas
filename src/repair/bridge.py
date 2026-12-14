#!/usr/bin/env python3
"""bridge.py — reconnect a relation network torn in two, and top up cross-disciplinary stations on the way (2026-11-14)

Why this exists
---------------
The validator's E2c requires "every node can reach another node along edges". Once a polysemous word (run / bank / set / spring)
splits into more branches, the model often misses one line between two chains → two separate networks → error → rerun by the rules (2 times by default),
the second pass misses the same place again → the whole tree FAILs, no artifact written. run died that way twice (¥1.92 burnt, no artifact).

That is not a content mistake, it is "the graph missed one line" — exactly the kind of error that can be seen mechanically and patched in place.
So the whole tree is not rerun (6 steps, about ¥0.5–1.9); one question is asked instead:
  "which existing node should this attach to, what relation, one-line mechanism".
The other error in that run (cross-disciplinary present=true but no stations) is the same in nature: the layer was written, the mandatory station was missed.
Both get patched in one call.

Usage
-----
  python3 src/repair/bridge.py --file spec/smoke/batch/run_batch.FAIL.json --dry-run
  python3 src/repair/bridge.py --file spec/smoke/batch/run_batch.FAIL.json --out fixed.json
  python3 src/repair/bridge.py --file <batch.json> --write      # patch in place (saves .bak-<timestamp> first)

Red lines
---------
1. Only add edges, only add stations, **never change an existing field**; after patching, rerun the full validator, not just connectivity.
2. Edges that were added **get their own record** (bridge report); no extra + custom fields stuffed into the edge object (the schema might not accept them).
3. If no valid edge can be had, report the failure honestly; do not force a fake one.
"""
import argparse
import json
import shutil
import sys
import time
from pathlib import Path

SRC = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(SRC / "generator"))

import smoke_v03 as S  # noqa: E402

EDGE_GLOSS = {
    "G": "genetic inheritance (regular sound-change descent)",
    "M": "morphological derivation (affixation / compounding)",
    "B": "borrowing / lexical transmission (cross-language)",
    "C": "conceptual translation / calque",
    "R": "semantic reinforcement from a parallel form",
    "S": "semantic-pragmatic change within a language",
    "P": "phonological / orthographic development",
}

SYS = """You are repairing one gap in an etymology network. You are not rewriting the article.
You output JSON only, nothing else. You do not invent nodes that are not in the lists you are given."""

TPL = """The English word [[WORD]] has an etymology network. Every node is a form; every edge is one historical step between forms.

Right now the network is split into [[NCOMP]] disconnected parts. A node that is listed but never linked into the history is a form that has not been placed, and the whole article is rejected until every node is reachable from every other node through the edge list.

== THE MAIN TRUNK ([[NA]] nodes) ==
[[LIST_A]]

== A STRANDED PART ([[NB]] nodes) ==
[[LIST_B]]

TASK 1 — bridge the gap.
Give the minimum number of edges that attach the stranded part to the main trunk: usually ONE, at most three. Rules:
  · Use ONLY the node ids from the two lists above. Do not add nodes, do not rename anything.
  · Each edge is one real historical step, in the same style as the rest of the network: source, target, type, mechanism (short), interpretation (one sentence).
  · Type codes: [[TYPES]]
  · Direction matters: source is the EARLIER form, target is the LATER form.
  · Prefer the link that is historically true over the link that is merely plausible. If the honest answer is "this branch's attachment is uncertain", still give the best single edge and add "low_confidence": true to that edge.
[[STATIONS]]

Output exactly one JSON object:
{"edges": [{"source": "...", "target": "...", "type": "...", "mechanism": "...", "interpretation": "..."}][[STATIONS_OUT]], "note": "one sentence on what was missing"}"""

TPL_STATIONS = """
TASK 2 — the cross-disciplinary layer claims to be present, but the mandatory "stations" list is missing.
A station is one tradition that the word passed through on its way into this meaning: the language, the actual term in that language, and what happened there. A claim like "via Arabic" without a language + term + event does not count.

The blocks already written for that layer:
[[BLOCKS]]

Give 2 to 4 stations grounded in those blocks. Do not introduce a tradition that the blocks do not discuss.
Each station: {"language": "...", "term": "...", "event": "short clause: what happened to the word at that station"}"""

TPL_STATIONS_OUT = ', "stations": [{"language": "...", "term": "...", "event": "..."}]'


def load_entry(path: Path):
    """Tolerate three on-disk shapes: {entry, errors…} (FAIL file) / {entry} / bare entry."""
    d = json.loads(path.read_text(encoding="utf-8"))
    if isinstance(d, dict) and isinstance(d.get("entry"), dict):
        return d["entry"], d, True
    if isinstance(d, dict) and "network" in d:
        return d, {"entry": d}, False
    raise SystemExit(f"cannot make sense of this file's structure: {path}")


def node_line(n: dict) -> str:
    bits = [f"{n.get('id')}", f"[{n.get('type', '?')}]", n.get("label", "")]
    d = (n.get("definition") or "").strip()
    if d:
        bits.append("— " + (d if len(d) <= 160 else d[:157] + "…"))
    return "  " + " ".join(str(b) for b in bits if b)


def build_prompt(entry: dict, word: str, comps, main_i: int, island_i: int,
                 want_stations: bool) -> str:
    nodes = {n["id"]: n for n in entry["network"]["nodes"]}
    main = "".join(node_line(nodes[i]) + "\n" for i in comps[main_i] if i in nodes)
    isl = "".join(node_line(nodes[i]) + "\n" for i in comps[island_i] if i in nodes)
    p = (TPL.replace("[[WORD]]", word)
            .replace("[[NCOMP]]", str(len(comps)))
            .replace("[[NA]]", str(len(comps[main_i])))
            .replace("[[NB]]", str(len(comps[island_i])))
            .replace("[[LIST_A]]", main.rstrip())
            .replace("[[LIST_B]]", isl.rstrip())
            .replace("[[TYPES]]", "; ".join(f"{k} = {v}" for k, v in EDGE_GLOSS.items())))
    if want_stations:
        blocks = (entry.get("cross_disciplinary") or {}).get("blocks") or []
        bt = "\n".join(f"  · {b.get('title', '')}: {str(b.get('prose', ''))[:600]}"
                       for b in blocks if isinstance(b, dict))
        p = p.replace("[[STATIONS]]", TPL_STATIONS.replace("[[BLOCKS]]", bt or "  (none)"))
        p = p.replace("[[STATIONS_OUT]]", TPL_STATIONS_OUT)
    else:
        p = p.replace("[[STATIONS]]", "").replace("[[STATIONS_OUT]]", "")
    return p


# ── applying the patch ───────────────────────────────────
def next_edge_id(edges) -> int:
    mx = 0
    for e in edges:
        m = str(e.get("id", ""))
        if m.startswith("E") and m[1:].isdigit():
            mx = max(mx, int(m[1:]))
    return mx + 1


def apply_edges(entry: dict, edges: list) -> tuple[list, list]:
    """Add edges only. Returns (added, rejected + reason)."""
    net = entry["network"]
    ids = {n["id"] for n in net["nodes"]}
    have = {(e.get("source"), e.get("target")) for e in net["edges"]}
    nid = next_edge_id(net["edges"])
    added, rejected = [], []
    for e in edges or []:
        if not isinstance(e, dict):
            rejected.append((e, "not an object")); continue
        s, t, ty = e.get("source"), e.get("target"), e.get("type")
        mech, interp = (e.get("mechanism") or "").strip(), (e.get("interpretation") or "").strip()
        if s not in ids or t not in ids:
            rejected.append((e, f"node does not exist: {s} → {t}")); continue
        if s == t:
            rejected.append((e, "points at itself")); continue
        if ty not in EDGE_GLOSS:
            rejected.append((e, f"edge type not among the 7: {ty}")); continue
        if not mech or not interp:
            rejected.append((e, "mechanism / interpretation empty")); continue
        if (s, t) in have:
            rejected.append((e, "this edge already exists")); continue
        new = {"id": f"E{nid}", "source": s, "target": t, "type": ty,
               "mechanism": mech, "interpretation": interp}
        if e.get("low_confidence"):
            new["_bridge_low_confidence"] = True     # record only; if the renderer ignores it, treat it as absent
        net["edges"].append(new)
        have.add((s, t))
        added.append(new)
        nid += 1
    return added, rejected


def apply_stations(entry: dict, stations: list) -> tuple[list, list]:
    cdx = entry.get("cross_disciplinary") or {}
    if cdx.get("present") is not True:
        return [], [(s, "cross_disciplinary.present is not true") for s in (stations or [])]
    if isinstance(cdx.get("stations"), list) and cdx["stations"]:
        return [], [(s, "stations already present, not overwriting") for s in (stations or [])]
    added, rejected = [], []
    for s in stations or []:
        if not isinstance(s, dict):
            rejected.append((s, "not an object")); continue
        if not all((s.get(k) or "").strip() for k in ("language", "term", "event")):
            rejected.append((s, "language / term / event missing")); continue
        added.append({"language": s["language"].strip(), "term": s["term"].strip(),
                      "event": s["event"].strip()})
    if added:
        entry.setdefault("cross_disciplinary", {})["stations"] = added
    return added, rejected


def validate_now(entry) -> dict:
    obs = []
    errs, warns = S.validate(entry, observations=obs)
    cn = S.connectivity(entry)
    return {"errors": errs, "warnings": warns, "observations": obs,
            "n_components": cn["n_components"], "n_nodes": cn["n_nodes"],
            "n_edges": cn["n_edges"], "components": cn["components"],
            "isolated": cn["isolated"], "pass": not errs}


# ── second pass: have another model check whether the line just added holds up (2026-11-14) ───────
REVIEW_SYS = """You are a second reader checking edges that were just added to an etymology network.
You do not rewrite anything. You judge one thing only: does each added edge hold as a historical step?
You may use only the node list given to you. If the dates, forms or languages make the edge impossible
(e.g. the "earlier" form is attested later, the sound change cannot work, the two forms are unrelated),
say so. Answer JSON only."""

REVIEW_TPL = """The English word [[WORD]] has an etymology network. These nodes exist:

[[NODES]]

An automatic repair added the following edges to connect a stranded branch. For each one, decide:

[[EDGES]]

Rules:
  · "holds"   = a defensible historical step given the forms and dates above.
  · "unsure"  = plausible but the given nodes do not settle it (missing date, weak form match).
  · "false"   = contradicts the nodes above: wrong direction, impossible sound change, unrelated forms.
  · Being bold is NOT a reason to mark false. Only a concrete contradiction counts.
Output exactly one JSON object:
{"verdicts": [{"id": "E7", "verdict": "holds|unsure|false", "why": "one sentence"}]}"""


def _node_brief(entry) -> str:
    rows = []
    for n in entry["network"]["nodes"]:
        rows.append(f'  {n.get("id")}: {n.get("form","")} · {n.get("language","")} · '
                    f'{n.get("period") or n.get("date") or "?"} · '
                    f'{(n.get("definition") or "")[:110]}')
    return "\n".join(rows)


def review_added(entry, added, word, api_key, meta, max_tokens=3000):
    """Run one independent judgement on the edges just added. **Record only, do not touch the tree** (deleting an edge breaks the graph again).

    Returns {"verdicts": [...], "usage": {...}, "note": str}; on failure returns {"error": ...}.
    """
    if not added:
        return {"verdicts": [], "note": "no new edges, skipping"}
    lines = []
    for e in added:
        lines.append(f'  {e["id"]}: {e["source"]} → {e["target"]} [{e["type"]}] '
                     f'{e.get("mechanism","")} — {e.get("interpretation","")}')
    prompt = (REVIEW_TPL.replace("[[WORD]]", word)
                       .replace("[[NODES]]", _node_brief(entry))
                       .replace("[[EDGES]]", "\n".join(lines)))
    try:
        content, usage = S.call_llm(api_key, meta, REVIEW_SYS, prompt, max_tokens=max_tokens)
        data = S.extract_json(content) if isinstance(content, str) else content
        vs = (data or {}).get("verdicts") or []
    except Exception as exc:                                     # noqa: BLE001
        return {"error": repr(exc)[:300]}
    keep = {e["id"] for e in added}
    vs = [v for v in vs if isinstance(v, dict) and v.get("id") in keep]
    return {"verdicts": vs, "usage": usage,
            "counts": {k: sum(1 for v in vs if v.get("verdict") == k)
                       for k in ("holds", "unsure", "false")}}


# ── main flow ────────────────────────────────────────────
def repair_entry(entry, word, model="deepseek-v4-flash", max_tokens=6000,
                 check=True, dry_run=False, out=print):
    """Bridge in place and return the repairs report. **Called straight from the pipeline** (no disk writes, no file reads).

    Difference from the CLI: only the dict handed in is touched here; file I/O is left to the caller.
    """
    before = validate_now(entry)
    out(f"[{word}] before: {before['n_nodes']} nodes / {before['n_edges']} edges / "
        f"{before['n_components']} component(s) / errors {len(before['errors'])}")
    for e in before["errors"]:
        out("   ✗ " + str(e)[:160])

    cd = entry.get("cross_disciplinary") or {}
    need_stations = cd.get("present") is True and not cd.get("stations")
    repairs = {"word": word, "model": model,
               "before": {k: before[k] for k in ("n_nodes", "n_edges", "n_components", "pass")},
               "steps": []}
    if before["pass"] and not need_stations:
        out("nothing to do: already connected and the stations are there.")
        repairs["noop"] = True
        repairs["after"] = dict(repairs["before"])
        return repairs
    if dry_run:
        repairs["dry_run"] = True
        return repairs

    api_key, meta = S.load_profile()
    meta = dict(meta, model_id=model)
    comps = before["components"]
    islands = list(range(1, len(comps))) if len(comps) > 1 else []
    added_all = []
    for k, i in enumerate(islands):
        prompt = build_prompt(entry, word, comps, 0, i,
                              want_stations=(need_stations and k == 0))
        tag = f"island{i}"
        t0 = time.time()
        content, usage = S.call_llm(api_key, meta, SYS, prompt, max_tokens=max_tokens)
        data = S.extract_json(content) if isinstance(content, str) else content
        if isinstance(data, list):
            data = {"edges": data}
        added, rej = apply_edges(entry, (data or {}).get("edges"))
        st_add, st_rej = apply_stations(entry, (data or {}).get("stations"))
        if st_add:
            need_stations = False
        added_all += added
        repairs["steps"].append({
            "tag": tag, "seconds": round(time.time() - t0, 1), "usage": usage,
            "note": (data or {}).get("note", ""),
            "edges_added": added, "edges_rejected": rej,
            "stations_added": st_add, "stations_rejected": st_rej,
            "raw_edges": (data or {}).get("edges"),
        })
        out(f"  {tag}: {len(added)} edges added / {len(rej)} rejected · {len(st_add)} stations added "
            f"· {round(time.time() - t0, 1)}s")

    if check and added_all:
        # second pass: the same cheap model in a different role, looking only at "does this line hold up"
        rev = review_added(entry, added_all, word, api_key, meta)
        repairs["review"] = rev
        c = rev.get("counts") or {}
        if rev.get("error"):
            out(f"  independent review: call failed ({rev['error'][:80]}) → treated as not checked")
        else:
            out(f"  independent review: holds {c.get('holds',0)} / unsure {c.get('unsure',0)} / "
                f"does not hold {c.get('false',0)}")
            for v in rev.get("verdicts") or []:
                if v.get("verdict") != "holds":
                    out(f"     · {v.get('id')} {v.get('verdict')}: {v.get('why','')[:120]}")

    after = validate_now(entry)
    repairs["after"] = {k: after[k] for k in ("n_nodes", "n_edges", "n_components", "pass")}
    repairs["after_errors"] = after["errors"]
    out(f"[{word}] after: {after['n_nodes']} nodes / {after['n_edges']} edges / "
        f"{after['n_components']} component(s) / errors {len(after['errors'])}")
    for e in after["errors"]:
        out("   ✗ " + str(e)[:160])
    return repairs


def main():
    ap = argparse.ArgumentParser(description="bridge repair: targeted patching of connectivity / cross-disciplinary stations")
    ap.add_argument("--file", required=True, help="batch.json or *_batch.FAIL.json")
    ap.add_argument("--word", default="", help="word (read from $meta by default)")
    ap.add_argument("--model", default="deepseek-v4-flash")
    ap.add_argument("--max-tokens", type=int, default=6000)
    ap.add_argument("--out", default="", help="write to a new file (default: print only, nothing on disk)")
    ap.add_argument("--write", action="store_true", help="patch in place (saves .bak-<timestamp> first)")
    ap.add_argument("--dry-run", action="store_true", help="assemble the prompt only, do not call the API")
    ap.add_argument("--no-check", action="store_true",
                    help="skip the second independent review (saves a cent; it runs by default)")
    ap.add_argument("--whole", action="store_true",
                    help="join all sub-blocks into one call (the output will be short too); default is per block")
    a = ap.parse_args()

    path = Path(a.file)
    entry, wrapper, is_fail = load_entry(path)
    word = a.word or (entry.get("$meta") or {}).get("word") or path.stem.split("_")[0]

    if a.dry_run:
        before = validate_now(entry)
        comps = before["components"]
        print(f"[{word}] before: {before['n_nodes']} nodes / {before['n_edges']} edges / "
              f"{before['n_components']} component(s) / errors {len(before['errors'])}")
        prompt = build_prompt(entry, word, comps, 0, 1 if len(comps) > 1 else 0,
                              want_stations=False)
        print(f"\n===== prompt ({len(prompt)} chars ≈ {len(prompt)//3} tokens) =====")
        print(prompt[:1600] + ("\n…(truncated)" if len(prompt) > 1600 else ""))
        return 0

    repairs = repair_entry(entry, word, model=a.model, max_tokens=a.max_tokens,
                           check=not a.no_check)
    repairs["file"] = str(path)
    ok = (repairs.get("after") or {}).get("pass")
    print("   verdict:", "✅ PASS (ready for the evaluation rewrite / web page)" if ok
          else "❌ still failing — do not force a release; hand this report to a human")

    if a.write or a.out:
        payload = dict(wrapper) if is_fail else entry
        if is_fail:
            payload["entry"] = entry
        payload["bridge"] = repairs
        if a.write:
            bak = path.with_suffix(path.suffix + f".bak-{time.strftime('%Y%m%d-%H%M%S')}")
            shutil.copy2(path, bak)
            print("   backup:", bak)
            path.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
            print("   written back in place:", path)
        else:
            out = Path(a.out)
            out.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
            out.with_suffix(".bridge-report.json").write_text(
                json.dumps(repairs, ensure_ascii=False, indent=1), encoding="utf-8")
            print("   written out:", out, "+", out.with_suffix(".bridge-report.json"))
    else:
        print("   (nothing on disk; add --write or --out to save)")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
