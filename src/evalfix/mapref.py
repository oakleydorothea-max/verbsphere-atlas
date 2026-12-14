#!/usr/bin/env python3
"""evalfix/mapref.py — "§number ↔ field path" table + a mechanical index of one fact appearing in several places.

Why this is needed (the three items the project owner signed off for step 5, 2026-11-05):
judges read the **rendered article** (§1 … §14), while the fix list consumes **field paths**
(`reconstruction.root.prose`). With no bridge in between, the merge step can only guess from field
names which paragraph a judge meant — the actual failure in the cleave round: judge argon said outright
"§2 and §3 claim there are no reliable cognates outside Germanic, and that does not hold", merge fixed
`rejected_hypotheses[1].reason_rejected` (because the judge quoted the sentence from there), while the
same sentence was **still there verbatim** in `reconstruction.root.prose`.

This module provides pure functions (no API, no side effects):
    section_map(entry)       §1…§14 → field paths (one-to-one with smoke_v03.render_md)
    quote_hits(reports, entry)  sentences quoted by judges → which fields they mechanically match
    dup_sentences(entry)     the same sentence repeated across several fields
    expand_duplicates(...)   turn "another occurrence of the same fact" into fix items automatically

⚠️ Alignment with the renderer: every `sec` in `section_map` must have a matching heading in the
rendered article. `scratch/test_mapref.py` cross-checks against real batch artifacts and errors out
on drift.

Note: prompt text sent to the judge/fixer models is kept verbatim in Chinese; the parsing around it depends on Chinese punctuation.
"""
import re



# ---------------------------------------------------------------- path helpers
# Same implementation as in run.py, copied here to avoid a circular import (5 lines only).
def _tokens(path):
    return re.findall(r"[^.\[\]]+|\[\d+\]", path)


def getv(obj, path):
    cur = obj
    for t in _tokens(path):
        cur = cur[int(t[1:-1])] if t.startswith("[") else cur[t]
    return cur


def leaf_paths(obj, prefix=""):
    out = []
    if isinstance(obj, dict):
        for k, v in obj.items():
            if not prefix and k == "$meta":
                continue
            out += leaf_paths(v, f"{prefix}.{k}" if prefix else k)
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            out += leaf_paths(v, f"{prefix}[{i}]")
    elif isinstance(obj, str) and obj.strip():
        out.append(prefix)
    return out


def _norm(s):
    """Flatten whitespace for "same sentence" comparison. Keeps case (ignored when comparing)."""
    return re.sub(r"\s+", " ", s or "").strip()


def _short(s, n=90):
    s = _norm(s)
    return s if len(s) <= n else s[:n] + "…"


