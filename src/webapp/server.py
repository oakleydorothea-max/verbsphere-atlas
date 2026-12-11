#!/usr/bin/env python3
"""VerbSphere Web Control Panel — FastAPI Backend

启动:
  cd src/webapp
  python server.py                  # 默认 0.0.0.0:8090
  uvicorn server:app --host 0.0.0.0 --port 8090
"""

import csv
import json
import os
import sys
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from fastapi import FastAPI, HTTPException, Request, Depends
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from fastapi.responses import HTMLResponse, JSONResponse, FileResponse
from fastapi.staticfiles import StaticFiles
import yaml
import requests
import secrets

# ── Path setup ───────────────────────────────────────────
SCRIPT_DIR = Path(__file__).resolve().parent
WEBAPP_DIR = SCRIPT_DIR
# Auto-detect generator directory (sibling in local dev, child on server)
GEN_CANDIDATE_1 = SCRIPT_DIR / "generator"
GEN_CANDIDATE_2 = SCRIPT_DIR.parent / "generator"
GENERATOR_DIR = GEN_CANDIDATE_1 if GEN_CANDIDATE_1.exists() else GEN_CANDIDATE_2
PROJECT_DIR = SCRIPT_DIR.parent.parent
TOKEN_FILE = SCRIPT_DIR / "access_token.txt"

sys.path.insert(0, str(GENERATOR_DIR))
from schema_v4 import validate_v4  # noqa: E402  (legacy v4/v5.3 validator)
import generate_v61  # noqa: E402  (v6.2 word-centric generator)

# ── Token management ─────────────────────────────────────
def load_or_create_token() -> str:
    """Load existing access token or create one."""
    if TOKEN_FILE.exists():
        return TOKEN_FILE.read_text().strip()
    token = secrets.token_urlsafe(32)
    TOKEN_FILE.write_text(token + "\n")
    TOKEN_FILE.chmod(0o600)
    return token

ACCESS_TOKEN = load_or_create_token()

# ── Auth ─────────────────────────────────────────────────
security = HTTPBearer(auto_error=False)

async def verify_token(
    request: Request,
    credentials: HTTPAuthorizationCredentials = Depends(security),
):
    """Verify Bearer token from Authorization header or ?token= query param."""
    # Check Authorization header
    if credentials and credentials.credentials == ACCESS_TOKEN:
        return True
    # Check query param (for page load and download links)
    token_param = request.query_params.get("token")
    if token_param == ACCESS_TOKEN:
        return True
    raise HTTPException(status_code=401, detail="无效的访问令牌 — 请在 Authorization header 中提供有效的 Bearer token，或通过 ?token= 参数访问")

# ── App ──────────────────────────────────────────────────
app = FastAPI(title="VerbSphere Control Panel", version="1.1.0")

# ── Provider presets (loaded from providers.yaml) ────────
def load_providers():
    """Load provider presets from providers.yaml."""
    import yaml as _yaml
    providers_path = GENERATOR_DIR / "providers.yaml"
    if not providers_path.exists():
        return {"providers": {}}
    with open(providers_path, encoding="utf-8") as f:
        data = _yaml.safe_load(f)
    return data.get("providers", {})

PROVIDER_PRESETS = load_providers()

def get_pricing():
    """Extract pricing from PROVIDER_PRESETS for cost estimation."""
    pricing = {}
    for pkey, pdata in PROVIDER_PRESETS.items():
        pricing[pkey] = pdata.get("pricing", {})
    return pricing

PRICING = get_pricing()

# ── Profiles storage ─────────────────────────────────────
import hashlib, base64 as _base64
from cryptography.fernet import Fernet

PROFILES_DIR = WEBAPP_DIR / "profiles"
PROFILES_DIR.mkdir(exist_ok=True)

# Encryption key for stored API keys (generated once, stored in profiles dir)
_KEY_FILE = PROFILES_DIR / ".fernet_key"
if _KEY_FILE.exists():
    with open(_KEY_FILE, "rb") as f:
        _FERNET = Fernet(f.read())
else:
    key = Fernet.generate_key()
    _FERNET = Fernet(key)
    with open(_KEY_FILE, "wb") as f:
        f.write(key)
    _KEY_FILE.chmod(0o600)

