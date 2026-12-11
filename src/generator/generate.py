#!/usr/bin/env python3
"""VerbSphere v4.0 Generator — 词根传记生成引擎

用法:
  python generate.py lat-pax                        # 单个根节点
  python generate.py lat-pax lat-passus             # 批量指定
  python generate.py --from-file roots_sample.csv   # 从 CSV 批量
  python generate.py --dry-run lat-pax              # 只看 prompt 不发 API
  python generate.py --dry-run --from-file roots_sample.csv  # 批量预览

配置: config.yaml（API key 从环境变量 DEEPSEEK_API_KEY 读取）
"""

import csv
import json
import os
import sys
import time
import argparse
from datetime import datetime, timezone

import requests
import yaml

# 导入本地 schema 校验
from schema_v4 import validate_v4

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
CONFIG_PATH = os.path.join(SCRIPT_DIR, "config.yaml")


# ═══════════════════════════════════════════════════════════════
# 配置加载
# ═══════════════════════════════════════════════════════════════

def load_config():
    """加载 config.yaml 并解析环境变量。"""
    with open(CONFIG_PATH, encoding="utf-8") as f:
        config = yaml.safe_load(f)

    # 解析环境变量占位符（如 ${DEEPSEEK_API_KEY}）
    def _resolve_env(value):
        if isinstance(value, str) and value.startswith("${") and value.endswith("}"):
            env_var = value[2:-1]
            resolved = os.environ.get(env_var, "")
            if not resolved:
                print(f"❌ 环境变量 {env_var} 未设置")
                print(f"   请运行: export {env_var}=sk-...")
                sys.exit(1)
            return resolved
        return value

    # 递归解析配置中的所有值
    def _walk(obj):
        if isinstance(obj, dict):
            return {k: _walk(v) for k, v in obj.items()}
        elif isinstance(obj, list):
            return [_walk(v) for v in obj]
        else:
            return _resolve_env(obj)

    return _walk(config)


def load_prompt_template(config):
    """加载 prompt 模板文件。"""
    prompt_path = os.path.join(SCRIPT_DIR, config["prompt"]["template"])
    with open(prompt_path, encoding="utf-8") as f:
        return f.read()


# ═══════════════════════════════════════════════════════════════
# 根节点数据加载
# ═══════════════════════════════════════════════════════════════

def load_roots_from_csv(csv_path):
    """从 CSV 加载根节点列表。"""
    roots = []
    with open(csv_path, encoding="utf-8") as f:
        reader = csv.DictReader(f)
        for row in reader:
            roots.append(row)
    return roots


def build_root_from_id(root_id, csv_path=None):
    """从 roots_sample.csv 按 root_id 查找根节点数据。"""
    if csv_path is None:
        csv_path = os.path.join(SCRIPT_DIR, "roots_sample.csv")
    roots = load_roots_from_csv(csv_path)
    for r in roots:
        if r["root_id"] == root_id:
            return r
    print(f"❌ 在 {csv_path} 中找不到 root_id='{root_id}'")
    sys.exit(1)


# ═══════════════════════════════════════════════════════════════
# Prompt 构建
# ═══════════════════════════════════════════════════════════════

def build_system_prompt(template, root, config):
    """将根节点数据填入 prompt 模板（v5.3）。"""
    prompt = template
    generated_at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    model_name = config["api"]["model"]
    target_lang = config.get("target", {}).get("language", "Chinese")
    target_code = config.get("target", {}).get("language_code", "zh")

    vars_map = {
        "ROOT_ID": root.get("root_id", ""),
        "ROOT_LANGUAGE": root.get("root_language", ""),
        "ROOT_FORM": root.get("root_form", ""),
        "ROOT_GLOSS": root.get("root_gloss", ""),
        "ROOT_PIE": root.get("root_pie", ""),
        "ROOT_PIE_GLOSS": root.get("root_pie_gloss", ""),
        "GENERATED_AT": generated_at,
        "MODEL_NAME": model_name,
        "TARGET_LANGUAGE": target_lang,
        "TARGET_LANGUAGE_CODE": target_code,
    }
    for var, val in vars_map.items():
        prompt = prompt.replace(f"{{{{{var}}}}}", val)
    return prompt