# ---------------------------------------------------------------- 1. section table
def section_map(entry):
    """Return [{"sec","title","paths","note"}] — sections of the rendered article ↔ field paths.

    `sec` is the `## <sec>` block in the rendered article (e.g. "§3"); `paths` keeps appearance order.
    """
    out = []
    all_leaves = leaf_paths(entry)

    def add(sec, title, paths, note=""):
        """Container paths (e.g. `object_of_reconstruction.functions`, `network.edge_types_used`)
        are expanded into real leaf paths — merge can only fill leaves; containers get dropped."""
        real = []
        for p in paths:
            if not p:
                continue
            if p in all_leaves:
                real.append(p)
                continue
            real += [q for q in all_leaves
                     if q.startswith(p + ".") or q.startswith(p + "[")]
        out.append({"sec": sec, "title": title, "paths": real, "note": note})

    add("abstract", "Abstract", ["abstract"])
    add("§1", "The object of reconstruction",
        ["object_of_reconstruction.prose", "object_of_reconstruction.functions"])
    add("§2", "Evidence, scope, and degrees of certainty",
        ["evidence_scope_certainty.prose", "evidence_scope_certainty.backbone_summary"])

    root = (entry.get("reconstruction") or {}).get("root") or {}
    if root.get("present"):
        add("§3", f"Earliest reconstructible ancestor: {root.get('form', '')}",
            ["reconstruction.root.prose", "reconstruction.root.form",
             "reconstruction.root.gloss", "reconstruction.root.falsification"],
            note="the \"Falsified by:\" line is also in this section")

    chain = (entry.get("reconstruction") or {}).get("chain") or []
    for i, c in enumerate(chain):
        add(f"§4–8 station {i + 1}",
            f"chain {c.get('stage', '?')}. {c.get('form', '')}",
            [f"reconstruction.chain[{i}].prose", f"reconstruction.chain[{i}].form",
             f"reconstruction.chain[{i}].gloss", f"reconstruction.chain[{i}].mechanism"],
            note="this station is one paragraph inside the §4–8 section, not a numbering of its own")
    if chain:
        add("§4–8", "Derivational & transmission chain (the whole section)",
            [f"reconstruction.chain[{i}].prose" for i in range(len(chain))],
            note=f"when a judge says only \"§4–8\" without naming a station, all {len(chain)} stations may be the target")

    for key, sec, title in (("cross_disciplinary", "§5", "Cross-disciplinary interface"),
                            ("borrowing_transmission", "§7", "Borrowing & transmission")):
        obj = entry.get(key) or {}
        if not obj.get("present"):
            continue
        blocks = obj.get("blocks") or []
        if blocks:
            for j, b in enumerate(blocks):
                add(f"{sec} block {j + 1}", (b or {}).get("title") or "(untitled block)",
                    [f"{key}.blocks[{j}].prose", f"{key}.blocks[{j}].title"])
        else:
            add(sec, title, [f"{key}.prose"])
        if obj.get("stations"):
            add(f"{sec} stations", "mediating stations",
                [f"{key}.stations[{k}].{f}" for k in range(len(obj["stations"]))
                 for f in ("language", "term", "event")])

    st = entry.get("semantic_trajectory") or {}
    if st.get("present"):
        for i, s in enumerate(st.get("stages") or []):
            add(f"§9 station {i + 1}", f"{s.get('id', '?')} — {s.get('label', '')}",
                [f"semantic_trajectory.stages[{i}].prose",
                 f"semantic_trajectory.stages[{i}].label"])
        sf = st.get("sentence_function") or {}
        if sf.get("prose"):
            sub = {"write": "Sentence-level function",
                   "weakened": "Semantic role"}.get(sf.get("status", ""), "sentence function")
            add("§9 " + sub, sub, ["semantic_trajectory.sentence_function.prose"])

    if (entry.get("phonology_orthography") or {}).get("present"):
        add("§10", "Phonological & orthographic development",
            ["phonology_orthography.prose"])

    net = entry.get("network") or {}
    nodes = net.get("nodes") or []
    edges = net.get("edges") or []
    add("§11.1", "Node inventory",
        [f"network.nodes[{i}].{f}" for i in range(len(nodes)) for f in ("label", "definition")],
        note="N15 in the article = network.nodes[14] (always off by one); node order: "
             + ",".join(str(n.get("id")) for n in nodes))
    add("§11.2", "Edge types used", ["network.edge_types_used"])
    add("§11.3", "Edge list",
        [f"network.edges[{i}].{f}" for i in range(len(edges))
         for f in ("mechanism", "interpretation")],
        note="E21 in the article = network.edges[20] (always off by one)")
    add("§11.4", "Graph (computed from the edge table)", [],
        note="this section is **computed** by src/network_metrics.py from the edge table, not an editable field — "
             "a judge's comment here can only be traced back to a node in §11.1 or an edge in §11.3")
    add("§11.5", "Centrality and paths (computed centralities / paths)", [],
        note="same as above: computed numbers; to change them you must change the edge table, editing the prose does nothing")
    add("§11", "Formal network model (the whole §11.1–§11.5 section)",
        [], note="when a judge says only \"§11\" without a subsection, look at the §11.1 nodes / the §11.3 edge table")

    cf = entry.get("collateral_family") or {}
    if cf.get("present"):
        add("§12", "Collateral family",
            ["collateral_family.prose", "collateral_family.members"])

    for i, h in enumerate(entry.get("hypotheses") or []):
        add(f"§13 {h.get('id', '?')}", h.get("title", ""),
            [f"hypotheses[{i}].{f}" for f in ("prose", "prediction", "falsified_by", "title")])
    for i, r in enumerate(entry.get("rejected_hypotheses") or []):
        add(f"§13a item {i + 1}", _short(r.get("statement", "")),
            [f"rejected_hypotheses[{i}].statement",
             f"rejected_hypotheses[{i}].reason_rejected"])
    add("§14", "Conclusion", ["conclusion"])
    return out


