#!/usr/bin/env python3
"""
Merriam-Webster Collegiate Dictionary API 探针

回答三个问题：
  1. headword 拆分标签（bat → n.¹/n.² 之类）能否 / 如何提取？
  2. `et` 词源字段能否拿到、长什么样？
  3. 免费额度 / 限速 / 响应速度如何？

用法: python3 probe_mw.py [word ...]   （默认 bat beef）

输出:
  - 终端摘要：每个词 → 同形词条目（hwi.hw / hom / fl / meta.id / et 展平）
  - 原始 JSON 存到 src/evaluator/output/probe_mw_<word>.json 供人工检查
"""
import json
import os
import sys
import time
import urllib.parse
import urllib.request

KEY_PATH = os.path.join(os.path.dirname(__file__), "secrets", "mw_collegiate.key")
OUT_DIR = os.path.join(os.path.dirname(__file__), "output")
BASE = "https://www.dictionaryapi.com/api/v3/references/collegiate/json"


def load_key() -> str:
    with open(KEY_PATH) as f:
        return f.read().strip()


def fetch(word: str, key: str):
    url = f"{BASE}/{urllib.parse.quote(word)}?key={key}"
    req = urllib.request.Request(url, headers={"User-Agent": "VerbSphere-probe/0.1"})
    t0 = time.time()
    with urllib.request.urlopen(req, timeout=20) as resp:
        body = resp.read()
        headers = dict(resp.headers)
    dt = time.time() - t0
    return dt, headers, json.loads(body)


def flatten_et(et) -> str:
    """把 et（列表的列表）展平成可读字符串，保留标记与类型。"""
    if et is None:
        return ""
    parts = []
    for seg in et:
        if isinstance(seg, list) and seg:
            typ = seg[0]
            content = "".join(str(x) for x in seg[1:])
            parts.append(f"[{typ}]{content}")
        else:
            parts.append(str(seg))
    return " ‖ ".join(parts)


def rate_headers(headers: dict):
    interesting = []
    for k, v in headers.items():
        kl = k.lower()
        if any(t in kl for t in ("limit", "quota", "remaining", "retry")):
            interesting.append(f"{k}: {v}")
    return interesting


def summarize(word: str, data):
    if not isinstance(data, list):
        print(f"  [意外返回类型] {type(data).__name__}")
        return
    if data and all(isinstance(x, str) for x in data):
        print(f"  [无条目，返回拼写建议] {data[:8]}")
        return
    entries = [x for x in data if isinstance(x, dict)]
    # 该词自己的同形词条目（hwi.hw 精确等于查询词）
    homographs = [e for e in entries if (e.get("hwi") or {}).get("hw") == word]
    others = [e for e in entries if e not in homographs]
    print(f"  [全部条目 {len(entries)}，其中本词同形词 {len(homographs)} 个]")
    for e in homographs:
        hw = (e.get("hwi") or {}).get("hw", "?")
        hom = e.get("hom", "?")
        fl = e.get("fl", "?")
        mid = (e.get("meta") or {}).get("id", "?")
        et = flatten_et(e.get("et"))
        print(f"    hom={hom}  hw={hw!r}  fl={fl!r}  meta.id={mid!r}")
        print(f"      et: {et if et else '(无 et)'}")
    if others:
        print(f"  [非本词同形词条目（拼写建议/短语/派生，共 {len(others)}）]")
        for e in others:
            hw = (e.get("hwi") or {}).get("hw", "?")
            mid = (e.get("meta") or {}).get("id", "?")
            print(f"    - hw={hw!r}  meta.id={mid!r}")


def main():
    words = sys.argv[1:] or ["bat", "beef"]
    key = load_key()
    os.makedirs(OUT_DIR, exist_ok=True)
    for w in words:
        print(f"\n=== {w} ===")
        try:
            dt, headers, data = fetch(w, key)
            print(f"  耗时 {dt*1000:.0f} ms")
            rh = rate_headers(headers)
            print(f"  额度/限速相关头: {rh if rh else '(无，额度是文档规定非响应头暴露)'}")
            summarize(w, data)
            out_path = os.path.join(OUT_DIR, f"probe_mw_{w}.json")
            with open(out_path, "w") as f:
                json.dump(data, f, ensure_ascii=False, indent=2)
            print(f"  原始 JSON -> {out_path}")
        except Exception as exc:
            print(f"  [请求失败] {type(exc).__name__}: {exc}")


if __name__ == "__main__":
    main()