# ═══════════════════════════════════════════════════════════════
# API 调用
# ═══════════════════════════════════════════════════════════════

def call_api(config, system_prompt, root):
    """调用 DeepSeek API 生成 Root Node JSON。"""
    payload = {
        "model": config["api"]["model"],
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": (
                f"Generate a complete VerbSphere v5.3 Root Node JSON for "
                f"root node **{root['root_id']}** "
                f"({root['root_language']} \"{root['root_form']}\", "
                f"meaning: {root['root_gloss']})."
            )},
        ],
        "temperature": config["generation"]["temperature"],
        "max_tokens": config["generation"]["max_tokens"],
        "response_format": {"type": "json_object"},
    }

    resp = requests.post(
        f"{config['api']['base_url']}/chat/completions",
        headers={
            "Authorization": f"Bearer {config['api']['api_key']}",
            "Content-Type": "application/json",
        },
        json=payload,
        timeout=600,
    )

    if resp.status_code != 200:
        return None, resp.status_code, resp.text[:500], None

    data = resp.json()
    content = data["choices"][0]["message"]["content"]
    usage = data.get("usage", {})

    try:
        parsed = json.loads(content)
    except json.JSONDecodeError as e:
        return content, 200, None, {"error": str(e)}

    return parsed, 200, None, usage


# ═══════════════════════════════════════════════════════════════
# 费用计算
# ═══════════════════════════════════════════════════════════════

# DeepSeek 官方定价 (RMB，按 1 USD ≈ 7.3 CNY 估算)
PRICING = {
    "deepseek": {
        "deepseek-chat":     {"input_per_1M": 1.97, "output_per_1M": 8.03},
        "deepseek-reasoner": {"input_per_1M": 4.00, "output_per_1M": 16.00},
    },
}


def estimate_cost(provider, model, prompt_tokens, completion_tokens):
    """估算费用（人民币）。"""
    p = PRICING.get(provider, {}).get(model)
    if not p:
        return None
    cost = (prompt_tokens / 1_000_000) * p["input_per_1M"] + \
           (completion_tokens / 1_000_000) * p["output_per_1M"]
    return cost


# ═══════════════════════════════════════════════════════════════
# 主流程
# ═══════════════════════════════════════════════════════════════

