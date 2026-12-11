#!/usr/bin/env python3
"""paper.py — 论文版（学术版）渲染器

输入：一个批次目录（含 <word>_batch.json + <word>_batch_rendered.md）
输出：单文件 HTML（零外部依赖，断网能开）

    python3 src/display/paper.py --batch spec/smoke/batch_noleak_flash
    python3 src/display/paper.py --batch <dir> --out /tmp/x.html --open-word actually

六步路线第 2 步「粗版」：能看见节点、边、假设就够。
不做：置信度计算、交互筛选、检索、多词列表。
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
    raise SystemExit("缺少 markdown 包：pip install markdown")

import network_metrics as NM                                        # noqa: E402

STYLE = (HERE / "paper_style.css").read_text(encoding="utf-8")

EDGE_COLORS = {
    "G": "#a94a2b", "M": "#2b6f69", "B": "#6a55a3",
    "C": "#a4802a", "S": "#28619f", "P": "#8b8474",
}
EDGE_NAMES = {
    "G": "genetic 发生", "M": "morphological 形态", "B": "borrowing 借入",
    "C": "conceptual 概念", "S": "semantic 语义", "P": "phonological 语音",
}


# ────────────────────────────────────────────── markdown → html
def _tight_tables(md: str) -> str:
    """渲染稿里的表格行之间夹了空行，python-markdown 的表扩展认不出来 —— 先合回去。"""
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
    """给标题加锚点、把「§N 标题」拆成编号 + 正文、表格包一层滚动容器。

    返回 (html, toc)，toc = [(层级, id, 显示文字)]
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
        return m.group(0)                       # h4：原样，不进口录

    html = re.sub(r"<(h[234])[^>]*>(.*?)</\1>", one, html, flags=re.S)
    html = html.replace("<table>", '<div class="tbl"><table>').replace("</table>", "</table></div>")
    return html, toc