MASKED_KEY = "••••••••"

def _encrypt_key(raw: str) -> str:
    """Encrypt API key for storage."""
    return _FERNET.encrypt(raw.encode()).decode()

def _decrypt_key(encrypted: str) -> str:
    """Decrypt stored API key."""
    return _FERNET.decrypt(encrypted.encode()).decode()

def _load_profile(pid: str) -> dict | None:
    """Load a single profile from disk."""
    path = PROFILES_DIR / f"{pid}.json"
    if not path.exists():
        return None
    with open(path, encoding="utf-8") as f:
        profile = json.load(f)
    # Load encrypted key from companion file
    key_path = PROFILES_DIR / f"{pid}.key"
    if key_path.exists():
        with open(key_path, "rb") as f:
            profile["_encrypted_key"] = f.read().decode()
    return profile

def _save_profile(profile: dict, raw_key: str | None = None):
    """Save profile to disk. If raw_key provided, encrypt and store."""
    pid = profile["id"]
    # Save profile JSON (without sensitive data)
    save_data = {k: v for k, v in profile.items() if not k.startswith("_")}
    path = PROFILES_DIR / f"{pid}.json"
    with open(path, "w", encoding="utf-8") as f:
        json.dump(save_data, f, indent=2, default=str)
    # Save encrypted key separately
    if raw_key:
        key_path = PROFILES_DIR / f"{pid}.key"
        with open(key_path, "wb") as f:
            f.write(_encrypt_key(raw_key).encode())
        key_path.chmod(0o600)

def _delete_profile_files(pid: str):
    """Delete profile JSON and key files."""
    for ext in [".json", ".key"]:
        p = PROFILES_DIR / f"{pid}{ext}"
        if p.exists():
            p.unlink()

def _profile_to_response(profile: dict) -> dict:
    """Strip sensitive data for API response."""
    resp = {k: v for k, v in profile.items() if not k.startswith("_")}
    resp["api_key_masked"] = MASKED_KEY if profile.get("_encrypted_key") else ""
    return resp

# ── In-memory state ──────────────────────────────────────
session_config: dict = {}
generation_history: list = []


# ═══════════════════════════════════════════════════════════
#  Helper: load prompt template
# ═══════════════════════════════════════════════════════════

def load_config_yaml():
    """Load generator config.yaml defaults."""
    cfg_path = GENERATOR_DIR / "config.yaml"
    with open(cfg_path, encoding="utf-8") as f:
        return yaml.safe_load(f)


def load_prompt_template():
    """Load the v4.0 story engine prompt."""
    cfg = load_config_yaml()
    prompt_path = GENERATOR_DIR / cfg["prompt"]["template"]
    with open(prompt_path, encoding="utf-8") as f:
        return f.read()


def load_roots():
    """Load root nodes from CSV."""
    csv_path = GENERATOR_DIR / "roots_sample.csv"
    roots = []
    with open(csv_path, encoding="utf-8") as f:
        reader = csv.DictReader(f)
        for row in reader:
            roots.append(row)
    return roots


# ═══════════════════════════════════════════════════════════
#  Generation core (standalone, not importing generate.py)
# ═══════════════════════════════════════════════════════════

def build_system_prompt(template: str, root: dict, model: str = "",
                         target_lang: str = "Chinese", target_lang_code: str = "zh") -> str:
    """Fill root data + runtime vars into prompt template."""
    generated_at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    vars_map = {
        "ROOT_ID": root.get("root_id", ""),
        "ROOT_LANGUAGE": root.get("root_language", ""),
        "ROOT_LANGUAGE_CODE": root.get("root_language_code", ""),
        "ROOT_FORM": root.get("root_form", ""),
        "ROOT_GLOSS_ZH": root.get("root_gloss_zh", ""),
        "ROOT_GLOSS_EN": root.get("root_gloss_en", ""),
        "ROOT_GLOSS": root.get("root_gloss_zh", ""),  # alias used in some templates
        "ROOT_PIE": root.get("root_pie", ""),
        "ROOT_PIE_GLOSS": root.get("root_pie_gloss", ""),
        "MODEL_NAME": model,
        "GENERATED_AT": generated_at,
        "TARGET_LANGUAGE": target_lang,
        "TARGET_LANGUAGE_CODE": target_lang_code,
    }
    for var, val in vars_map.items():
        template = template.replace(f"{{{{{var}}}}}", val)
    return template


