#!/usr/bin/env python3
"""paper.py — paper-style (academic) renderer

Input: one batch directory (containing <word>_batch.json + <word>_batch_rendered.md)
Output: a single-file HTML page (no external dependencies, opens offline)

    python3 src/display/paper.py --batch spec/smoke/batch_noleak_flash
    python3 src/display/paper.py --batch <dir> --out /tmp/x.html --open-word actually

Step 2 of the six-step route, "rough cut": being able to see nodes, edges and
hypotheses is enough. Not done here: confidence computation, interactive
filtering, search, multi-word listing.
"""
from __future__ import annotations

import argparse
import html as H
import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
PROJ = HERE.parents[1]
sys.path.insert(0, str(PROJ / "src"))

try:
    import markdown as MD
except ImportError:                                                # noqa: BLE001
    raise SystemExit("missing the markdown package: pip install markdown")

import network_metrics as NM                                        # noqa: E402

STYLE = (HERE / "paper_style.css").read_text(encoding="utf-8")

EDGE_COLORS = {
    "G": "#a94a2b", "M": "#2b6f69", "B": "#6a55a3",
    "C": "#a4802a", "S": "#28619f", "P": "#8b8474",
}
EDGE_NAMES = {
    "G": "genetic", "M": "morphological", "B": "borrowing",
    "C": "conceptual", "S": "semantic", "P": "phonological",
}


# ────────────────────────────────────────────── markdown → html
def _tight_tables(md: str) -> str:
    """Table rows in the rendered draft have blank lines between them, which
    python-markdown's table extension does not recognise — put them back together."""
    lines = md.split("\n")
    out: list[str] = []
    for i, ln in enumerate(lines):
        if ln.strip() == "":
            nxt = next((l for l in lines[i + 1:] if l.strip()), "")
            if out and out[-1].lstrip().startswith("|") and nxt.lstrip().startswith("|"):
                continue
        out.append(ln)
    return "\n".join(out)


def md_to_html(md: str) -> str:
    return MD.markdown(_tight_tables(md), extensions=["tables", "fenced_code", "sane_lists"])


def _slug(text: str) -> str:
    return "s" + re.sub(r"[^0-9a-zA-Z]+", "", text)[:12]


def decorate(html: str) -> tuple[str, list[tuple[int, str, str]]]:
    """Add anchors to headings, split "§N title" into number + body, and wrap
    tables in a scrolling container.

    Returns (html, toc), toc = [(level, id, display text)]
    """
    toc: list[tuple[int, str, str]] = []
    seq = [0]

    def one(m: re.Match) -> str:
        lv = int(m.group(1)[1])
        inner = m.group(2)
        text = H.unescape(re.sub(r"<[^>]+>", "", inner)).strip()
        if lv == 2:
            seq[0] += 1
            hid = f"sec{seq[0]}"
            num, rest = "", text
            mm = re.match(r"^§\s*([0-9]+[a-z]?(?:\s*[–-]\s*[0-9]+[a-z]?)?)\s*(.*)$", text)
            if mm:
                num, rest = "§" + mm.group(1).replace(" ", ""), mm.group(2)
            toc.append((2, hid, (num + " " + rest).strip() or text))
            head = f'<span class="num">{H.escape(num)}</span>' if num else ""
            return f'<h2 id="{hid}">{head}{H.escape(rest) if num else inner}</h2>'
        if lv == 3:
            hid = _slug(text) + str(seq[0])
            toc.append((3, hid, text))
            return f'<h3 id="{hid}">{inner}</h3>'
        return m.group(0)                       # h4: left as is, not added to the TOC

    html = re.sub(r"<(h[234])[^>]*>(.*?)</\1>", one, html, flags=re.S)
    html = html.replace("<table>", '<div class="tbl"><table>').replace("</table>", "</table></div>")
    return html, toc