def _split_paragraphs(text: str, soft: int = 380, max_sent: int = 3) -> list[str]:
    """把一长段摘要切成可读的小段。

    规则：按句末（. ? ! 后跟空格）切句，攒够 soft 个字或 max_sent 句就换段；
    分号不切（一串并列还是同一口气）。切不动就原样返回，绝不吞字。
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
        if paras and len(buf) < 120:          # 尾巴太短就并回上一段，避免孤零零一句
            paras[-1] = paras[-1] + " " + buf
        else:
            paras.append(buf)
    return paras


def split_abstract(md: str) -> tuple[str, str]:
    """摘要单独拿出来放到页头（正文里就不再重复）。"""
    m = re.search(r"^>\s*\*\*Abstract\.\*\*\s*(.+?)(?=\n\n##)", md, flags=re.S | re.M)
    if not m:
        return "", md
    body = re.sub(r"\s*\n\s*", " ", m.group(1)).strip()
    rest = md[: m.start()] + md[m.end():]
    return body, rest

# ────────────────────────────────────────────── 图（分层布局）
def graph_svg(nodes: list[dict], edges: list[dict]) -> str:
    """按 network_metrics 的长路分层从左往右排；粗版，不做力导向、不做交互。"""
    ids = [n["id"] for n in nodes]
    if not ids:
        return "<p>（没有节点）</p>"
    try:
        levels = NM.compute(nodes, edges)["levels"]
    except Exception:                                              # noqa: BLE001
        levels = {i: 0 for i in ids}

    BOX_W, BOX_H, ROW_GAP, COL_GAP = 216, 32, 42, 268
    by_level: dict[int, list[str]] = {}
    for n in nodes:
        by_level.setdefault(levels.get(n["id"], 0), []).append(n["id"])
    pos: dict[str, tuple[float, float]] = {}

    # 蛇形折行：一根很长的链直着排会变成 3000×400 的细带子，折成几行才看得清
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
        col = k if b % 2 == 0 else SNAKE - 1 - k          # 偶数行左→右，奇数行右→左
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

    # 边先画，节点压在上面
    for e in edges:
        s, t = e.get("source"), e.get("target")
        if s not in pos or t not in pos:
            continue
        x1, y1 = pos[s][0] + BOX_W, pos[s][1] + BOX_H / 2
        x2, y2 = pos[t][0], pos[t][1] + BOX_H / 2
        ty = e.get("type", "G")
        col = EDGE_COLORS.get(ty, "#8b8474")
        if x2 <= x1:                       # 回头边：走下方绕一圈
            dy = max(y1, y2) + 58
            d = f"M{x1},{y1} C{x1 + 70},{dy} {x2 - 70},{dy} {x2},{y2}"
        else:
            dx = max(50.0, (x2 - x1) * 0.45)
            d = f"M{x1},{y1} C{x1 + dx},{y1} {x2 - dx},{y2} {x2},{y2}"
        tip = f"{e.get('id', '')} · {EDGE_NAMES.get(ty, ty)} · {cut(e.get('mechanism', ''), 130)}"
        out.append(
            f'<path d="{d}" fill="none" stroke="{col}" stroke-width="1.6" stroke-opacity=".75" '
            f'marker-end="url(#arw{ty})"><title>{H.escape(tip)}</title></path>')

    # 节点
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
        '<div class="figure"><div class="cap">Figure 1 · 形式网络（'
        f'{len(nodes)} 节点 / {len(edges)} 边，按最长路分层；把鼠标停在线上看这条边的机制）</div>'
        + '<div class="figscroll">' + "".join(out) + "</div>"
        + '<div class="swipe">← 图比屏幕宽，可左右滑动 →</div>'
        + f'<div class="legend">{legend}</div></div>')


def insert_figure(html: str, fig: str) -> str:
    """把图插在「§11.4 Graph」那节里，并把原来的 ASCII 图折起来。"""
    idx = html.find("§11.4")
    if idx < 0:
        return html
    p0 = html.find("<pre>", idx)
    if p0 < 0:
        return html
    p1 = html.find("</pre>", p0) + len("</pre>")
    ascii_block = html[p0:p1]
    detail = ('<details><summary style="cursor:pointer;font-family:system-ui;font-size:12.5px;'
              'color:#7d766a;margin:6px 0 18px">▸ 看管线算出来的原始 ASCII 图（无模型参与）</summary>'
              + ascii_block + "</details>")
    return html[:p0] + fig + detail + html[p1:]


# ────────────────────────────────────────────── 页面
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
<h2 id="tocToggle">目录 · Contents</h2>
{toc}
</nav>
<article>
<div class="lead">
  <div class="eyebrow">VerbSphere · Atlas · 论文版</div>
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
            raise SystemExit(f"找不到指定批次 {jf}")
    else:
        jf = batch / f"{batch.name.replace('batch_', '')}_batch.json"
        cands = sorted(batch.glob("*_batch.json"))
        if jf not in cands:
            if len(cands) != 1:
                raise SystemExit(f"{batch} 里找不到唯一的 *_batch.json：{[c.name for c in cands]}")
            jf = cands[0]
    data = json.loads(jf.read_text(encoding="utf-8"))
    tag = jf.name[: -len("_batch.json")]
    if md_path is None:
        md_path = batch / f"{tag}_batch_rendered.md"
    if not md_path.exists():
        raise SystemExit(f"缺少渲染稿 {md_path}")

    raw_md = md_path.read_text(encoding="utf-8")
    abstract, body_md = split_abstract(raw_md)
    # 渲染稿开头自带一行 H1 标题，页头已经排过版了 → 去掉，别重复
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
        ("词", f'{meta.get("word", tag)} · {meta.get("pos", "")}'),
        ("schema", meta.get("schema_version", "?")),
        ("prompt", meta.get("prompt_version", "?")),
        ("生成于", (meta.get("generated_at") or "")[:19].replace("T", " ")),
        ("规模", f'{len(nodes)} 节点 · {len(edges)} 边 · '
                 f'{len(data.get("hypotheses") or [])} 假设 · '
                 f'{len(data.get("rejected_hypotheses") or [])} 被否'),
    ]
    meta_html = "".join(f"<span>{k} <b>{H.escape(str(v))}</b></span>" for k, v in meta_items)

    abs_html = ""
    if abstract:
        paras = _split_paragraphs(abstract)
        abs_html = ('<div class="abstract"><div class="cap">Abstract · 摘要</div>'
                    + "".join(f"<p>{H.escape(p)}</p>" for p in paras) + "</div>")

    page = TPL.format(
        title=f"{meta.get('word', tag)} — VerbSphere reconstruction",
        style=STYLE, toc=toc_html, word=H.escape(meta.get("word", tag)),
        meta=meta_html, abstract=abs_html, content=content,
        foot=(f"批次 <code>{tag}</code> · 由 <code>src/display/paper.py</code> 生成 · "
              f"展示层初版（第 2 步粗版）· 置信度评分留待评估层"),
    )
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(page, encoding="utf-8")
    return out


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--batch", default=str(PROJ / "spec/smoke/batch_noleak_flash"))
    ap.add_argument("--tag", default="", help="批次名；目录里有多棵树时必须给")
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