def call_llm_api(base_url: str, api_key: str, model: str,
                 system_prompt: str, root: dict,
                 temperature: float, max_tokens: int) -> dict:
    """Call OpenAI-compatible chat completions API."""
    payload = {
        "model": model,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": (
                f"请为词源根节点 **{root['root_id']}** "
                f"（{root['root_language']} {root['root_form']}，"
                f"意为：{root.get('root_gloss_zh', root['root_gloss'])}）"
                f"生成完整的 VerbSphere v5.3 Root Node JSON。"
            )},
        ],
        "temperature": temperature,
        "max_tokens": max_tokens,
        "response_format": {"type": "json_object"},
    }

    resp = requests.post(
        f"{base_url.rstrip('/')}/chat/completions",
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        },
        json=payload,
        timeout=600,
    )

    if resp.status_code != 200:
        raise RuntimeError(f"API {resp.status_code}: {resp.text[:500]}")

    data = resp.json()
    content = data["choices"][0]["message"]["content"]
    usage = data.get("usage", {})

    try:
        parsed = json.loads(content)
    except json.JSONDecodeError:
        return {"raw": content, "usage": usage, "parse_error": True}

    return {"parsed": parsed, "usage": usage, "parse_error": False}


def estimate_cost(provider: str, model: str,
                  prompt_tokens: int, completion_tokens: int) -> Optional[float]:
    """Estimate cost in RMB."""
    p = PRICING.get(provider, {}).get(model)
    if not p:
        return None
    return (prompt_tokens / 1_000_000) * p["input"] + \
           (completion_tokens / 1_000_000) * p["output"]


# ═══════════════════════════════════════════════════════════
#  Routes — Pages
# ═══════════════════════════════════════════════════════════

@app.get("/", response_class=HTMLResponse)
async def index():
    """Serve the control panel."""
    html_path = WEBAPP_DIR / "templates" / "index.html"
    return HTMLResponse(html_path.read_text(encoding="utf-8"))


# ═══════════════════════════════════════════════════════════
#  Routes — API: Auth
# ═══════════════════════════════════════════════════════════

@app.post("/api/auth/verify")
async def verify_access_token(_auth: bool = Depends(verify_token)):
    """Verify that the provided token is valid."""
    return {"ok": True, "message": "令牌有效"}


# ═══════════════════════════════════════════════════════════
#  Routes — API: Config
# ═══════════════════════════════════════════════════════════

@app.get("/api/config/defaults")
async def get_defaults(_auth: bool = Depends(verify_token)):
    """Get default config from config.yaml."""
    cfg = load_config_yaml()
    return {
        "provider": cfg["api"]["provider"],
        "model": cfg["api"]["model"],
        "base_url": cfg["api"]["base_url"],
        "temperature": cfg["generation"]["temperature"],
        "max_tokens": cfg["generation"]["max_tokens"],
    }


@app.get("/api/providers")
async def list_providers(_auth: bool = Depends(verify_token)):
    """List all provider presets."""
    return PROVIDER_PRESETS


# ═══════════════════════════════════════════════════════════
#  Routes — API: Profiles
# ═══════════════════════════════════════════════════════════

@app.get("/api/profiles")
async def list_profiles(_auth: bool = Depends(verify_token)):
    """List all profiles (without API keys)."""
    profiles = []
    for f in sorted(PROFILES_DIR.glob("*.json")):
        pid = f.stem
        profile = _load_profile(pid)
        if profile:
            profiles.append(_profile_to_response(profile))
    return profiles