def _split_paragraphs(text: str, soft: int = 380, max_sent: int = 3) -> list[str]:
    """Break a long abstract into readable paragraphs.

    Rule: split at sentence ends (. ? ! followed by a space); start a new
    paragraph once `soft` characters or `max_sent` sentences have accumulated;
    semicolons do not split (a run of coordinated clauses is still one breath).
    If it cannot be split, return the text unchanged — never drop a character.
    """
    text = re.sub(r"\s+", " ", text).strip()
    if not text:
        return []
    sents = re.split(r"(?<=[.!?])\s+(?=[A-Z0-9“\"'(\[])|\s+(?=\(\d)", text)
    sents = [s.strip() for s in sents if s.strip()]
    if not sents:
        return [text]
    paras: list[str] = []
    buf = ""
    cnt = 0
    for s in sents:
        buf = (buf + " " + s).strip() if buf else s
        cnt += 1
        if len(buf) >= soft or cnt >= max_sent:
            paras.append(buf)
            buf, cnt = "", 0
    if buf:
        if paras and len(buf) < 120:          # tail too short: merge it back into the previous paragraph
            paras[-1] = paras[-1] + " " + buf
        else:
            paras.append(buf)
    return paras


def split_abstract(md: str) -> tuple[str, str]:
    """Pull the abstract out to the page head (the body then no longer repeats it)."""
    m = re.search(r"^>\s*\*\*Abstract\.\*\*\s*(.+?)(?=\n\n##)", md, flags=re.S | re.M)
    if not m:
        return "", md
    body = re.sub(r"\s*\n\s*", " ", m.group(1)).strip()
    rest = md[: m.start()] + md[m.end():]
    return body, rest

# ────────────────────────────────────────────── figure (layered layout)
def graph_svg(nodes: list[dict], edges: list[dict]) -> str:
    """Lay nodes out left to right by network_metrics' longest-path level; rough
    cut, no force layout, no interaction."""
    ids = [n["id"] for n in nodes]
    if not ids:
        return "<p>(no nodes)</p>"
    try:
        levels = NM.compute(nodes, edges)["levels"]
    except Exception:                                              # noqa: BLE001
        levels = {i: 0 for i in ids}

    BOX_W, BOX_H, ROW_GAP, COL_GAP = 216, 32, 42, 268
    by_level: dict[int, list[str]] = {}
    for n in nodes:
        by_level.setdefault(levels.get(n["id"], 0), []).append(n["id"])
    pos: dict[str, tuple[float, float]] = {}

    # snake folding: one long chain laid out straight becomes a 3000×400 ribbon;
    # folded over several rows it is readable
    SNAKE = 4
    band_rows: dict[int, int] = {}
    for lv, group in by_level.items():
        b = lv // SNAKE
        band_rows[b] = max(band_rows.get(b, 0), len(group))
    band_y: dict[int, float] = {}
    acc = 34.0
    for b in sorted(band_rows):
        band_y[b] = acc
        acc += band_rows[b] * ROW_GAP + 84
    max_col = min(SNAKE, max(by_level) + 1) - 1
    for lv, group in by_level.items():
        b, k = lv // SNAKE, lv % SNAKE
        col = k if b % 2 == 0 else SNAKE - 1 - k          # even rows left→right, odd rows right→left
        for i, nid in enumerate(group):
            pos[nid] = (46 + col * COL_GAP, band_y[b] + i * ROW_GAP)

    width = 46 + max_col * COL_GAP + BOX_W + 60
    height = acc + 10
    label = {n["id"]: n.get("label", n["id"]) for n in nodes}
    ntype = {n["id"]: n.get("type", "") for n in nodes}

    def cut(s: str, w: int) -> str:
        s = (s or "").replace("\n", " ").strip()
        return s if len(s) <= w else s[: w - 1] + "…"

    out = [
        f'<svg width="{width}" height="{height}" viewBox="0 0 {width} {height}" '
        f'xmlns="http://www.w3.org/2000/svg" font-family="system-ui,sans-serif">',
        "<defs>",
    ]
    for t, c in EDGE_COLORS.items():
        out.append(
            f'<marker id="arw{t}" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="6" '
            f'markerHeight="6" orient="auto-start-reverse">'
            f'<path d="M0,0 L10,5 L0,10 z" fill="{c}"/></marker>')
    out.append("</defs>")

    # edges first, nodes drawn on top
    for e in edges:
        s, t = e.get("source"), e.get("target")
        if s not in pos or t not in pos:
            continue
        x1, y1 = pos[s][0] + BOX_W, pos[s][1] + BOX_H / 2
        x2, y2 = pos[t][0], pos[t][1] + BOX_H / 2
        ty = e.get("type", "G")
        col = EDGE_COLORS.get(ty, "#8b8474")
        if x2 <= x1:                       # back edge: loop round below
            dy = max(y1, y2) + 58
            d = f"M{x1},{y1} C{x1 + 70},{dy} {x2 - 70},{dy} {x2},{y2}"
        else:
            dx = max(50.0, (x2 - x1) * 0.45)
            d = f"M{x1},{y1} C{x1 + dx},{y1} {x2 - dx},{y2} {x2},{y2}"
        tip = f"{e.get('id', '')} · {EDGE_NAMES.get(ty, ty)} · {cut(e.get('mechanism', ''), 130)}"
        out.append(
            f'<path d="{d}" fill="none" stroke="{col}" stroke-width="1.6" stroke-opacity=".75" '
            f'marker-end="url(#arw{ty})"><title>{H.escape(tip)}</title></path>')

    # nodes
    for n in nodes:
        nid = n["id"]
        if nid not in pos:
            continue
        x, y = pos[nid]
        fill = "#fffdf8" if ntype[nid] in ("root", "stem", "lexeme") else "#f8f2e6"
        if ntype[nid] in ("concept", "concept_system"):
            fill = "#f5e3d9"
        out.append(
            f'<g><title>{H.escape(cut(n.get("definition", ""), 220))}</title>'
            f'<rect x="{x}" y="{y}" width="{BOX_W}" height="{BOX_H}" rx="7" '
            f'fill="{fill}" stroke="#cdc3ae" stroke-width="1"/>'
            f'<text x="{x + 10}" y="{y + 16}" font-size="10.5" fill="#7d766a">'
            f'{H.escape(nid)} · {H.escape(ntype[nid])}</text>'
            f'<text x="{x + 10}" y="{y + 27}" font-size="11.5" fill="#1d1b17">'
            f'{H.escape(cut(label[nid], 30))}</text></g>')

    out.append("</svg>")

    used = sorted({e.get("type") for e in edges if e.get("type")})
    legend = "".join(
        f'<span><i style="background:{EDGE_COLORS.get(t, "#8b8474")}"></i>'
        f'{H.escape(EDGE_NAMES.get(t, t))}</span>' for t in used)
    return (
        '<div class="figure"><div class="cap">Figure 1 · formal network ('
        f'{len(nodes)} nodes / {len(edges)} edges, layered by longest path; hover an edge to see its mechanism)</div>'
        + '<div class="figscroll">' + "".join(out) + "</div>"
        + '<div class="swipe">← the figure is wider than the screen: swipe sideways →</div>'
        + f'<div class="legend">{legend}</div></div>')