def generate_one(root, config, prompt_template, dry_run=False):
    """为一个根节点运行完整生成流程。"""
    root_id = root["root_id"]
    provider = config["api"]["provider"]
    model = config["api"]["model"]
    out_dir = os.path.join(SCRIPT_DIR, config["output"]["dir"])

    print()
    print(f"{'='*70}")
    print(f"🔍 {root_id}  ({root['root_language']} \"{root['root_form']}\" — {root['root_gloss']})")
    print(f"{'='*70}")

    # 1. 构建 prompt
    system_prompt = build_system_prompt(prompt_template, root, config)
    prompt_chars = len(system_prompt)
    print(f"   📝 Prompt: {prompt_chars} 字符")

    # 2. Dry-run 模式
    if dry_run:
        # 保存 preview 到文件
        os.makedirs(out_dir, exist_ok=True)
        preview_path = os.path.join(out_dir, f"{root_id}_prompt_preview.txt")
        with open(preview_path, "w", encoding="utf-8") as f:
            f.write(system_prompt)
        print(f"   🏷️  Dry-run: prompt 已保存至 {preview_path}")
        print(f"   ⏭️  跳过 API 调用")
        return {"root_id": root_id, "status": "DRY_RUN", "prompt_chars": prompt_chars}

    # 3. 调用 API
    print(f"   📤 发送中...")
    t_start = time.time()
    parsed, status_code, error_text, usage = call_api(config, system_prompt, root)
    t_elapsed = time.time() - t_start

    # 4. 处理错误
    if status_code != 200:
        print(f"   ❌ HTTP {status_code}: {error_text}")
        return {"root_id": root_id, "status": "HTTP_ERROR", "code": status_code, "error": error_text}

    if not isinstance(parsed, dict):
        error_info = usage.get("error", "unknown JSON error") if usage else "unknown"
        print(f"   ❌ JSON 解析失败: {error_info}")
        if isinstance(parsed, str):
            print(f"   📄 原始输出前 300 字符: {parsed[:300]}")
        return {"root_id": root_id, "status": "JSON_ERROR", "error": error_info}

    # 5. 用量 & 费用
    pt = usage.get("prompt_tokens", 0) if usage else 0
    ct = usage.get("completion_tokens", 0) if usage else 0
    cost = estimate_cost(provider, model, pt, ct)

    print(f"   ✅ 完成 ({t_elapsed:.1f}s)")
    print(f"   📥 {pt} in + {ct} out = {pt+ct} tokens", end="")
    if cost is not None:
        print(f"  |  💰 ¥{cost:.4f}")
    else:
        print()

    # 6. Schema 校验
    schema_ok, schema_errs, warnings = validate_v4(parsed)
    if schema_ok:
        print(f"   📊 Schema: ✅ 通过")
    else:
        print(f"   📊 Schema: ❌ 失败 ({len(schema_errs)} 个问题)")

    # 7. 保存
    os.makedirs(out_dir, exist_ok=True)
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    json_path = os.path.join(out_dir, f"{root_id}_v4_{timestamp}.json")

    with open(json_path, "w", encoding="utf-8") as f:
        json.dump(parsed, f, ensure_ascii=False, indent=2 if config["output"]["save_pretty"] else None)

    print(f"   📂 保存至 {os.path.basename(json_path)}")

    # 8. 元数据摘要
    meta = parsed.get("meta", {})
    word_level = meta.get("word_level", "?")
    pub_level = meta.get("publishing_level", "?")
    print(f"   🏥 分诊: {word_level} 级 → {pub_level}")

    # 故事摘要
    if word_level in ("A", "B"):
        label = parsed.get("story", {}).get("label", {})
        print(f"   🏷️  主标题: {label.get('main', '?')}")
        if word_level == "A":
            print(f"      副标题: {label.get('sub', '?')}")
            cards = parsed.get("story", {}).get("narrative", {}).get("cards", [])
            story_tag = parsed.get("story", {}).get("narrative", {}).get("story_engine_tag", "?")
            print(f"   🃏 卡片: {len(cards)} 张 | story_engine_tag: {story_tag}")
        else:
            cards = parsed.get("story", {}).get("narrative", {}).get("cards", [])
            print(f"   🃏 速写卡: {len(cards)} 张")
    else:
        cd = parsed.get("story", {}).get("core_meaning", {})
        print(f"   🔇 安静根: {cd.get('short_def', '—')}")

    # 分歧后代
    divergent = parsed.get("evidence", {}).get("divergent_descendants", [])
    if divergent:
        print(f"   🔗 分歧后代: {len(divergent)} 个")
        for d in divergent:
            print(f"      [{d.get('relationship_type','?')}]"
                  f" {d.get('language','?')} {d.get('word','?')}"
                  f" = {d.get('meaning','?')}")

    # modern_forms
    modern = parsed.get("modern_forms", [])
    if modern:
        focus = [m for m in modern if m.get("is_main_focus")]
        print(f"   🌍 现代形式: {len(modern)} 个 (主视角: {len(focus)} 个)")
        for m in modern:
            focus_mark = " ★" if m.get("is_main_focus") else ""
            print(f"      {m.get('language','?')} {m.get('spelling','?')}"
                  f" ({m.get('pos','?')}) = {m.get('gloss_zh','?')}{focus_mark}")

    # relationships
    rels = parsed.get("relationships", [])
    if rels:
        print(f"   🔀 跨根关系: {len(rels)} 个")
        for r in rels:
            print(f"      [{r.get('relationship_type','?')}] → {r.get('target_root_id','?')}")

    # Schema 详细错误
    if not schema_ok:
        for e in schema_errs:
            print(f"   ❌ {e}")
    if warnings:
        for w in warnings:
            print(f"   ⚠️  {w}")

    return {
        "root_id": root_id,
        "status": "OK",
        "word_level": word_level,
        "story_engine_tag": parsed.get("story", {}).get("narrative", {}).get("story_engine_tag"),
        "divergent_count": len(divergent),
        "schema_ok": schema_ok,
        "schema_errors": schema_errs,
        "warnings": warnings,
        "tokens": {"prompt": pt, "completion": ct},
        "cost": cost,
        "elapsed_s": round(t_elapsed, 1),
        "file": os.path.basename(json_path),
    }