@app.post("/api/profiles")
async def create_profile(request: Request, _auth: bool = Depends(verify_token)):
    """Create a new profile."""
    body = await request.json()
    pid = str(uuid.uuid4())[:12]
    now = datetime.now(timezone.utc).isoformat()

    profile = {
        "id": pid,
        "name": body.get("name", "New Profile"),
        "model_id": body.get("model_id", ""),
        "base_url": body.get("base_url", ""),
        "thinking": body.get("thinking", "off"),
        "temperature": float(body.get("temperature", 0.3)),
        "extra": body.get("extra", {}),  # For future fields
        "created_at": now,
        "updated_at": now,
    }

    raw_key = body.get("api_key", "").strip()
    _save_profile(profile, raw_key=raw_key if raw_key else None)

    profile["_encrypted_key"] = "set" if raw_key else ""
    return _profile_to_response(profile)


@app.get("/api/profiles/{pid}")
async def get_profile(pid: str, _auth: bool = Depends(verify_token)):
    """Get a single profile (without API key)."""
    profile = _load_profile(pid)
    if not profile:
        raise HTTPException(404, f"Profile {pid} not found")
    return _profile_to_response(profile)


@app.put("/api/profiles/{pid}")
async def update_profile(pid: str, request: Request, _auth: bool = Depends(verify_token)):
    """Update a profile. Include api_key to set/change the key."""
    profile = _load_profile(pid)
    if not profile:
        raise HTTPException(404, f"Profile {pid} not found")

    body = await request.json()
    profile["name"] = body.get("name", profile["name"])
    profile["model_id"] = body.get("model_id", profile["model_id"])
    profile["base_url"] = body.get("base_url", profile["base_url"])
    profile["thinking"] = body.get("thinking", profile.get("thinking", "off"))
    profile["temperature"] = float(body.get("temperature", profile.get("temperature", 0.3)))
    profile["extra"] = body.get("extra", profile.get("extra", {}))
    profile["updated_at"] = datetime.now(timezone.utc).isoformat()

    raw_key = body.get("api_key", "").strip()
    _save_profile(profile, raw_key=raw_key if raw_key else None)

    profile["_encrypted_key"] = profile.get("_encrypted_key", "") or ("set" if raw_key else "")
    return _profile_to_response(profile)


@app.delete("/api/profiles/{pid}")
async def delete_profile(pid: str, _auth: bool = Depends(verify_token)):
    """Delete a profile."""
    if not _load_profile(pid):
        raise HTTPException(404, f"Profile {pid} not found")
    _delete_profile_files(pid)
    return {"deleted": pid}


@app.post("/api/profiles/from-preset/{provider_key}")
async def create_from_preset(provider_key: str, request: Request, _auth: bool = Depends(verify_token)):
    """Create a profile from a provider preset in providers.yaml."""
    if provider_key not in PROVIDER_PRESETS:
        raise HTTPException(404, f"Provider '{provider_key}' not found in providers.yaml")

    preset = PROVIDER_PRESETS[provider_key]
    body = await request.json()
    raw_key = body.get("api_key", "").strip()
    model_id = body.get("model_id", "")
    if not model_id and preset.get("models"):
        model_id = preset["models"][0]["id"]

    pid = str(uuid.uuid4())[:12]
    now = datetime.now(timezone.utc).isoformat()

    profile = {
        "id": pid,
        "name": body.get("name", preset.get("name", provider_key)),
        "model_id": model_id,
        "base_url": preset.get("base_url", ""),
        "thinking": body.get("thinking", "off"),
        "temperature": float(body.get("temperature", 0.3)),
        "extra": body.get("extra", {}),
        "created_at": now,
        "updated_at": now,
    }

    _save_profile(profile, raw_key=raw_key if raw_key else None)
    profile["_encrypted_key"] = "set" if raw_key else ""
    return _profile_to_response(profile)


