# VerbSphere Webapp v4.1 — 基础设施重构 Spec

> 创建: 2026-08-07 | 状态: implementing | 负责: 项目负责人 + M1

## 背景

v4.0 Control Panel 已具备基本功能，但存在阻碍实际使用的基建问题。本次重构聚焦三个目标：配置数据化、Profiles 管理系统、UI 国际化。

## 一、配置数据化：providers.yaml

将硬编码在 `server.py` 中的 `PROVIDER_PRESETS` 和 `PRICING` 抽出到配置文件。

**文件**：`src/generator/providers.yaml`

```yaml
providers:
  deepseek:
    name: "DeepSeek"
    base_url: "https://api.deepseek.com/v1"
    models:
      - id: "deepseek-v4-pro"
        name: "DeepSeek V4 Pro"
        description: "旗舰推理模型，1M上下文 / Frontier reasoning, 1M context"
      - id: "deepseek-v4-flash"
        name: "DeepSeek V4 Flash"
        description: "高速经济模型，1M上下文 / Fast & efficient, 1M context"
    pricing:
      deepseek-v4-pro:  { input: 3.17, output: 6.34 }   # ¥ per 1M tokens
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

**server.py 改为**：读取 `providers.yaml`，不再硬编码。

## 二、Profiles 管理系统

核心思路：参考 M1 自己的 API 管理方式（`.env` + `config.yaml`），将其显式化为用户可操作的 profiles。

### 数据结构

每个 profile 一个 JSON 文件，存在 `src/webapp/profiles/`：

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

- `api_key` 只存 SHA256 hash，原 key 加密存储在独立文件（权限 600）
- 前端永远无法读取明文 key——只能设置/更新，不能查看

### API 端点

```
GET    /api/profiles                  → 列出所有 profiles（不含 key）
POST   /api/profiles                  → 新建 profile
GET    /api/profiles/{id}             → 获取单个 profile（不含 key）
PUT    /api/profiles/{id}             → 更新 profile（含 key 更新）
DELETE /api/profiles/{id}             → 删除 profile（同时删除加密 key 文件）
POST   /api/profiles/fetch-models     → 给定 base_url，拉取 /v1/models 返回列表
```

### 联邦预设（从 providers.yaml 一键创建）

```
POST /api/profiles/from-preset/{provider_key}
```

从 `providers.yaml` 中读取预设配置，自动创建 profile（用户只需填 API key）。

### API Key 安全规则

1. Key 输入框 `type="password"`，提交后立即清空
2. 页面只显示固定长度 `••••••••`，不可切换为明文
3. 没有 "Present/Masked" 切换按钮，没有眼睛 emoji
4. 后端返回 profile 时，`api_key` 字段为 `"••••••••"`（固定占位符）
5. 真实 key 加密存储，权限 600

## 三、UI 结构

### 导航

```
┌──────────────────────────────────────────┐
│  🌐 VerbSphere v4.1    [Profiles] [Generate]    EN/中文 │
└──────────────────────────────────────────┘
```

两个主页面：
- **Profiles 页**：列表 + 编辑面板
- **Generate 页**：选 profile → 选根节点 → 生成（保持现有功能但改用 profile）

### Profiles 页面

```
┌──────────────────────────────────────────────┐
│  Profiles                                     │
│                                               │
│  ┌─ DeepSeek V4 Pro ───────────────────────┐ │
│  │  deepseek-v4-pro                         │ │
│  │  api.deepseek.com                        │ │
│  │  Key: ••••••••              [Edit] [Del] │ │
│  └──────────────────────────────────────────┘ │
│                                               │
│  ┌─ SiliconFlow V3.2 ──────────────────────┐ │
│  │  deepseek-ai/DeepSeek-V3.2               │ │
│  │  api.siliconflow.cn                      │ │
│  │  Key: ••••••••              [Edit] [Del] │ │
│  └──────────────────────────────────────────┘ │
│                                               │
│  [+ New from preset ▾]  [+ Custom profile]    │
└──────────────────────────────────────────────┘
```

### Profile 编辑面板（覆盖层）

```
┌──────────────────────────────────────────────┐
│  Edit Profile                          [✕]   │
│                                               │
│  Name          [DeepSeek V4 Pro          ]    │
│  Model ID      [deepseek-v4-pro          ]    │
│  Base URL      [https://api.deepseek.com ]    │
│  Thinking      [off|low|medium|high  ▾  ]    │
│  Temperature   [=========●---------] 0.3      │
│                                               │
│  ── Model Discovery ──                        │
│  Models URL    [https://api.deepseek.com/]    │
│  [Fetch] → [v4-pro] [v4-flash] [...]          │
│                                               │
│  ── API Key ──                                │
│  Current: ••••••••                             │
│  New Key: [                            ]      │
│  [Update Key]  (输入后清空，不可查看)          │
│                                               │
│               [Save]  [Delete]  [Cancel]       │
└──────────────────────────────────────────────┘
```

## 四、国际化（i18next）

### 方案

- 使用 `i18next`（纯 vanilla JS，CDN 加载，~10KB gzip）
- 语言包：`static/i18n/zh.json`、`static/i18n/en.json`
- 页面顶部语言切换按钮：`EN / 中文`
- 选择存 localStorage，刷新保持
- 所有 UI 文本通过 `data-i18n` 属性绑定

### 范围

- Profiles 页面全部文本
- Generate 页面全部文本
- 登录界面
- 错误提示

## 五、不做什么

- ❌ 不做用户认证系统
- ❌ 不做暗色模式
- ❌ 不做移动端适配
- ❌ 不重构生成引擎

## 六、实施顺序

```
Phase 1: providers.yaml  + server.py 读取      ← 数据配置化
Phase 2: Profiles 后端 CRUD                     ← API 层
Phase 3: i18next 框架 + 语言切换               ← UI 地基
Phase 4: Profiles 前端（列表 + 编辑面板）       ← 界面层
Phase 5: Generate 页面改用 profile              ← 集成
Phase 6: 清理旧代码、端到端验证                  ← 收尾
```