def main():
    parser = argparse.ArgumentParser(
        description="VerbSphere v4.0 — 词根传记生成引擎",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
示例:
  python generate.py lat-pax                        单个根节点
  python generate.py lat-pax lat-passus             批量指定
  python generate.py --from-file roots_sample.csv   从 CSV 批量
  python generate.py --dry-run lat-pax              只看 prompt 不发 API
  python generate.py --dry-run --from-file roots_sample.csv  批量预览
        """,
    )
    parser.add_argument("roots", nargs="*", help="一个或多个 root_id")
    parser.add_argument("--from-file", help="从 CSV 文件批量加载根节点")
    parser.add_argument("--dry-run", action="store_true", help="只构建 prompt 不发 API")
    parser.add_argument("--skip-validation", action="store_true", help="跳过 schema 校验")
    args = parser.parse_args()

    # 加载配置
    print("⚙️  加载配置...")
    config = load_config()
    provider = config["api"]["provider"]
    model = config["api"]["model"]
    print(f"   API: {provider} ({config['api']['base_url']})")
    print(f"   模型: {model}")
    print(f"   Temperature: {config['generation']['temperature']}")
    if args.dry_run:
        print(f"   🏷️  DRY-RUN 模式 — 不调用 API")

    # 加载 prompt 模板
    prompt_template = load_prompt_template(config)
    print(f"   Prompt 模板: {config['prompt']['template']} ({len(prompt_template)} 字符)")

    # 收集根节点列表
    roots = []
    if args.from_file:
        csv_path = os.path.join(SCRIPT_DIR, args.from_file) if not os.path.isabs(args.from_file) else args.from_file
        print(f"   📋 从 {args.from_file} 加载根节点...")
        roots = load_roots_from_csv(csv_path)
    elif args.roots:
        for root_id in args.roots:
            root = build_root_from_id(root_id)
            roots.append(root)
    else:
        print("❌ 请指定 root_id 或使用 --from-file")
        sys.exit(1)

    print(f"   🔢 待生成: {len(roots)} 个根节点")
    for r in roots:
        print(f"      {r['root_id']} ({r['root_language']} {r['root_form']} — {r['root_gloss']})")

    # 生成
    total_cost = 0.0
    results = []

    for i, root in enumerate(roots):
        result = generate_one(root, config, prompt_template, dry_run=args.dry_run)

        # 更新费用
        if result.get("cost"):
            total_cost += result["cost"]

        results.append(result)

        # 速率限制（最后一个不 delay）
        delay = config["generation"]["delay_between_calls"]
        if not args.dry_run and i < len(roots) - 1 and delay > 0:
            print(f"\n   ⏳ 等待 {delay}s...")
            time.sleep(delay)

    # ═══ 汇总 ═══
    print()
    print(f"{'='*70}")
    print(f"📊 生成汇总")
    print(f"{'='*70}")

    for r in results:
        if r["status"] == "DRY_RUN":
            print(f"  🏷️  {r['root_id']:20s} | DRY-RUN | prompt: {r['prompt_chars']} 字符")
        elif r["status"] != "OK":
            print(f"  ❌ {r['root_id']:20s} | {r['status']}: {r.get('error', '')[:80]}")
        else:
            status_icon = "✅" if r["schema_ok"] else "❌"
            print(f"  {status_icon} {r['root_id']:20s} | {r.get('word_level','?')}级 | "
                  f"tag={r.get('story_engine_tag','?')} | "
                  f"divergent={r.get('divergent_count',0)} | "
                  f"{r['tokens']['prompt']}+{r['tokens']['completion']} tokens | "
                  f"{r['elapsed_s']}s")

    if not args.dry_run and total_cost > 0:
        print(f"\n💰 总费用: ¥{total_cost:.4f}")
    print(f"📂 输出目录: {os.path.join(SCRIPT_DIR, config['output']['dir'])}")


if __name__ == "__main__":
    main()