def render_map_block(entry):
    """Render section_map into plain text for the model. Long paths collapse to `network.nodes[*].definition`."""
    lines = []
    for row in section_map(entry):
        paths = row["paths"]
        shown = paths
        if len(paths) > 6:
            head = ", ".join(paths[:4])
            shown = [f"{head} …({len(paths)} fields of this kind)"]
        line = f"{row['sec']} [{row['title'][:70]}] → " + (" | ".join(shown) if shown else "(no editable field)")
        if row.get("note"):
            line += f"\n      · {row['note']}"
        lines.append(line)
    return "\n".join(lines)


# ---------------------------------------------------------------- 2. sentences quoted by judges
_QUOTE_PAT = re.compile(
    r"[\"“]([^\"”]{25,400})[\"”]"          # "..." / “...”
    r"|「([^「」]{25,400})」"                # CJK quotes (judges use these heavily; measured 2026-11-05)
    r"|`([^`]{25,400})`"                   # `...`
)


def quote_hits(reports, entry, max_quotes=40):
    """Pull the quoted sentences out of judge reports and mechanically match them to field paths.

    Returns [{"judge","quote","paths"}], keeping only quotes that **really are found in the material**
    (sentences the judge paraphrased/rewrote are not found and stay unlisted — better too few than a
    false lead).
    """
    leaves = leaf_paths(entry)
    hay = {p: _norm(getv(entry, p)).lower() for p in leaves}
    hits, seen = [], set()
    for tag, txt in reports.items():
        if not (txt or "").strip():
            continue
        for m in _QUOTE_PAT.finditer(txt):
            q = _norm(m.group(1) or m.group(2) or m.group(3) or "")
            if len(q) < 25:
                continue
            key = q.lower()
            if key in seen:
                continue
            # search field by field (also allow a truncated quote: first 60 chars as substring probe)
            probes = [key]
            if len(key) > 60:
                probes.append(key[:60])
            found = [p for p in leaves if any(pr in hay[p] for pr in probes)]
            if not found:
                continue
            seen.add(key)
            hits.append({"judge": tag, "quote": q, "paths": found})
            if len(hits) >= max_quotes:
                return hits
    return hits


def render_hits_block(hits):
    if not hits:
        return "(no sentence quoted by the judges was found verbatim in the material — cross-check the section table above using the §numbers)"
    lines = []
    for i, h in enumerate(hits, 1):
        where = "、".join(h["paths"])
        lines.append(f"{i}. (quoted by {h['judge']}) \"{_short(h['quote'], 110)}\"\n"
                     f"   mechanically matched to {len(h['paths'])} fields: {where}")
    return "\n".join(lines)


# ------------------------------------------------- 2b. the "§number / entity id" a judge wrote itself
# Measured (2026-11-05, a real miss in the cleave_2 round): judge argon wrote
#     "Middle Dutch cleven descends from … (§11.3 E6; see also §12)"
# merge only fixed E6 (`network.edges[5].mechanism`), while the a-umlaut attribution in §12
# (`collateral_family.prose`) **is still wrong to this day**. The judge had already flagged both
# spots and we did not use it. This section turns "§number" and entity ids like "E6 / N4" into field
# paths — purely mechanical, zero inference.
_REF_SEC = re.compile(r"§\s*([0-9]{1,2}(?:\.[0-9]{1,2})?[a-z]?)")
_REF_ENT = re.compile(r"\b([EN])\s?([0-9]{1,3})\b")


