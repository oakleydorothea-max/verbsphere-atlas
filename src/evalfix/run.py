#!/usr/bin/env python3
"""evalfix/run.py — one command runs the whole "evaluate → merge → fix → re-render → verify" chain.

Step 1 of the six-step route (settled by the project owner on 2026-11-01). **Rough version**: it only
has to run through and finish with validator 0 errors; scoring anchors, false-positive rates, cost
reports and code tidiness are **all out of scope for this version**.

    python3 src/evalfix/run.py                       # default batch_noleak_flash, all three judges
    python3 src/evalfix/run.py --reuse-judges DIR    # reuse existing judge reports, no judge spend
    python3 src/evalfix/run.py --dry-run             # only print stage sizes, no API calls

All stage artifacts land in <batch>/_evalfix/<timestamp>/:
    judges/{astra,gemini31,argon}.md   raw answers from the three judges
    merged.json                        merged fix list ({path, instruction, why})
    fixes.json                         {path: new text} returned by the fixer model
    run.json                           counts / cost / validator verdict / dropped paths

Note: prompt text sent to the judge/fixer models is kept verbatim in Chinese; the parsing around it depends on Chinese punctuation.
"""
import argparse
import json
import os
import re
import shutil
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
PROJ = HERE.parents[1]
sys.path.insert(0, str(PROJ / "src" / "generator"))
sys.path.insert(0, str(PROJ / "src"))
import smoke_v03 as S  # noqa: E402
sys.path.insert(0, str(HERE))
import mapref  # noqa: E402  —— section↔field table / quote hits / duplicate sentences (2026-11-05)

REQUESTY = "https://router.requesty.ai/v1/chat/completions"
JUDGES = [
    ("astra", "openai/gpt-6-astra"),
    ("gemini31", "google/gemini-3.1-pro-preview"),
    ("argon", "vertex/gemini-4-argon"),
]

# 2026-11-14, settled by the project owner: upcoming tests use **a single model**, to see whether a
#   cheap model is enough.
#   python3 src/evalfix/run.py --judges flash
# Alias table (one name = one judge); you can also define "name=full-model-name" yourself, see parse_judges().
JUDGE_ALIASES = {
    "flash": ("flash", "deepseek-v4-flash"),
    "deepseek": ("flash", "deepseek-v4-flash"),
    "astra": ("astra", "openai/gpt-6-astra"),
    "gemini31": ("gemini31", "google/gemini-3.1-pro-preview"),
    "argon": ("argon", "vertex/gemini-4-argon"),
}


def parse_judges(spec):
    """Turn the --judges string into [(tag, model), ...].

    "flash"                  → [("flash", "deepseek-v4-flash")]
    "flash,gpt=openai/gpt-x" → [("flash", ...), ("gpt", "openai/gpt-x")]
    Unknown names are a hard error (no silent skip — a missing judge goes unnoticed).
    """
    out, seen = [], set()
    for raw in (spec or "").split(","):
        raw = raw.strip()
        if not raw:
            continue
        if "=" in raw:
            tag, _, model = raw.partition("=")
            tag, model = tag.strip(), model.strip()
            if not tag or not model:
                raise SystemExit(f"--judges malformed: {raw!r} (expected name=model)")
        else:
            if raw not in JUDGE_ALIASES:
                raise SystemExit(f"--judges unknown {raw!r}; available: "
                                 f"{', '.join(sorted(JUDGE_ALIASES))} or name=model")
            tag, model = JUDGE_ALIASES[raw]
        if tag in seen:                      # same name twice → reports overwrite each other, reject
            raise SystemExit(f"--judges duplicate name: {tag!r}")
        seen.add(tag)
        out.append((tag, model))
    if not out:
        raise SystemExit("--judges is empty")
    return out