@app.post("/api/profiles/fetch-models")
async def fetch_models(request: Request, _auth: bool = Depends(verify_token)):
    """Given a base_url and optional api_key, try to fetch available models."""
    body = await request.json()
    base_url = body.get("base_url", "").strip().rstrip("/")
    api_key = body.get("api_key", "").strip()

    if not base_url:
        raise HTTPException(400, "Missing base_url")

    # If api_key not provided, try to look up from profile
    profile_id = body.get("profile_id", "")
    if not api_key and profile_id:
        profile = _load_profile(profile_id)
        if profile and profile.get("_encrypted_key"):
            try:
                api_key = _decrypt_key(profile["_encrypted_key"])
            except Exception:
                pass

    headers = {"Content-Type": "application/json"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"

    try:
        resp = requests.get(f"{base_url}/models", headers=headers, timeout=15)
        if resp.status_code == 200:
            data = resp.json()
            models = []
            for m in data.get("data", []):
                models.append({"id": m.get("id", ""), "owned_by": m.get("owned_by", "")})
            return {"ok": True, "models": models}
        else:
            return {"ok": False, "error": f"HTTP {resp.status_code}: {resp.text[:200]}"}
    except Exception as e:
        return {"ok": False, "error": str(e)[:200]}


# ═══════════════════════════════════════════════════════════
#  Routes — API: Roots
# ═══════════════════════════════════════════════════════════

@app.get("/api/roots")
async def list_roots(_auth: bool = Depends(verify_token)):
    """List all ground-truth root files (roots/*.json)."""
    return generate_v61.list_roots()


# ═══════════════════════════════════════════════════════════
#  Routes — API: Generate
# ═══════════════════════════════════════════════════════════

@app.post("/api/generate")
async def generate(request: Request, _auth: bool = Depends(verify_token)):
    """Generate a v6.2 word entry (word-centric) from a ground-truth root file.

    Body:
      word_id     (required)  e.g. "spirit_2"
      root_id     (required)  e.g. "lat-spirare"
      spelling    (optional)  word.spelling if different from word_id
      disamb      (optional)  disambiguation text (empty = null)
      profile_id  (required unless dry_run)  profile whose key is used
      dry_run     (optional)  render prompt only, no LLM call
    """
    body = await request.json()
    word_id = body.get("word_id", "").strip()
    root_id = body.get("root_id", "").strip()
    profile_id = body.get("profile_id", "").strip()
    spelling = (body.get("spelling") or "").strip() or None
    disamb = body.get("disamb") or ""
    max_tokens = int(body.get("max_tokens", 16384))
    dry_run = bool(body.get("dry_run", False))

    if not word_id:
        raise HTTPException(400, "缺少 word_id")
    if not root_id:
        raise HTTPException(400, "缺少 root_id")
    if not dry_run and not profile_id:
        raise HTTPException(400, "缺少 profile_id")

    # ── Dry run: render prompt without calling the LLM ──
    if dry_run:
        try:
            system_prompt = generate_v61.build_system_prompt(
                word_id, root_id, spelling, disamb,
                model_name=body.get("model", ""))
        except FileNotFoundError as e:
            raise HTTPException(404, str(e))
        prompt_chars = len(system_prompt)
        return {
            "word_id": word_id,
            "root_id": root_id,
            "status": "DRY_RUN",
            "prompt_chars": prompt_chars,
            "prompt_preview": system_prompt[:2000] + ("..." if prompt_chars > 2000 else ""),
        }

    # ── Call v6.2 generator ──
    t_start = time.time()
    try:
        res = generate_v61.generate_word(word_id, root_id, spelling, disamb, profile_id,
                                         max_tokens=max_tokens)
    except FileNotFoundError as e:
        raise HTTPException(404, str(e))
    except RuntimeError as e:
        return JSONResponse({
            "word_id": word_id, "root_id": root_id,
            "status": "API_ERROR", "error": str(e),
        }, status_code=502)
    except (json.JSONDecodeError, ValueError) as e:
        return JSONResponse({
            "word_id": word_id, "root_id": root_id,
            "status": "JSON_ERROR", "error": str(e),
        }, status_code=502)

    t_elapsed = time.time() - t_start
    usage = res["usage"]
    pt = usage.get("prompt_tokens", 0)
    ct = usage.get("completion_tokens", 0)
    entry = res["entry"]
    meta = entry.get("meta", {})
    label = entry.get("story", {}).get("label", {})
    cards = entry.get("story", {}).get("narrative", {}).get("cards", [])
    divergent = entry.get("evidence", {}).get("divergent_relatives", [])

    result_data = {
        "word_id": word_id,
        "root_id": root_id,
        "status": "OK",
        "model": res["model"],
        "tokens": {"prompt": pt, "completion": ct, "total": pt + ct},
        "elapsed_s": round(t_elapsed, 1),
        "schema_ok": res["passed"],
        "schema_errors": res["errors"],
        "warnings": res["warnings"],
        "word_level": meta.get("word_level", "?"),
        "publishing_level": meta.get("publishing_level", "?"),
        "label": label,
        "story_engine_tag": entry.get("story", {}).get("narrative", {}).get("story_engine_tag", "?"),
        "card_count": len(cards),
        "divergent_count": len(divergent),
        "output_filename": res["output_filename"],
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "full_result": entry,
    }

    # Store in history
    generation_history.insert(0, {
        "id": str(uuid.uuid4())[:8],
        "timestamp": result_data["generated_at"],
        "root_id": root_id,
        "word_id": word_id,
        "status": "OK",
        "word_level": meta.get("word_level", "?"),
        "tokens": pt + ct,
        "cost": None,
        "elapsed_s": round(t_elapsed, 1),
        "schema_ok": res["passed"],
        "output_file": res["output_filename"],
    })

    return result_data


# ═══════════════════════════════════════════════════════════
#  Routes — API: Analyze (Homograph Detection)
# ═══════════════════════════════════════════════════════════

ANALYZE_PROMPT = """You are an etymological root detector. Given an English word, identify ALL distinct etymological roots (origins) across ALL its meanings.

CRITICAL: Analyze by SENSE, not just by spelling. A single English word may have multiple meanings that trace back to DIFFERENT etymological roots — even though they share the same spelling.

Example: "prize"
- "prize" (award/reward) ← Latin pretium (price) ← PIE *per- (to trade)
- "prize" (captured ship/spoils) ← Latin prehendere (seize) ← PIE *ghend- (to seize)
These two senses of "prize" look identical but come from completely different roots.

For each root found, output:
- root_id: "{lang_code}-{root_form}" (e.g., "lat-pretium")
- root_language: full language name (e.g., "Latin")
- root_language_code: ISO 639-3 code (e.g., "lat")
- root_form: the root word form (e.g., "pretium")
- root_gloss: English meaning of the root
- root_pie: PIE root if known and well-supported, otherwise null
- root_pie_gloss: PIE meaning if known, otherwise null
- modern_meaning: which sense(s) of the modern English word come from this root (in English)

Also output a top-level `senses` array mapping each distinct modern meaning to its root_id:
- senses[].gloss: the modern meaning in English (e.g., "award/reward")
- senses[].root_id: which root this sense comes from

RULES:
1. ACCURACY FIRST. If PIE ancestry has no scholarly consensus (e.g., de Vaan says spirare is onomatopoeic), set root_pie to null.
2. COMPLETENESS. Check carefully for homographs AND for sense-level splits. If multiple unrelated roots exist, list ALL of them, and map each sense correctly.
3. NO INVENTION. Only output roots you are confident about. One honest root is better than two speculative ones.
4. NO RANKING. Do not mark any root as "primary". Every root and every sense is treated equally.
5. OUTPUT FORMAT. Return valid JSON: {"word": "...", "roots": [...], "senses": [...]}
   If only one root exists, roots is a one-element array and senses maps all meanings to that single root_id."""


@app.post("/api/analyze")
async def analyze_word(request: Request, _auth: bool = Depends(verify_token)):
    """Detect all etymological roots for an English word. Handles homographs."""
    body = await request.json()
    word = body.get("word", "").strip().lower()
    profile_id = body.get("profile_id", "").strip()

    if not word:
        raise HTTPException(400, "缺少 word 参数")

    # Resolve profile
    profile = _load_profile(profile_id) if profile_id else None
    if profile_id and not profile:
        raise HTTPException(404, f"Profile {profile_id} not found")

    base_url = body.get("base_url") or (profile.get("base_url", "https://api.deepseek.com/v1") if profile else "https://api.deepseek.com/v1")
    model = body.get("model") or (profile.get("model_id", "deepseek-v4-pro") if profile else "deepseek-v4-pro")

    # Resolve API key
    api_key = body.get("api_key", "").strip()
    if not api_key and profile and profile.get("_encrypted_key"):
        try:
            api_key = _decrypt_key(profile["_encrypted_key"])
        except Exception:
            raise HTTPException(400, "Failed to decrypt API key")
    if not api_key:
        raise HTTPException(400, "缺少 API Key 或 profile_id")

    # Call LLM
    payload = {
        "model": model,
        "messages": [
            {"role": "system", "content": ANALYZE_PROMPT},
            {"role": "user", "content": f'Analyze the word: "{word}". Return JSON.'},
        ],
        "temperature": 0.1,
        "max_tokens": 2048,
        "response_format": {"type": "json_object"},
    }

    try:
        resp = requests.post(
            f"{base_url.rstrip('/')}/chat/completions",
            headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
            json=payload,
            timeout=120,
        )
    except requests.RequestException as e:
        raise HTTPException(502, f"API 请求失败: {e}")

    if resp.status_code != 200:
        raise HTTPException(502, f"API 返回 {resp.status_code}: {resp.text[:500]}")

    data = resp.json()
    content = data["choices"][0]["message"]["content"]
    usage = data.get("usage", {})

    try:
        parsed = json.loads(content)
    except json.JSONDecodeError:
        return JSONResponse({
            "word": word,
            "status": "JSON_ERROR",
            "raw_output": content[:1000],
        }, status_code=422)

    # Validate structure
    roots = parsed.get("roots", [])
    if not isinstance(roots, list) or len(roots) == 0:
        return JSONResponse({
            "word": word,
            "status": "NO_ROOTS_FOUND",
            "raw_output": parsed,
        }, status_code=422)

    is_homograph = len(roots) > 1
    senses = parsed.get("senses", [])

    return {
        "word": word,
        "is_homograph": is_homograph,
        "root_count": len(roots),
        "sense_count": len(senses) if isinstance(senses, list) else 0,
        "roots": roots,
        "senses": senses,
        "tokens": {
            "prompt": usage.get("prompt_tokens", 0),
            "completion": usage.get("completion_tokens", 0),
        },
    }


# ═══════════════════════════════════════════════════════════
#  Routes — API: History
# ═══════════════════════════════════════════════════════════

@app.get("/api/history")
async def get_history(limit: int = 20, _auth: bool = Depends(verify_token)):
    """Get generation history."""
    return generation_history[:limit]


@app.delete("/api/history")
async def clear_history(_auth: bool = Depends(verify_token)):
    """Clear generation history."""
    generation_history.clear()
    return {"ok": True}


# ═══════════════════════════════════════════════════════════
#  Routes — API: Download result
# ═══════════════════════════════════════════════════════════

@app.get("/api/download/{filename}")
async def download_result(filename: str, _auth: bool = Depends(verify_token)):
    """Download a generated JSON file (words/ first, then legacy output/)."""
    for sub in ("words", "output"):
        file_path = GENERATOR_DIR / sub / filename
        if file_path.exists():
            return FileResponse(
                str(file_path),
                media_type="application/json",
                filename=filename,
            )
    raise HTTPException(404, "文件不存在")


# ═══════════════════════════════════════════════════════════
#  Mount static files (must be last)
# ═══════════════════════════════════════════════════════════

app.mount("/static", StaticFiles(directory=str(WEBAPP_DIR / "static")), name="static")


# ═══════════════════════════════════════════════════════════
#  Main
# ═══════════════════════════════════════════════════════════

if __name__ == "__main__":
    import uvicorn
    print(f"🚀 VerbSphere Control Panel v1.1.0")
    print(f"   🔑 Access token: {ACCESS_TOKEN}")
    print(f"   🔗 URL: ?token={ACCESS_TOKEN}")
    print(f"   Generator dir: {GENERATOR_DIR}")
    print(f"   Roots CSV:     {GENERATOR_DIR / 'roots_sample.csv'}")
    print(f"   Prompt:        {GENERATOR_DIR / load_config_yaml()['prompt']['template']}")
    print(f"   Output dir:    {GENERATOR_DIR / 'output'}")
    print()
    uvicorn.run(app, host="0.0.0.0", port=8090, log_level="info")