def insert_figure(html: str, fig: str) -> str:
    """Insert the figure into the "§11.4 Graph" section and fold the original ASCII diagram away."""
    idx = html.find("§11.4")
    if idx < 0:
        return html
    p0 = html.find("<pre>", idx)
    if p0 < 0:
        return html
    p1 = html.find("</pre>", p0) + len("</pre>")
    ascii_block = html[p0:p1]
    detail = ('<details><summary style="cursor:pointer;font-family:system-ui;font-size:12.5px;'
              'color:#7d766a;margin:6px 0 18px">▸ show the raw ASCII diagram computed by the pipeline (no model involved)</summary>'
              + ascii_block + "</details>")
    return html[:p0] + fig + detail + html[p1:]


# ────────────────────────────────────────────── page
TPL = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{title}</title>
<link rel="icon" href="data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 32 32'%3E%3Crect width='32' height='32' rx='6' fill='%23f2ece0'/%3E%3Cpath d='M9 22 L16 10 L23 22' stroke='%23a94a2b' stroke-width='2.2' fill='none' stroke-linejoin='round'/%3E%3Ccircle cx='16' cy='10' r='2.6' fill='%232b6f69'/%3E%3Ccircle cx='9' cy='22' r='2.6' fill='%236a55a3'/%3E%3Ccircle cx='23' cy='22' r='2.6' fill='%23a4802a'/%3E%3C/svg%3E">
<style>{style}</style>
</head>
<body>
<div class="wrap">
<nav class="toc" id="toc">
<h2 id="tocToggle">Contents</h2>
{toc}
</nav>
<article>
<div class="lead">
  <div class="eyebrow">VerbSphere · Atlas · paper</div>
  <h1><span class="w">{word}</span> — a reconstruction</h1>
  <div class="meta">{meta}</div>