def _bullets(txt):
    """Split judge reports into bullets (they are basically one per `- ` line)."""
    out = []
    for raw in (txt or "").splitlines():
        s = raw.strip()
        if not s:
            continue
        if s.startswith(("-", "*", "•")) or re.match(r"^\d{1,2}[.、)]", s):
            out.append(s)
    return out or ([txt.strip()] if (txt or "").strip() else [])


def _paths_for_sec(rows, sec):
    """`sec` arrives as a bare number ("11.3"); the table has the § prefix ("§11.3").
    §11 → counts as §11.1/§11.3; §3 → only §3 (must not swallow §13a as well);
    §4 → means the §4–8 chain (take only each station's prose, do not count form/gloss as "editable prose")."""
    want = sec if sec.startswith("§") else "§" + sec
    bare = want[1:]
    hit = []
    if want == "§4":
        return [p for row in rows if row["sec"].startswith("§4–8")
                for p in row["paths"] if p.endswith(".prose")]
    for row in rows:
        s = row["sec"]
        if s == want or s.startswith(want + " "):
            hit += row["paths"]
        elif re.fullmatch(r"§[0-9]+", want) and re.match(rf"§{bare}\.[0-9]", s):
            hit += row["paths"]          # a top-level number like §11 → covers all its sub-sections
    return hit


# When a judge writes "§4–8 step 3" / "station 3" / "item 3" (the older Chinese-language reports wrote "§4–8 第3站"),
# it means the Nth node on the chain — map straight to chain[i]
_REF_CHAIN_STEP = re.compile(
    r"§\s*4\s*[–\-]\s*8\s*(?:第\s*([0-9]{1,2})\s*[步站]|(?:step|station|item|entry|node)\s*([0-9]{1,2}))")


def ref_hits(reports, entry, max_items=60):
    """§number / E·N entity ids written in each judge bullet → implicated fields (mechanical expansion, not a model call).

    Returns [{"judge","bullet","secs","ents","paths"}], keeping only bullets with **≥2 implicated fields** —
    a single-spot bullet has no "other occurrence" problem, so it is left out (saves tokens, less noise).
    """
    rows = section_map(entry)
    net = entry.get("network") or {}
    n_nodes, n_edges = len(net.get("nodes") or []), len(net.get("edges") or [])
    out = []
    for tag, txt in reports.items():
        for b in _bullets(txt):
            secs = sorted(set(_REF_SEC.findall(b)))
            ents = []
            for kind, num in _REF_ENT.findall(b):
                k = (kind, int(num))
                if k not in ents:
                    ents.append(k)
            paths_sec, paths_ent = [], []
            for s in secs:
                paths_sec += _paths_for_sec(rows, s)
            for m in _REF_CHAIN_STEP.finditer(b):
                i = int(m.group(1) or m.group(2)) - 1
                paths_sec += [f"reconstruction.chain[{i}].prose",
                              f"reconstruction.chain[{i}].mechanism"]
            for kind, num in ents:
                i = num - 1
                if kind == "E" and 0 <= i < n_edges:
                    paths_ent += [f"network.edges[{i}].mechanism",
                                  f"network.edges[{i}].interpretation"]
                if kind == "N" and 0 <= i < n_nodes:
                    paths_ent += [f"network.nodes[{i}].definition",
                                  f"network.nodes[{i}].label"]
            # "§11.3 E6": the §11.3 covers **all** edges, so expanding it directly would become
            # dozens of fields of noise. With an entity id present, the entity id wins and the broad
            # number only contributes "the sections that are not network.*" (e.g. §12, §10).
            if paths_ent:
                paths = paths_ent + [p for p in paths_sec if not p.startswith("network.")]
            else:
                paths = paths_sec
            seen, uniq = set(), []
            for p in paths:
                if p not in seen:
                    seen.add(p)
                    uniq.append(p)
            if len(uniq) < 2:
                continue
            out.append({"judge": tag, "bullet": _short(b, 140),
                        "secs": ["§" + s for s in secs],
                        "ents": [f"{k}{n}" for k, n in ents],
                        "paths": uniq})
            if len(out) >= max_items:
                return out
    return out


