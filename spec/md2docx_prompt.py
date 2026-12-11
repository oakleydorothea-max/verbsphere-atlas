#!/usr/bin/env python3
"""Convert the VerbSphere schema markdown into a docx-gen JSON spec."""
import json, re, sys

def clean_markdown(text):
    """Strip **bold** and `code` markers, keep inner text. Tolerates lone * inside bold."""
    text = re.sub(r'\*\*(.+?)\*\*', r'\1', text)
    text = re.sub(r'`([^`]+)`', r'\1', text)
    return text


def split_table_row(line):
    """Split a markdown table row into cells, honoring `\|` escaped pipes."""
    line = line.strip()
    if line.startswith('|'):
        line = line[1:]
    if line.endswith('|'):
        line = line[:-1]
    cells = re.split(r'(?<!\\)\|', line)
    return [re.sub(r'\\\|', '|', c).strip() for c in cells]


def parse_inline(text, inherit_bold=False):
    """Recursively split inline markdown into docx-gen runs, handling nested
    **bold containing `code`**."""
    runs = []
    pattern = re.compile(r'\*\*(.+?)\*\*|`([^`]+)`')
    pos = 0
    for m in pattern.finditer(text):
        if m.start() > pos:
            r = {'text': text[pos:m.start()]}
            if inherit_bold:
                r['bold'] = True
            runs.append(r)
        if m.group(1) is not None:
            # **bold** — recurse to handle inner `code`, inherit bold
            runs.extend(parse_inline(m.group(1), True))
        else:
            r = {'text': m.group(2), 'color': '#C7254E'}
            if inherit_bold:
                r['bold'] = True
            runs.append(r)
        pos = m.end()
    if pos < len(text):
        r = {'text': text[pos:]}
        if inherit_bold:
            r['bold'] = True
        runs.append(r)
    return runs

def main():
    md_path = sys.argv[1]
    out_json = sys.argv[2]

    with open(md_path, 'r', encoding='utf-8') as f:
        lines = f.read().split('\n')

    content = []
    i = 0
    n = len(lines)
    in_code = False
    code_lines = []
    code_lang = ''
    stats = {'heading': 0, 'paragraph': 0, 'table': 0, 'code': 0,
             'list': 0, 'blockquote': 0, 'hr': 0}

    while i < n:
        line = lines[i]

        if line.strip().startswith('```'):
            if not in_code:
                in_code = True
                code_lang = line.strip()[3:].strip()
                code_lines = []
            else:
                in_code = False
                content.append({"type": "code",
                                "text": '\n'.join(code_lines),
                                "language": code_lang})
                stats['code'] += 1
            i += 1
            continue

        if in_code:
            code_lines.append(line)
            i += 1
            continue

        if line.strip() == '':
            i += 1
            continue

        if re.match(r'^\s*-{3,}\s*$', line):
            content.append({"type": "hr"})
            stats['hr'] += 1
            i += 1
            continue

        m = re.match(r'^(#{1,4})\s+(.*)$', line)
        if m:
            level = len(m.group(1))
            content.append({"type": "heading", "level": level,
                            "text": clean_markdown(m.group(2).strip())})
            stats['heading'] += 1
            i += 1
            continue

        if line.strip().startswith('|'):
            table_lines = []
            while i < n and lines[i].strip().startswith('|'):
                table_lines.append(lines[i].strip())
                i += 1
            if len(table_lines) >= 2:
                header = [clean_markdown(c) for c in split_table_row(table_lines[0])]
                sep = [c.strip() for c in split_table_row(table_lines[1])]
                if all(re.match(r'^:?-{3,}:?$', c) for c in sep):
                    rows = []
                    for tl in table_lines[2:]:
                        cells = [clean_markdown(c) for c in split_table_row(tl)]
                        rows.append(cells)
                    content.append({"type": "table", "headers": header,
                                    "rows": rows, "style": "professional"})
                    stats['table'] += 1
            continue

        if line.strip().startswith('>'):
            bq_lines = []
            while i < n and lines[i].strip().startswith('>'):
                bq_lines.append(lines[i].strip().lstrip('>').strip())
                i += 1
            content.append({"type": "blockquote",
                            "text": clean_markdown(' '.join(bq_lines))})
            stats['blockquote'] += 1
            continue

        m = re.match(r'^(\s*)([-*]|\d+\.)\s+(.*)$', line)
        if m:
            items = []
            while i < n:
                lm = re.match(r'^(\s*)([-*]|\d+\.)\s+(.*)$', lines[i])
                if not lm:
                    break
                items.append(clean_markdown(lm.group(3)))
                i += 1
            style = 'bullet' if m.group(2) in ('-', '*') else 'number'
            content.append({"type": "list", "style": style, "items": items})
            stats['list'] += 1
            continue

        runs = parse_inline(line.strip())
        has_fmt = any('bold' in r or 'color' in r for r in runs)
        if not has_fmt:
            content.append({"type": "paragraph",
                            "text": ''.join(r['text'] for r in runs)})
        else:
            content.append({"type": "paragraph", "runs": runs})
        stats['paragraph'] += 1
        i += 1

    spec = {
        "meta": {
            "title": "VerbSphere Generation Prompt v0.3",
            "author": "Nexa-M1",
            "subject": "VerbSphere generation prompt v0.3 (exhaustiveness mandate E1-E8)",
            "keywords": "VerbSphere, prompt, etymology, exhaustiveness, density_report"
        },
        "page": {"size": "A4", "orientation": "portrait"},
        "style": {
            "base_font_cn": "微软雅黑",
            "base_font_en": "Calibri",
            "base_font_size": 11,
            "heading_font_cn": "微软雅黑",
            "heading_font_en": "Calibri",
            "line_spacing": 1.3,
            "theme_color": "#2B579A"
        },
        "header": {"text": "VerbSphere Generation Prompt v0.3（Exhaustiveness Mandate E1–E8）", "alignment": "center"},
        "footer": {"text": "第 {page} 页", "alignment": "center"},
        "content": content
    }

    with open(out_json, 'w', encoding='utf-8') as f:
        json.dump(spec, f, ensure_ascii=False, indent=1)

    print(f"Total blocks: {len(content)}")
    print(f"Stats: {json.dumps(stats, ensure_ascii=False)}")
    print(f"Spec written: {out_json}")

if __name__ == '__main__':
    main()