</div>
{abstract}
{content}
<div class="foot">{foot}</div>
</article>
</div>
<script>
const links=[...document.querySelectorAll('.toc a')];
const heads=links.map(a=>document.getElementById(a.dataset.id)).filter(Boolean);
const io=new IntersectionObserver(es=>{{
  es.forEach(e=>{{ if(!e.isIntersecting) return;
    const id=e.target.id;
    links.forEach(a=>a.classList.toggle('on',a.dataset.id===id));
  }});
}},{{rootMargin:'-15% 0px -70% 0px'}});
heads.forEach(h=>io.observe(h));
document.getElementById('tocToggle').addEventListener('click',()=>{{
  document.getElementById('toc').classList.toggle('open');
}});
</script>
</body>
</html>
"""


def build(batch: Path, md_path: Path | None, out: Path, tag: str = "") -> Path:
    if tag:
        jf = batch / f"{tag}_batch.json"
        if not jf.exists():
            raise SystemExit(f"batch not found: {jf}")
    else:
        jf = batch / f"{batch.name.replace('batch_', '')}_batch.json"
        cands = sorted(batch.glob("*_batch.json"))
        if jf not in cands:
            if len(cands) != 1:
                raise SystemExit(f"no unique *_batch.json in {batch}: {[c.name for c in cands]}")
            jf = cands[0]
    data = json.loads(jf.read_text(encoding="utf-8"))
    tag = jf.name[: -len("_batch.json")]
    if md_path is None:
        md_path = batch / f"{tag}_batch_rendered.md"
    if not md_path.exists():
        raise SystemExit(f"rendered draft missing: {md_path}")

    raw_md = md_path.read_text(encoding="utf-8")
    abstract, body_md = split_abstract(raw_md)
    # the rendered draft opens with an H1 title; the page head already typesets
    # one, so drop it rather than repeat it
    body_md = re.sub(r"\A\s*#\s+.*?\n", "", body_md, count=1)

    content, toc = decorate(md_to_html(body_md))
    net = data.get("network") or {}
    nodes, edges = net.get("nodes") or [], net.get("edges") or []
    content = insert_figure(content, graph_svg(nodes, edges))

    toc_html = "".join(
        f'<a href="#{hid}" data-id="{hid}" class="{"sub" if lv == 3 else ""}">{H.escape(txt)}</a>'
        for lv, hid, txt in toc)

    meta = data.get("$meta") or {}
    meta_items = [
        ("word", f'{meta.get("word", tag)} · {meta.get("pos", "")}'),
        ("schema", meta.get("schema_version", "?")),
        ("prompt", meta.get("prompt_version", "?")),
        ("generated", (meta.get("generated_at") or "")[:19].replace("T", " ")),
        ("size", f'{len(nodes)} nodes · {len(edges)} edges · '
                 f'{len(data.get("hypotheses") or [])} hypotheses · '
                 f'{len(data.get("rejected_hypotheses") or [])} rejected'),
    ]
    meta_html = "".join(f"<span>{k} <b>{H.escape(str(v))}</b></span>" for k, v in meta_items)

    abs_html = ""
    if abstract:
        paras = _split_paragraphs(abstract)
        abs_html = ('<div class="abstract"><div class="cap">Abstract</div>'
                    + "".join(f"<p>{H.escape(p)}</p>" for p in paras) + "</div>")

    page = TPL.format(
        title=f"{meta.get('word', tag)} — VerbSphere reconstruction",
        style=STYLE, toc=toc_html, word=H.escape(meta.get("word", tag)),
        meta=meta_html, abstract=abs_html, content=content,
        foot=(f"batch <code>{tag}</code> · generated by <code>src/display/paper.py</code> · "
              f"display layer, first version (step 2 rough cut) · confidence scoring left to the evaluation layer"),
    )
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(page, encoding="utf-8")
    return out


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--batch", default=str(PROJ / "spec/smoke/batch_noleak_flash"))
    ap.add_argument("--tag", default="", help="batch name; required when the directory holds more than one tree")
    ap.add_argument("--md", default="")
    ap.add_argument("--out", default="")
    a = ap.parse_args(argv[1:])

    batch = Path(a.batch).resolve()
    out = Path(a.out) if a.out else batch / "display" / f"{batch.name.replace('batch_', '')}_paper.html"
    p = build(batch, Path(a.md) if a.md else None, out, a.tag)
    print(f"✓ {p}  ({p.stat().st_size:,} B)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
