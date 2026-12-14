# VerbSphere Webapp v4.1 — infrastructure refactor spec

> Created: 2026-08-07 | Status: implementing | Owner: project owner + M1

## Background

The v4.0 Control Panel works, but has infrastructure problems that block real use. This refactor has three goals: configuration as data, a Profiles management system, and UI internationalisation.

## 1. Configuration as data: providers.yaml

Move the `PROVIDER_PRESETS` and `PRICING` tables hard-coded in `server.py` into a config file.

**File**: `src/generator/providers.yaml`

```yaml
providers:
  deepseek:
    name: "DeepSeek"
    base_url: "https://api.deepseek.com/v1"
    models:
      - id: "deepseek-v4-pro"
        name: "DeepSeek V4 Pro"
        description: "Frontier reasoning model, 1M context"
      - id: "deepseek-v4-flash"
        name: "DeepSeek V4 Flash"
        description: "Fast and efficient, 1M context"
    pricing:
      deepseek-v4-pro:  { input: 3.17, output: 6.34 }   # CNY per 1M tokens
      deepseek-v4-flash: { input: 1.02, output: 2.04 }

  siliconflow:
    name: "SiliconFlow"
    base_url: "https://api.siliconflow.cn/v1"
    models:
      - id: "deepseek-ai/DeepSeek-V3.2"
        name: "DeepSeek V3.2"
      - id: "deepseek-ai/DeepSeek-R1"
        name: "DeepSeek R1"
      - id: "Qwen/Qwen3-235B-A22B"
        name: "Qwen3 235B"
      - id: "Pro/zai-org/GLM-5"
        name: "GLM-5"
    pricing:
      "deepseek-ai/DeepSeek-V3.2": { input: 1.00, output: 2.00 }
      "deepseek-ai/DeepSeek-R1":   { input: 4.00, output: 16.00 }
      "Qwen/Qwen3-235B-A22B":      { input: 1.00, output: 2.00 }
      "Pro/zai-org/GLM-5":         { input: 1.00, output: 2.00 }
```

**`server.py` changes**: read `providers.yaml`; no more hard-coding.

## 2. Profiles management system

Core idea: mirror how M1 itself manages APIs (`.env` + `config.yaml`), and make it explicit as user-editable profiles.

### Data structure

One JSON file per profile, stored in `src/webapp/profiles/`:

```json
{
  "id": "abc123",
  "name": "DeepSeek V4 Pro",
  "model_id": "deepseek-v4-pro",
  "base_url": "https://api.deepseek.com/v1",
  "thinking": "high",
  "temperature": 0.3,
  "api_key_hash": "sha256:xxxxx",
  "created_at": "2026-08-07T10:00:00Z",
  "updated_at": "2026-08-07T10:00:00Z"
}
```

- `api_key`: only a SHA-256 hash is stored; the original key sits in a separate file, encrypted, mode 600
- The frontend can never read a plaintext key — it can set or update one, never view it

### API endpoints

```
GET    /api/profiles                  → list all profiles (no keys)
POST   /api/profiles                  → create a profile
GET    /api/profiles/{id}             → fetch one profile (no key)
PUT    /api/profiles/{id}             → update a profile (including key updates)
DELETE /api/profiles/{id}             → delete a profile (and its encrypted key file)
POST   /api/profiles/fetch-models     → given a base_url, fetch /v1/models and return the list
```

### Provider presets (one-click creation from providers.yaml)

```
POST /api/profiles/from-preset/{provider_key}
```

Reads the preset from `providers.yaml` and creates the profile; the user only supplies an API key.

### API key security rules

1. The key input is `type="password"` and is cleared immediately after submit
2. The page only ever shows a fixed-length `••••••••`; no plaintext toggle
3. No "Present / Masked" switch, no eye emoji
4. When the backend returns a profile, the `api_key` field is the fixed placeholder `"••••••••"`
5. The real key is stored encrypted, mode 600

## 3. UI structure

### Navigation

```
┌──────────────────────────────────────────────┐
│  🌐 VerbSphere v4.1    [Profiles] [Generate]    EN/中文 │
└──────────────────────────────────────────────┘
```

Two main pages:
- **Profiles page**: list + edit panel
- **Generate page**: pick a profile → pick a root node → generate (existing functionality, now driven by a profile)

### Profiles page

```
┌────────────────────────────────────────────┐
│  Profiles                                   │
│                                             │
│  ┌─ DeepSeek V4 Pro ─────────────────────┐ │
│  │  deepseek-v4-pro                       │ │
│  │  api.deepseek.com                      │ │
│  │  Key: ••••••••            [Edit] [Del] │ │
│  └────────────────────────────────────────┘ │
│                                             │
│  ┌─ SiliconFlow V3.2 ────────────────────┐ │
│  │  deepseek-ai/DeepSeek-V3.2             │ │
│  │  api.siliconflow.cn                    │ │
│  │  Key: ••••••••            [Edit] [Del] │ │
│  └────────────────────────────────────────┘ │
│                                             │
│  [+ New from preset ▾]  [+ Custom profile]  │
└────────────────────────────────────────────┘
```

### Profile edit panel (overlay)

```
┌────────────────────────────────────────────┐
│  Edit Profile                        [✕]   │
│                                             │
│  Name          [DeepSeek V4 Pro        ]    │
│  Model ID      [deepseek-v4-pro        ]    │
│  Base URL      [https://api.deepseek.com]   │
│  Thinking      [off|low|medium|high  ▾ ]    │
│  Temperature   [=========●---------] 0.3    │
│                                             │
│  ── Model Discovery ──                      │
│  Models URL    [https://api.deepseek.com/]  │
│  [Fetch] → [v4-pro] [v4-flash] [...]        │
│                                             │
│  ── API Key ──                              │
│  Current: ••••••••                           │
│  New Key: [                          ]      │
│  [Update Key]  (cleared on submit, unreadable) │
│                                             │
│               [Save]  [Delete]  [Cancel]     │
└────────────────────────────────────────────┘
```

## 4. Internationalisation (i18next)

### Approach

- Use `i18next` (vanilla JS, CDN, ~10 KB gzipped)
- Language packs: `static/i18n/zh.json`, `static/i18n/en.json`
- A language switch at the top of the page: `EN / 中文`
- The choice is stored in localStorage and survives a reload
- All UI text is bound through `data-i18n` attributes

### Scope

- Every string on the Profiles page
- Every string on the Generate page
- The login screen
- Error messages

## 5. Out of scope

- ❌ no user authentication system
- ❌ no dark mode
- ❌ no mobile layout
- ❌ no refactor of the generation engine

## 6. Implementation order

```
Phase 1: providers.yaml + server.py reads it     ← configuration as data
Phase 2: Profiles backend CRUD                   ← API layer
Phase 3: i18next framework + language switch     ← UI foundation
Phase 4: Profiles frontend (list + edit panel)   ← interface layer
Phase 5: switch the Generate page to profiles    ← integration
Phase 6: clean up old code, end-to-end check     ← wrap-up
```