# Which judge goes over which channel: Requesty (aggregator, priced in $, reports cost live)
# or profile (DeepSeek direct, priced in CNY, converted to $ from the price table). Added 2026-11-14.
JUDGE_ROUTER = {"flash": "profile"}
# Unit price on the direct channel: CNY / million tokens (measured pin / pout from cost_ledger)
PRICE_CNY_PER_M = {"deepseek-v4-flash": (1.02, 2.04), "deepseek-v4-pro": (3.17, 6.34)}
USD_CNY = 6.671
FIX_BATCH = 12          # how many fields per fix call (too many and the model drops items)


def tok(usage):
    u = usage or {}
    return int(u.get("prompt_tokens") or 0), int(u.get("completion_tokens") or 0)


def log(msg=""):
    print(msg, flush=True)


def trace(outdir, name, rec):
    """For end-to-end visualization: dump "prompt sent + raw answer" to disk.

    Adds files only, never touches existing artifacts; no exception may affect the main flow (added 2026-11-03).
    """
    try:
        d = Path(outdir) / "trace"
        d.mkdir(parents=True, exist_ok=True)
        (d / f"{name}.json").write_text(
            json.dumps(rec, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    except Exception as exc:                                       # noqa: BLE001
        log(f"    ⚠️  trace dump failed (main flow unaffected): {exc}")


# ---------------------------------------------------------------- path helpers
def tokens(path):
    return re.findall(r"[^.\[\]]+|\[\d+\]", path)


def getv(obj, path):
    cur = obj
    for t in tokens(path):
        cur = cur[int(t[1:-1])] if t.startswith("[") else cur[t]
    return cur


def setv(obj, path, val):
    toks = tokens(path)
    cur = obj
    for t in toks[:-1]:
        cur = cur[int(t[1:-1])] if t.startswith("[") else cur[t]
    last = toks[-1]
    if last.startswith("["):
        cur[int(last[1:-1])] = val
    else:
        cur[last] = val


def leaf_paths(obj, prefix=""):
    """Paths of all non-empty string fields (except $meta)."""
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


def parse_json_any(text):
    """Pull JSON out of a model answer — object or array both fine."""
    t = (text or "").strip()
    if not t:
        raise ValueError("empty answer")
    m = re.search(r"```(?:json)?\s*(.+?)\s*```", t, re.DOTALL)
    if m:
        t = m.group(1).strip()
    try:
        return json.loads(t)
    except Exception:                                              # noqa: BLE001
        pass
    for i, ch in enumerate(t):
        if ch in "[{":
            try:
                return json.JSONDecoder().raw_decode(t[i:])[0]
            except Exception:                                      # noqa: BLE001
                continue
    raise ValueError("no parsable JSON found")


# ---------------------------------------------------------------- API
def requesty_key():
    k = os.environ.get("REQUESTY_API_KEY")
    if k:
        return k
    for p in (PROJ / ".env",):
        if p.exists():
            for line in p.read_text(encoding="utf-8").splitlines():
                if line.strip().startswith("REQUESTY_API_KEY"):
                    return line.split("=", 1)[1].strip().strip("\"'")
    raise SystemExit("no REQUESTY_API_KEY (env var or project .env)")


def call_direct(model, user, max_tokens=32000):
    """Go through the DeepSeek direct channel in profile, **without forcing JSON output**.

    Why not reuse smoke_v03.call_llm: that one carries response_format={"type":"json_object"},
    which is for the generation layer producing JSON field by field; a judge writes a markdown
    report, and forcing JSON on it degrades the output.
    """
    api_key, meta = S.load_profile()
    url = (meta["base_url"] or "").rstrip("/") + "/chat/completions"
    body = {"model": model,
            "messages": [{"role": "user", "content": user}],
            "max_tokens": max_tokens,
            "temperature": 0.2}
    req = urllib.request.Request(
        url, data=json.dumps(body).encode(),
        headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=2400) as r:
            d = json.load(r)
    except urllib.error.HTTPError as e:
        msg = e.read().decode()[:400]
        if e.code == 400 and "temperature" in msg.lower():
            body.pop("temperature")
            req = urllib.request.Request(
                url, data=json.dumps(body).encode(),
                headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"})
            with urllib.request.urlopen(req, timeout=2400) as r:
                d = json.load(r)
        else:
            raise
    ch = (d.get("choices") or [{}])[0]
    m = ch.get("message", {}) or {}
    txt = m.get("content") or ""
    if isinstance(txt, list):
        txt = "".join(b.get("text", "") for b in txt if isinstance(b, dict))
    return txt, (d.get("usage") or {})


def call_requesty(model, user, key, max_tokens=32000):
    body = {"model": model, "messages": [{"role": "user", "content": user}],
            "max_tokens": max_tokens, "temperature": 0.2}
    req = urllib.request.Request(
        REQUESTY, data=json.dumps(body).encode(),
        headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=2400) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        msg = e.read().decode()[:400]
        if e.code == 400 and "temperature" in msg.lower():
            body.pop("temperature")
            req = urllib.request.Request(
                REQUESTY, data=json.dumps(body).encode(),
                headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"})
            with urllib.request.urlopen(req, timeout=2400) as r:
                return json.load(r)
        raise RuntimeError(f"{model} HTTP {e.code}: {msg}")


# ---------------------------------------------------------------- stage 1: judges
def stage_judge(mat, outdir, key, reuse=None, max_tokens=32000):
    jdir = outdir / "judges"
    jdir.mkdir(parents=True, exist_ok=True)
    if reuse:
        src = Path(reuse)
        for tag, _ in JUDGES:
            f = src / f"{tag}.md"
            if not f.exists():
                raise SystemExit(f"--reuse-judges is missing {f}")
            shutil.copy(f, jdir / f.name)
        log(f"[1 judges] reusing {len(JUDGES)} reports ({src}), no API calls")
        return {t: (jdir / f"{t}.md").read_text(encoding="utf-8") for t, _ in JUDGES}, 0.0

    prompt = (HERE / "prompt_judge.md").read_text(encoding="utf-8")
    user = prompt + "\n\n===== Material under review =====\n\n" + mat + "\n"
    reports, cost = {}, 0.0
    for tag, model in JUDGES:
        t0 = time.time()
        try:
            if JUDGE_ROUTER.get(tag) == "profile":
                # 2026-11-14: the cheap judge goes DeepSeek direct (same channel as the fixer).
                # Upside: independent of how the aggregator names models, and the per-million-token
                # price is visible at a glance; downside: priced in CNY, converted to $ below from
                # the price table so it can sit in one column with the Requesty judges.
                txt, u = call_direct(model, user, max_tokens)
                u = u or {}
                pt = int(u.get("prompt_tokens") or 0)
                ct = int(u.get("completion_tokens") or 0)
                pin, pout = PRICE_CNY_PER_M.get(model, (0.0, 0.0))
                cny = pt / 1e6 * pin + ct / 1e6 * pout
                c = cny / USD_CNY
                cost += c
                (jdir / f"{tag}.md").write_text(txt, encoding="utf-8")
                reports[tag] = txt
                trace(outdir, f"step10_judge_{tag}", {
                    "kind": "judge", "judge": tag, "model": model, "router": "profile",
                    "system": "", "user": user, "system_chars": 0, "user_chars": len(user),
                    "response": txt, "response_chars": len(txt),
                    "usage": u, "cost_usd": c, "cost_cny": round(cny, 6),
                    "elapsed_sec": round(time.time() - t0, 1),
                    "note": "cheap judge: DeepSeek direct (same channel as the fixer), unit price from the price table",
                })
                log(f"[1 judges] {tag:9s} {time.time()-t0:5.0f}s ans={len(txt)}chars "
                    f"¥{cny:.4f}")
                continue
            d = call_requesty(model, user, key, max_tokens)
        except Exception as exc:                                   # noqa: BLE001
            log(f"[1 judges] {tag} failed: {exc}")
            reports[tag] = ""
            continue
        ch = d["choices"][0]
        m = ch.get("message", {}) or {}
        txt = m.get("content") or ""
        if isinstance(txt, list):
            txt = "".join(b.get("text", "") for b in txt if isinstance(b, dict))
        u = d.get("usage", {}) or {}
        c = float(u.get("cost") or 0)
        cost += c
        (jdir / f"{tag}.md").write_text(txt, encoding="utf-8")
        reports[tag] = txt
        trace(outdir, f"step10_judge_{tag}", {
            "kind": "judge", "judge": tag, "model": model,
            "system": "", "user": user,
            "system_chars": 0, "user_chars": len(user),
            "response": txt, "response_chars": len(txt),
            "usage": u, "cost_usd": c, "elapsed_sec": round(time.time() - t0, 1),
            "note": "the judge gets a single user message made of the prompt_judge.md template plus the material under review (no system)",
        })
        log(f"[1 judges] {tag:9s} {time.time()-t0:5.0f}s finish={ch.get('finish_reason')} "
            f"ans={len(txt)}chars ${c:.4f}")
    return reports, cost


# ---------------------------------------------------------------- stage 2: merge
MERGE_SYS = """You are consolidating one or more independent evaluators' error reports on the same long English etymology article into a single actionable fix list.
(There may be only one evaluator, or several; **do not invent opinions on its behalf just because it is alone**, and do not pad the count.)

Rules:
1. Keep only entries that come with **specific evidence**: exactly which sentence / form / number is wrong, and what the correct fact is.
   Purely stylistic opinions ("too long", "should add a table", "should cover more") are dropped.
2. Several judges flagging the same error → produce one entry, and list which judges in `why` (with only one judge, write it normally).
3. `path` must be copied verbatim from one string in the **Editable path list** below. **Do not invent one, do not reword one.**
4. The article calls edges E1..E30 and nodes N1..N30; in JSON these are network.edges[0].. and network.nodes[0]..
   (**off by one**: E21 ↔ network.edges[20]). Do not get `path` wrong.
5. **Judges speak in "§numbers"; you must first translate them into field paths**: the **"§number ↔ field path" table** is below.
   When a judge says "§3", look at the §3 rows of the table — do not guess from what a field name looks like.
   If a section the judge names maps to several fields (e.g. §4–8 has 12 stations), compare the sentence it quoted against each station and keep the ones that actually match.
6. **When one fact appears in several fields, produce one entry per field**:
   - The **"Sentences the judges quoted → which fields they land in"** block below is a mechanical match (the judge's quoted sentence is searched across the article; it is not model judgement).
     If one quote lands in 3 fields, that sentence is written in all 3 — fix only one and the other two stay wrong.
   - The **"Cross-field duplicate sentences"** block below lists sentences that appear identically in several fields; if the judges' complaint is about that kind of sentence, again produce one entry per occurrence.
   - In that case the instruction must say "the same sentence also appears in field X; fix it there with the same correct fact", so the editor keeps the two consistent.
7. Write the instruction in English for the editor: what is there now, what is wrong, what the correct fact is, and that the rest of the paragraph must not be touched.
   You may quote the English sentence verbatim as a reference.
8. Output **a JSON array**, each element shaped like:
   {"path": "...", "instruction": "...", "why": "astra+gemini31", "confidence": "high|medium"}
   Use confidence=medium for entries that may be wrong but where the judge gave no hard evidence. Output nothing else."""


def stage_merge(reports, batch, outdir, key, model, dry_run=False):
    paths = leaf_paths(batch)
    listed = "\n".join(paths)
    # ↓↓↓ 2026-11-05, second of the three step-5 items: give merge the "§ ↔ path" bridge (breakpoint A)
    smap = mapref.render_map_block(batch)
    hits = mapref.quote_hits(reports, batch)
    dups = mapref.dup_sentences(batch)
    refs = mapref.ref_hits(reports, batch)
    blocks = []
    for tag, _ in JUDGES:
        txt = reports.get(tag) or ""
        if txt.strip():
            blocks.append(f"===== report from judge {tag} =====\n\n{txt.strip()}\n")
    user = (MERGE_SYS
            + "\n\n===== §number ↔ field path table (every section of the rendered article ↔ the field it actually lives in) =====\n\n"
            + smap
            + "\n\n===== Sentences the judges quoted → which fields they land in (mechanical full-text search, not model judgement) =====\n\n"
            + mapref.render_hits_block(hits)
            + "\n\n===== Cross-field duplicate sentences (the same sentence byte-identical in ≥2 fields) =====\n\n"
            + mapref.render_dups_block(dups)
            + "\n\n===== Sections / entity ids the judges named in their own entries (mechanically expanded to fields, not model judgement) =====\n\n"
            + mapref.render_refs_block(refs)
            + f"\n\n===== Editable path list ({len(paths)} entries) =====\n\n" + listed
            + "\n\n" + "\n".join(blocks))
    log(f"[2 merge] input {len(user)} chars ({len(paths)} paths, "
        f"{sum(1 for t,_ in JUDGES if (reports.get(t) or '').strip())} reports)"
        f" · § table {len(mapref.section_map(batch))} rows · quote hits {len(hits)}"
        f" · duplicate sentences {len(dups)} · multi-§ refs {len(refs)} items")
    json.dump({"section_map": mapref.section_map(batch), "quote_hits": hits,
               "dup_sentences": dups, "ref_hits": refs},
              open(outdir / "mapref.json", "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    if dry_run:
        return [], 0.0, hits, dups, refs

    api_key, meta = S.load_profile()
    meta = dict(meta)
    meta["model"] = model
    content, usage = S.call_llm(api_key, meta, "", user, max_tokens=32000)
    (outdir / "merge_raw.md").write_text(content, encoding="utf-8")
    trace(outdir, "step20_merge", {
        "kind": "merge", "model": model,
        "system": MERGE_SYS, "user": user,
        "system_chars": len(MERGE_SYS), "user_chars": len(user),
        "response": content, "response_chars": len(content),
        "usage": usage,
        "note": "merge system is the MERGE_SYS rules; user holds the § table + quote hits + duplicate sentences + editable path list + the three judge reports",
    })
    try:
        items = parse_json_any(content)
    except Exception as exc:                                       # noqa: BLE001
        raise SystemExit(f"[2 merge] cannot parse JSON: {exc} (raw text in merge_raw.md)")
    if isinstance(items, dict):
        items = items.get("items") or items.get("fixes") or []
    good, bad = [], []
    for it in items if isinstance(items, list) else []:
        p = (it or {}).get("path", "")
        if not isinstance(p, str) or p not in paths:
            bad.append(p)
            continue
        if not (it.get("instruction") or "").strip():
            bad.append(p)
            continue
        good.append({"path": p, "instruction": it["instruction"],
                     "why": it.get("why", ""), "confidence": it.get("confidence", "high")})
    # when the same path shows up several times, merge the instructions — otherwise the next dict
    # silently drops the earlier ones
    by_path, order = {}, []
    for it in good:
        if it["path"] in by_path:
            by_path[it["path"]]["instruction"] += "\n\nAlso:\n" + it["instruction"]
            if it["why"] and it["why"] not in by_path[it["path"]]["why"]:
                by_path[it["path"]]["why"] += "+" + it["why"]
        else:
            by_path[it["path"]] = it
            order.append(it["path"])
    merged_n = len(good)
    good = [by_path[p] for p in order]
    cost = float((usage or {}).get("cost") or 0)
    json.dump(good, open(outdir / "merged.json", "w", encoding="utf-8"),
              ensure_ascii=False, indent=1)
    log(f"[2 merge] {merged_n} valid → {len(good)} after merging same-field entries · "
        f"{len(bad)} dropped (path missing or instruction empty) · ${cost:.4f}")
    if bad:
        log(f"         dropped paths: {bad[:8]}{' …' if len(bad) > 8 else ''}")
    return good, cost, hits, dups, refs


# --------------------------------- stage 2.5: add "another occurrence of the same fact"
def stage_expand(items, batch, hits, dups, refs, outdir):
    """Deterministic patch for breakpoint B (2026-11-05):
    merge may still have flagged only one of the occurrences (it is a model, after all). Mechanical
    matching catches it here once more — if a judge-quoted sentence appears in several fields, add
    entries for the remaining ones; same for cross-field duplicate sentences.
    Zero API, zero extra inference; every derived entry keeps a trail (derived_from / matched_quote)."""
    before = len(items)
    items2, derived = mapref.expand_duplicates(items, batch, hits, dups, refs)
    if derived:
        json.dump(derived, open(outdir / "derived_items.json", "w", encoding="utf-8"),
                  ensure_ascii=False, indent=1)
        log(f"[2.5 fill gaps] another occurrence of the same fact: {before} → {len(items2)} entries ({len(derived)} added, zero tokens)")
        for d in derived:
            log(f"           + {d['path']}  ← {d['derived_from']}")
    else:
        log(f"[2.5 fill gaps] nothing to add ({before} entries)")
    return items2


# ---------------------------------------------------------------- stage 3: fix
FIX_SYS = """You are an academic editor fixing local errors in a finished long English etymology article. You receive several
{path, instruction, current} entries: current is the text that field holds now; instruction says what to change and what the correct linguistic fact is.
Requirements: ① **surgical edits only, never rewrite a paragraph**: change exactly the sentence the instruction names, and keep the rest of the paragraph, the examples, the parenthetical notes, the dash style,
the bold/italic conventions, and the [unverified] markers exactly as they are; ② keep writing in English, same academic register, comparable length,
**the new text must be about the same length as current (±20%)**; if current is three thousand words it stays three thousand — do not compress it into a three-hundred-word outline; ③ follow strictly the facts given in the instruction, and **do not invent facts of your own or add new language material**;
④ some entries begin with "this is another occurrence of the same fact" — that means the same error is written twice in the article;
fix the sentence it points at, and **do not deliberately make it inconsistent just because it is mentioned elsewhere**: the same fact must be stated the same way in every field;
⑤ output **a JSON object** whose keys are the path strings and whose values are the complete new text for that field (strings).
Output no explanation, nothing outside the markdown code fence, and do not alter the spelling of the keys."""


def stage_fix(items, batch, outdir, key, model):
    _, meta0 = S.load_profile()
    meta = dict(meta0)
    meta["model"] = model
    api_key, _ = S.load_profile()
    fixes, cost, rejected = {}, 0.0, []
    tin = tout = 0
    for i in range(0, len(items), FIX_BATCH):
        chunk = [{**it, "current": getv(batch, it["path"])} for it in items[i:i + FIX_BATCH]]
        user = ("Below are " + str(len(chunk)) + " fields to fix. Rewrite each one and return only a JSON object.\n\n"
                + json.dumps(chunk, ensure_ascii=False, indent=1))
        try:
            content, usage = S.call_llm(api_key, meta, FIX_SYS, user, max_tokens=32000)
        except Exception as exc:                                   # noqa: BLE001
            log(f"[3 fix] batch {i//FIX_BATCH+1} failed: {exc}")
            continue
        cost += float((usage or {}).get("cost") or 0)
        trace(outdir, f"step30_fix_{i//FIX_BATCH+1}", {
            "kind": "fix", "model": model, "batch": i // FIX_BATCH + 1,
            "system": FIX_SYS, "user": user,
            "system_chars": len(FIX_SYS), "user_chars": len(user),
            "response": content, "response_chars": len(content),
            "usage": usage,
            "note": "fixer system is the FIX_SYS rules (surgical edits), user is the list of fields to rewrite",
        })
        _i, _o = tok(usage)
        tin += _i
        tout += _o
        try:
            got = parse_json_any(content)
        except Exception as exc:                                   # noqa: BLE001
            log(f"[3 fix] batch {i//FIX_BATCH+1} JSON parse failed: {exc}")
            continue
        if isinstance(got, list):
            got = {g["path"]: g.get("text", "") for g in got if isinstance(g, dict)}
        miss = [c["path"] for c in chunk if c["path"] not in got]
        for c in chunk:                       # length gate: models love to squeeze a paragraph into an outline
            new = got.get(c["path"])
            if not (isinstance(new, str) and new.strip()):
                continue
            oldlen = len(c.get("current") or "")
            if oldlen >= 200 and not (0.75 * oldlen <= len(new) <= 1.35 * oldlen):
                rejected.append({"path": c["path"], "old": oldlen, "new": len(new)})
                continue
            fixes[c["path"]] = new
        log(f"[3 fix] batch {i//FIX_BATCH+1}: asked {len(chunk)} got {len(got)}"
            + (f" · missing {miss}" if miss else ""))
    json.dump(fixes, open(outdir / "fixes.json", "w", encoding="utf-8"),
              ensure_ascii=False, indent=1)
    log(f"[3 fix] {len(fixes)} rewrites total · ${cost:.4f} · tokens {tin}+{tout}")
    if rejected:
        log(f"[3 fix] ⛔ {len(rejected)} rejected for abrupt length change (original text kept):")
        for r in rejected:
            log(f"         {r['path']}  {r['old']} → {r['new']} chars")
    json.dump(rejected, open(outdir / "rejected_length.json", "w", encoding="utf-8"),
              ensure_ascii=False, indent=1)
    return fixes, cost, tin, tout


# ---------------------------------------------------------------- stages 4/5: apply + verify
def stage_apply(batch, fixes):
    changed = 0
    for path, new in fixes.items():
        try:
            old = getv(batch, path)
        except Exception:                                          # noqa: BLE001
            continue
        if old != new:
            setv(batch, path, new)
            changed += 1
    return changed


def stage_verify(batch):
    errors, warnings = S.validate(batch, observations=[])
    md = S.render_md(batch)
    try:
        import check_doc as cd
        rep = cd.check(batch, md)
        doc_fails = [f"{r['tag']}: {r['detail']}" for r in rep.fails()]
        doc_look = [f"{r['tag']}: {r['detail']}" for r in rep.rows if not r["ok"] and r["warn"]]
    except Exception as exc:                                       # noqa: BLE001
        doc_fails, doc_look = [f"doccheck failed to start: {exc!r}"], []
    return errors, warnings, md, doc_fails, doc_look


# ---------------------------------------------------------------- main
def main(argv):
    ap = argparse.ArgumentParser()
    ap.add_argument("--batch", default=str(PROJ / "spec/smoke/batch_noleak_flash"))
    ap.add_argument("--tag", default="", help="defaults to auto-finding the single *_batch.json in the directory")
    ap.add_argument("--reuse-judges", default="", help="directory of existing judge reports to reuse")
    ap.add_argument("--judge-model", default="", help="override the judge model (debug only; makes every judge the same model)")
    ap.add_argument("--judges", default="",
                    help="judge list, comma separated. Aliases: flash / astra / gemini31 / argon; "
                         "or name=full-model-name. e.g. --judges flash (one judge, cheapest)")
    ap.add_argument("--fix-model", default="deepseek-v4-flash")
    ap.add_argument("--max-tokens", type=int, default=32000)
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args(argv[1:])

    bdir = Path(a.batch).resolve()
    cands = sorted(p for p in bdir.glob("*_batch.json"))
    if a.tag:
        cands = [p for p in cands if p.name.startswith(a.tag)]
    if len(cands) != 1:
        raise SystemExit(f"{bdir} holds {len(cands)} candidate *_batch.json: "
                         f"{[c.name for c in cands]} —— pick one with --tag")
    jf = cands[0]
    tag = jf.name[:-len("_batch.json")]
    mf = bdir / f"{tag}_batch_rendered.md"
    if not mf.exists():
        raise SystemExit(f"missing rendered article {mf}")

    stamp = time.strftime("%Y%m%d_%H%M%S")
    outdir = bdir / "_evalfix" / stamp
    outdir.mkdir(parents=True, exist_ok=True)
    shutil.copy(jf, outdir / f"{tag}_batch.before.json")
    shutil.copy(mf, outdir / f"{tag}_batch_rendered.before.md")
    log(f"▶ {tag} · output dir {outdir}")
    t0 = time.time()

    batch = json.loads(jf.read_text(encoding="utf-8"))
    mat = mf.read_text(encoding="utf-8")

    global JUDGES
    if a.judges:
        JUDGES = parse_judges(a.judges)
    if a.judge_model:                  # legacy flag: every judge becomes the same model (N copies of one)
        JUDGES = [(t, a.judge_model) for t, _ in JUDGES]
        if len(JUDGES) > 1:
            log("⚠️  --judge-model makes one model sit as several judges; use --judges flash for a single one")
    need_requesty = any(JUDGE_ROUTER.get(t) != "profile" for t, _ in JUDGES)
    key = requesty_key() if need_requesty else ""
    log(f"[0 start] {len(JUDGES)} judges: " +
        " / ".join(f"{t}={m}" for t, m in JUDGES))

    if a.dry_run and not a.reuse_judges:
        reports, c1 = {t: "" for t, _ in JUDGES}, 0.0
        log("[1 judges] dry-run: not calling")
    else:
        reports, c1 = stage_judge(mat, outdir, key, a.reuse_judges or None, a.max_tokens)
    items, c2, hits, dups, refs = stage_merge(reports, batch, outdir, key, a.fix_model, a.dry_run)
    if a.dry_run:
        log("(--dry-run: stopping here, no API calls)")
        return 0
    items = stage_expand(items, batch, hits, dups, refs, outdir)
    fixes, c3, tin, tout = stage_fix(items, batch, outdir, key, a.fix_model)
    changed = stage_apply(batch, fixes)
    errors, warnings, md, doc_fails, doc_look = stage_verify(batch)

    passed = not errors and not doc_fails
    if passed:
        jf.write_text(json.dumps(batch, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        mf.write_text(md + "\n", encoding="utf-8")
        (outdir / "run.json").write_text(json.dumps({
            "tag": tag, "stamp": stamp, "verdict": "PASS",
            "judged": [t for t, _ in JUDGES], "fields": len(items),
            "derived_siblings": sum(1 for it in items if it.get("derived_from")),
            "changed": changed, "doccheck_fail": doc_fails, "doccheck_look": doc_look,
            "warnings": warnings, "cost_usd": round(c1 + c2 + c3, 6),
            "tokens_in": tin, "tokens_out": tout,
            "secs": round(time.time() - t0),
        }, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")

    log("")
    log(f"■ changed {changed}/{len(fixes)} fields · validator error {len(errors)} · "
        f"doccheck fail {len(doc_fails)}")
    for e in errors[:10]:
        log(f"    ✗ {e}")
    for f in doc_fails[:10]:
        log(f"    ✗ {f}")
    log(f"■ cost ${c1 + c2 + c3:.4f} · took {time.time()-t0:.0f}s · verdict "
        f"{'PASS ✅' if passed else 'FAIL ❌ (original files not overwritten)'}")
    return 0 if passed else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