def _compact(paths, keep=5):
    """Fold `x.members[0]…[7]` into `x.members[*] (8 items)` so model and human see the point at a glance."""
    groups, order, single = {}, [], []
    for p in paths:
        m = re.match(r"^(.*\[)[0-9]+\](.*)$", p)
        if m:
            key = m.group(1) + "*]" + m.group(2)
            if key not in groups:
                groups[key] = 0
                order.append(key)
            groups[key] += 1
        else:
            single.append(p)
    out = list(single)
    for k in order:
        out.append(k if groups[k] == 1 else f"{k} ({groups[k]} items)")
    return out if len(out) <= keep else out[:keep] + [f"…{len(out)-keep} more"]


def render_refs_block(refs):
    if not refs:
        return "(no judge named 2 or more sections / entity ids inside one entry)"
    lines = []
    for i, r in enumerate(refs, 1):
        marks = ", ".join(r["secs"] + [e for e in r["ents"] if e[0] == "E" or e[0] == "N"])
        lines.append(f"{i}. ({r['judge']}) {marks}\n"
                     f"   Original: {r['bullet']}\n"
                     f"   → fields the judge itself named ({len(r['paths'])}): "
                     f"{', '.join(_compact(r['paths']))}")
    return "\n".join(lines)


# ---------------------------------------------------------------- 3. duplicate sentences
_SENT_SPLIT = re.compile(r"(?<=[.!?])[\"')\]]?\s+(?=[A-Z“\"(])")


def _sentences(text):
    return [s for s in _SENT_SPLIT.split(_norm(text)) if len(s.split()) >= 6]


def dup_sentences(entry, min_words=12, max_items=30):
    """One sentence (≥min_words words) appearing in ≥2 different fields → one error, two places left.

    Compares only byte-identical sentences (no fuzzy matching): better to miss one than to hand merge a false lead.
    """
    leaves = leaf_paths(entry)
    index = {}
    for p in leaves:
        try:
            txt = getv(entry, p)
        except Exception:                                          # noqa: BLE001
            continue
        if not isinstance(txt, str):
            continue
        for s in _sentences(txt):
            if len(s.split()) < min_words:
                continue
            key = s.lower()
            index.setdefault(key, set()).add(p)
    dups = [{"sentence": k, "paths": sorted(v)} for k, v in index.items() if len(v) >= 2]
    dups.sort(key=lambda d: (-len(d["paths"]), -len(d["sentence"])))
    return dups[:max_items]


def render_dups_block(dups):
    if not dups:
        return "(no sentence found identical across fields)"
    return "\n".join(f"{i}. \"{_short(d['sentence'], 130)}\"\n   → {len(d['paths'])} places: "
                     f"{', '.join(d['paths'])}"
                     for i, d in enumerate(dups, 1))


# ---------------------------------------------------------------- 4. auto-add entries
_PROSE_TAIL = (".prose", ".mechanism", ".interpretation", ".definition", ".reason_rejected",
               ".statement", ".falsification", ".backbone_summary", ".gloss")


def prose_paths(paths):
    """Keep only fields that can hold a sentence.

    Something like `collateral_family.members[0..7]` is one word in a list and will not read
    "the a-umlaut attribution"; counting those as "another occurrence of the same fact" only blows the
    quota wide open (measured: that is how the §12 group got pushed out of the top 8).
    """
    return [p for p in paths
            if p.endswith(_PROSE_TAIL) or p in ("abstract", "conclusion")]


def expand_duplicates(items, entry, hits, dups, refs=None, max_per_item=3, max_added=8):
    """Turn "another occurrence of the same fact" into extra fix items (deterministic, no model).

    Rules (fewer rather than more):
      1) §numbers / E·N ids the judge bullet itself names (refs) → add one item per such field;
         ← this rule exists to fix that real miss in cleave_2 (§11.3 E6 was fixed, §12 was not)
      2) the judge's quoted sentence lands in several fields and one of them is already in the list
         → add one item for the others;
      3) the current text of a field in the list contains a "cross-field duplicate sentence"
         → add one item for the other occurrence (only when the first one was flagged for fixing).
    Returns (items, derived); every entry in derived carries `derived_from` for auditing.
    """
    refs = refs or []
    have = {it["path"] for it in items}
    derived = []
    qmap = {}
    for h in hits:
        if len(h["paths"]) > 1:
            qmap.setdefault(h["quote"], h["paths"])
    by_path_dups = {}
    for d in dups:
        for p in d["paths"]:
            by_path_dups.setdefault(p, []).append(d)

    # First pass: collect every candidate (taking the first N without dedup → weak signals would push
    # strong ones out; that is exactly how §12 got missed: the first 8 slots went to abstract / edges[0])
    PRIO = {"ref_ent": 0, "ref": 1, "quote": 2, "dup": 3}
    cands = {}
    order = 0
    for it in list(items):
        if _safe_get(entry, it["path"]):
            cur = _norm(str(getv(entry, it["path"]))).lower()
        else:
            cur = ""
        sibs = []
        # 1) fields the judge itself flagged (strongest signal: writing two § at once means "flagged both")
        #    only "narrow" groups (≤8 fields) count: something like "§10 contradicts §11.3", which
        #    expands to dozens of fields, is fine as a hint to merge but wild shooting for auto-fixing.
        for r in refs:
            sub = prose_paths(r["paths"])
            if it["path"] not in sub or len(sub) > 8:
                continue
            # a judge writing "§11.3 E6; see also §12" (specific entity id + another section) = hardest evidence:
            # they are saying "both places read like this". Two bare section numbers, by contrast, is much weaker.
            kind = "ref_ent" if r["ents"] else "ref"
            for p in sub:
                if p != it["path"]:
                    sibs.append((p, f"the judge named both {', '.join(r['secs'] + r['ents'])}", kind))
        # 2) a quoted sentence mechanically hitting several fields
        for quote, paths in qmap.items():
            if it["path"] not in paths or quote.lower() not in cur:
                continue
            for p in paths:
                if p != it["path"]:
                    sibs.append((p, f"“{_short(quote, 160)}”", "quote"))
        # 3) cross-field duplicate sentences
        for d in by_path_dups.get(it["path"], []):
            for p in d["paths"]:
                if p != it["path"]:
                    sibs.append((p, f"“{_short(d['sentence'], 160)}”", "dup"))
        taken = 0
        for p, quote, kind in sibs:
            if p in have or taken >= max_per_item:
                continue
            cand = {"path": p, "from": it["path"], "quote": quote, "kind": kind,
                    "prio": PRIO[kind], "order": order, "item": it}
            order += 1
            old = cands.get(p)
            if old is None or (cand["prio"], cand["order"]) < (old["prio"], old["order"]):
                cands[p] = cand
            taken += 1

    # Second pass: take the top N by signal strength (same strength → appearance order)
    picked = sorted(cands.values(), key=lambda c: (c["prio"], c["order"]))[:max_added]
    picked.sort(key=lambda c: (c["prio"], c["order"]))
    for c in picked:
        it = c["item"]
        why = {"ref_ent": "the judge named a specific entity id in the same remark and pointed at another section",
               "ref": "the judge named two sections in the same remark",
               "quote": "both places quote the same sentence from the article",
               "dup": "two places repeat the same sentence verbatim"}[c["kind"]]
        instr = (f"This is **another occurrence of the same fact** (the same thing as {c['from']}, "
                 f"found by mechanical matching; {why}: {c['quote']})\n"
                 f"fix this occurrence to the standard asked for below, and **do not change a single character of the rest of this paragraph**:\n"
                 f"{it['instruction']}")
        derived.append({"path": c["path"], "instruction": instr, "why": f"derived from {c['from']}",
                        "confidence": it.get("confidence", "high"),
                        "derived_from": c["from"], "match": c["kind"],
                        "matched": _short(c["quote"], 200)})
    return items + derived, derived


def _safe_get(entry, path):
    try:
        getv(entry, path)
        return True
    except Exception:                                              # noqa: BLE001
        return False
