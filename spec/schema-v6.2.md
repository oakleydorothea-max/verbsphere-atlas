# VerbSphere v6.2 Schema — Word-Centric + Normalized Roots + Semantic Layering

> Version: v6.2 · 2026-08-15
> 状态: 定稿（v6.2 语义分层硬化拍板后）
> 相对 v6.0-draft 的变更：root 独立成文件、bank 借词回流修正、决策点收束、validator 硬规则。
> 相对 v6.1 的变更：`note_zh`→`note`、`breakdown` 对象数组硬校验、`examples` 按词性区分短语/句子。

---

## 0. v6.1 → v6.2 变更摘要（先看这里）

v6.1 引入 word-centric + root 归一化。v6.2 在此基础上硬化"语义分层"（`word.senses`）与"词法洞察"（`morphology_insight.breakdown`），三个变更：

| # | v6.1 | v6.2 | 原因 |
|---|---|---|---|
| 1 | `word.senses[].note_zh` | **`word.senses[].note`** | 字段名必须语言中立——叙事层已靠 `meta.language` 本地化，`_zh` 后缀会破坏未来多语言扩展（技术债趁早还） |
| 2 | `breakdown` 结构无校验 | **`breakdown` 硬校验：`applies=true` 时必须是 `[{morpheme, gloss}]` 对象数组** | 词缀的 gloss 是词源项目核心信息，不允许模型偷懒只给字符串（如 `["ex-", "-pire"]`） |
| 3 | `examples` 未区分词性 | **`examples` 按词性：名词/形容词→短语，动词→完整例句** | 动词需要完整句才能体现用法，名词/形容词用短语更自然（prompt 风格指南，非 validator 硬规则） |

---

## 0b. v6.0-draft → v6.1 变更摘要

v6.0-draft 提交 项目负责人 审阅后，Claude 提了两条结构性批评，项目负责人拍板方案 B。本版相对 draft 有五个实质变更：

| # | draft | v6.1 | 原因 |
|---|---|---|---|
| 1 | root 内联在词条 `roots[]` | **root 独立成 `roots/*.json`** | 共享上游只存一份，真正归一化（方案 B） |
| 2 | `data.full_evolution_chain` 含共享上游 | **`data.local_chain`**（只含自家线） | 上游移到 root 文件，词条不再复制 |
| 3 | bank_2 的 root = `it-banca`（意大利原生） | **bank_2 的 root = 日耳曼 `*bankiz`（借词回流）** | 词源事实修正：banca 是日耳曼借词，非意大利原生 |
| 4 | 决策点 4 建议 PIE 层 HIDDEN_LINK 高潮 | **重逢锚点下移到日耳曼层 `*bank-`** | 日耳曼层可靠，PIE `*bʰeg-` 是有争议重构，降 Layer 3 标 LOW |
| 5 | `divergent_descendants` 待定名 / `target_language` 待定去留 | **改名 `divergent_relatives`，删 `target_language`** | 前者精确且保留"分叉"意味；后者功能已被 word-centric 结构消除 |

**新增的 validator 硬规则**（§11）：`local_chain` 的 node_id 不得等于任何被引用 root 的 `shared_upstream` node_id——归一化不靠约定，靠硬校验焊死。

---

## 1. 为什么要改（设计原则回顾）

v5.3 是 root-centric：一个 entry 的主键是词根（如 `lat-spirare`），`modern_forms` 数组挂 3-4 个现代词。这带来三个问题：

1. **违背词源学惯例**：OED / Etymonline / de Vaan 都以现代词为主键，词根是解释路径上的节点。
2. **生成质量被稀释**：LLM 一次要同时写好 spirit + inspire + expire 四个词，注意力分散，每个词只剩一句话。
3. **无法处理同形异源**：`bank`（河岸，PGmc）和 `bank`（银行，意大利语）在 root-centric 下无处安放——它们是两个不同词根的现代词，撞在同一个拼写上。

v6 改为 word-centric：每个现代词一个独立 entry，词根变成 entry 内的"血缘标签"。

**关键认知：内容不重写，只重新归属。** spirit 从"spirare 的现代形式"变成"独立词条，词源可追溯至 spirare"。故事本身不变，叙事的焦点对象从"词根"收敛到"词"。

**v6.1 新增的第二层认知：共享链也不复制，只归一化。** word-centric 解决"一个词根被稀释成四个词"的问题，但若不处理，inspire/expire/respire 会各自复制"Proto-Italic → Latin spirare"这段共享上游。v6.1 把共享上游抽出来独立成 root 文件，词条只存自己家的线。

---

## 2. 核心变化一览（v5.3 → v6.1）

| 层 | v5.3 | v6.1 | 说明 |
|---|---|---|---|
| 顶层主键 | `root_id` | `word_id` | 现代词 + 序号，如 `spirit_1`、`bank_1` |
| 词根对象 | `root`（单对象，内联） | `roots`（数组，只存引用）+ 独立 `roots/*.json` | 词根本体独立成文件，词条只挂 `root_id` |
| 现代词 | `modern_forms`（数组） | `word`（单对象） | 每个 entry 就是 ONE 现代词 |
| 演化链 | `data.full_evolution_chain`（含上游+分支） | `data.local_chain`（只含自家线） | 上游移入 root 文件的 `shared_upstream` |
| 词根→词 | 内联（root 下挂 forms） | 反向索引 `index/root_index.json` | generator 自动生成，LLM 不参与 |
| 展示标签 | 无 | `disambiguation` | 同形异源时的语义标签，如"河岸"/"银行" |
| story 视角 | 词根传记 | 词传记 | 焦点对象改变，卡片只讲这个词自己 |
| evidence / data | 保留 | 基本保留 | 三层架构是 v5 精华，不动 |

### 保留不变的部分（降低迁移成本）

- **三层架构** `story / evidence / data`：早期原型五大视图的映射基础，全部保留。
- **story 内部结构**：`label / narrative / core_meaning / quiet_word_note`，字段不变。
- **evidence 结构**：`semantic_shifts / morphology_insight / cultural_notes` 完全不变（仅 `divergent_descendants` 改名）。
- **data 结构**：`sound_changes / all_cognates / word_family / etymology_hypotheses / quality` 不变（仅 `full_evolution_chain` 改名并收缩为 `local_chain`）。
- **枚举值**：`REVERSAL / METAPHOR / COGNATE / BORROWED` 等一律英文不翻译。
- **word_level / publishing_level / quiet_word_note** 的 A/B/C 分级规则不变。

### 真正变化的五个地方

1. `root_id` → `word_id`（主键语义反转）
2. `root`（单，内联）→ `roots`（数组，引用）+ `roots/*.json`（独立文件）
3. `modern_forms`（数组）→ `word`（单对象）
4. `full_evolution_chain` → `local_chain`（剪枝 + 上游归一化）
5. `divergent_descendants` → `divergent_relatives`（改名 + 语义微调）
---

## 3. word_id 编号规则（已拍板）

**最终结论：总是带序号。**

```
word_id = "{spelling}_{序号}"
```

- 无同形异源：`spirit_1`（序号总是从 1 开始）
- 同形异源：`bank_1`（河岸）、`bank_2`（银行）

**理由（比 draft 更硬）**：序号由分配系统统一管理，generator 每次生成时无需知道该词是否已有其他词源。更重要的是——**未来若新增同形异源词（如 `bank_3`），不改变已存在的主键**。若采用"无歧义不带序号"方案，将来给 `spirit` 补上第二个词源时，`spirit` 要改成 `spirit_1`，所有引用 `spirit` 的文件全部失效。带序号 = 主键永不变。

**配套的展示标签** `disambiguation`：
- `spirit_1.disambiguation = null`（无需区分）
- `bank_1.disambiguation = "河岸"`、`bank_2.disambiguation = "银行"`

---

## 4. 拆分规则（split rules）

| 情况 | 是否拆 | word_id | 例子 |
|---|---|---|---|
| 拼写相同 + 词源不同 | ✅ 必拆 | `bank_1` / `bank_2` | bank（河岸/银行） |
| 拼写相同 + 同根 + 语义显著分化 | 视叙事而定 | `pupil_1` / `pupil_2` | pupil（学生/瞳孔） |
| 拼写变体 | ❌ 不拆 | 并入 `variant_spellings` | color ↔ colour |
| 词性变体 | ❌ 不拆 | 条目内多条语义线 | spirit n. / v. |
| 同形同源同义 | ❌ 不拆 | 单 entry | 常规词 |

**判断标准（给 generator 用）**：两个义项是否"各有独立完整的演化叙事"？
- bank 河岸 vs 银行 → 两条完全不同的演化链，必拆。
- pupil 学生 vs 瞳孔 → 同源（都来自拉丁 pupilla），但叙事不同（一个讲"小男孩"，一个讲"眼睛里的小人倒影"），拆。
- spirit n. vs v. → 动词义是名词义的引申，共享同一条演化链，不拆。
---

## 5. 三目录文件结构（方案 B 核心）

word-centric 的归一化落地为三个目录，彻底区分"词根本体"和"词条目"：

```text
src/generator/output/v6.1/
├── roots/                    # 词根本体，共享上游只存一份
│   ├── lat-spirare.json
│   ├── lat-bellus.json
│   ├── gem-pro-bankon.json   # bank_1（河岸）的词根
│   └── gem-pro-bankiz.json   # bank_2（银行）的词根（借词回流）
├── words/                    # 每个现代词一个 entry
│   ├── spirit_1.json
│   ├── inspire_1.json
│   ├── expire_1.json
│   ├── bank_1.json
│   └── bank_2.json
└── index/                    # generator 机械生成，LLM 不参与
    ├── manifest.json         # word_id → 元信息（主索引）
    └── root_index.json       # root_id → words[]（反向索引）
```

**职责划分**：

| 目录 | 谁写 | 内容 | 是否共享 |
|---|---|---|---|
| `roots/` | LLM 首次生成该词根时写 | 词根本体 + `shared_upstream`（PIE→根本体的共享链） | ✅ 全项目共享，只存一份 |
| `words/` | LLM 每个词写一份 | 词的 `word`/`story`/`evidence` + `local_chain`（自家线） | ❌ 一 entry 一文件 |
| `index/` | generator 脚本扫描聚合 | `manifest.json` + `root_index.json` | ✅ 纯机械，零 LLM 成本 |

**生成流程（重要）**：

1. 生成 `words/spirit_1.json` 前，先检查 `roots/lat-spirare.json` 是否存在。
2. 不存在 → 先写 root 文件（含 shared_upstream），再写 word 文件。
3. 已存在 → 复用 root 文件，word 文件只挂 `root_id` + `attach_node`。
4. 全部生成完 → generator 扫描 `words/` 的 `roots[].root_id`，聚合出 `index/root_index.json`。

这个流程保证：**共享上游（Proto-Italic → Latin spirare）无论被多少个词引用，只写一次。**

---

## 6. 完整 JSON 结构

### 6.1 词条目结构（words/spirit_1.json）

```json
{
  "schema_version": "6.1",
  "word_id": "spirit_1",
  "disambiguation": null,

  "meta": {
    "schema_version": "6.1",
    "word_id": "spirit_1",
    "language": "zh",
    "word_level": "A",
    "publishing_level": "FULL",
    "level_reason": "...",
    "generated_by": "deepseek-v4-pro",
    "generated_at": "2026-08-13T12:00:00Z",
    "source": "Training data"
  },

  "word": {
    "spelling": "spirit",
    "variant_spellings": [],
    "pronunciation": { "ipa": "/ˈspɪrɪt/", "uk_ipa": null, "us_ipa": null, "variants": [] },
    "pos": "n.",
    "gloss": "soul, mind, supernatural being, essence, alcohol",
    "register": "common"
  },

  "roots": [
    {
      "root_id": "lat-spirare",
      "role": "primary",
      "attach_node": "lat-spirare"
    }
  ],

  "story": { /* 结构与 v5.3 完全一致，但焦点是"这个词" */ },

  "evidence": {
    "evolution_snapshot": [],
    "semantic_shifts": [],
    "morphology_insight": {},
    "divergent_relatives": [],
    "cultural_notes": []
  },

  "data": {
    "local_chain": [],
    "sound_changes": [],
    "all_cognates": [],
    "word_family": [],
    "etymology_hypotheses": [],
    "quality": {}
  }
}
```

### 6.2 词根记录结构（roots/lat-spirare.json）

```json
{
  "schema_version": "6.1",
  "root_id": "lat-spirare",
  "root_form": "spirare",
  "root_gloss": "to breathe, blow",
  "root_language": "Latin",
  "root_language_code": "lat",
  "root_pie": null,
  "root_pie_gloss": null,
  "shared_upstream": [
    {
      "node_id": "itc-pro-speizao",
      "language": "Proto-Italic",
      "lang_code": "itc-pro",
      "time_period": "~ 1000 BCE",
      "word_form": "*speizāō",
      "meaning": "呼吸，吹",
      "derivation_type": "ORIGIN",
      "source_confidence": "RECONSTRUCTED",
      "first_attested": null
    },
    {
      "node_id": "lat-spirare",
      "language": "Latin",
      "lang_code": "lat",
      "time_period": "~ 1st century BCE",
      "word_form": "spirare",
      "meaning": "呼吸，吹气",
      "derivation_type": "INHERITED",
      "source_confidence": "ATTESTED",
      "first_attested": "~ 1st century BCE"
    }
  ]
}
```

**关键设计**：`shared_upstream` 的最后一项 `node_id` 就是词根本体（`lat-spirare`），它既是 root 文件的终点，也是所有词条 `local_chain` 的挂靠锚点。
---

## 7. 字段语义说明

### `word`（替代 `modern_forms` 单元素）

| 字段 | 说明 | 变化 |
|---|---|---|
| `spelling` | 现代词拼写（主拼写） | 原 `modern_forms[].spelling` |
| `variant_spellings` | 拼写变体数组，如 `["colour"]` | **新增**，承接"不拆"的变体 |
| `pronunciation` | 音标（ipa / uk / us / variants） | 原 `modern_forms[].pronunciation` |
| `pos` | 主词性 | 原 `modern_forms[].pos` |
| `gloss` | 英文释义 | 原 `modern_forms[].gloss`，**始终英文** |
| `register` | 语域 | 原 `modern_forms[].register` |

> 删除 `language / lang_code / is_main_focus`：现代词默认是 English，不需要 language 字段；`is_main_focus` 的概念在 word-centric 下消失（每个 entry 本身就是主角）。
> `meta.language = "zh"` 保留，它标记的是**界面语言**（生成叙事用什么语言写），不是目标词语言。

### `word.senses`（语义分层数组，v6.2 新增 `plural_form` + `senses`）

v6.2 为 word 对象新增两个字段，用于前端"语义分层"展示：

| 字段 | 说明 | 规则 |
|---|---|---|
| `plural_form` | 名词的复数形式（如 `"spirits"`） | 无变格词（形容词/动词/副词）统一写 JSON `null`——字段恒存在，`null` = "不适用"（方案 A，已拍板） |
| `senses` | 每个 distinct 义项一条，按现代使用频率降序 | 非空数组，排序 high→medium→low |

每个 sense 的六个字段（v6.2 起 `note_zh` 改名为 `note`）：

| 字段 | 说明 |
|---|---|
| `gloss` | **英文**——该义项的含义 |
| `layer` | `etymological`（较古/历史义）或 `modern`（当前主流义） |
| `frequency` | `high` \| `medium` \| `low`——数组必须降序 |
| `number` | `singular` \| `plural` \| `both`——该义项挂靠的语法数；无数量对立词用 JSON `null` |
| `note` | **{{TARGET_LANGUAGE}}**——该义项的短叙事说明（v6.2 由 `note_zh` 改名，字段名语言中立） |
| `examples` | **英文**——该义项用法；名词/形容词用短语，动词用简短完整例句（v6.2 按词性区分） |

> **`note_zh` → `note` 的理由**：叙事层语言已经由 `meta.language` 决定，字段名不应带 `_zh` 后缀——否则未来做英语版时"英语叙事却叫 note_zh"会自相矛盾。技术债越早还越好，趁现在只有 3 个词直接改。

### `morphology_insight.breakdown`（词法洞察，v6.2 硬校验）

`breakdown` 是词源项目的核心字段——词缀的 `gloss`（释义）是读者理解"为什么这个词是这个意思"的关键。v6.2 起加硬校验：

- **`applies: true` 时**：`breakdown` 必须是**非空数组，每个元素是 `{morpheme, gloss}` 对象**——`morpheme` 是词缀表面形式（`"sali-"`、`"ex-"`、`"-ent"`），`gloss` 是它的英文释义（`"jump"`、`"out, outward"`、`"present participle suffix"`）。
- **禁止裸字符串**：`["ex-", "-pire"]` 会被 validator 直接判 ERROR——模型不能偷懒只给字符串。
- **`applies: false` 时**：`breakdown` 必须是空数组 `[]`。

### `roots`（引用数组，替代内联 root 对象）

| 字段 | 说明 | 变化 |
|---|---|---|
| `root_id` | 血缘标签 id，指向 `roots/{root_id}.json` | 原内联 `root.root_id`，现为外键引用 |
| `role` | `primary` / `secondary` | 标记混血词的主/次源（显式字段，不用数组顺序） |
| `attach_node` | local_chain 挂靠的节点 id（通常是词根本体） | **新增**，连接词条与 root 文件的纽带 |

> 为什么是数组：beautiful 有两个源（拉丁 bellus + 日耳曼 -full），需 `roots` 数组。`role: "primary"` 标记主要演化线的起点。
> **词根的完整信息（root_form/root_gloss/root_pie/shared_upstream）不在这里，在 `roots/*.json`**。词条只存引用 + 挂靠点，这是归一化的关键。

### `data.local_chain`（替代 `full_evolution_chain`）

**这是 v6.1 最核心的结构变化。** v5.3 的 `full_evolution_chain` 包含"上游 + 分支 + 自家线"全部步骤，导致每个词复制共享上游。v6.1 拆成两半：

- **`shared_upstream`（在 root 文件）**：从最早祖先（PIE 或 Proto-Italic）到词根本体，被所有派生词共享，只存一份。
- **`local_chain`（在 word 文件）**：从词根本体的下一跳开始，到这个词自己，是这个词独有的线。

`local_chain` 每步结构（去掉 `target_language`，新增 `node_id`）：

```json
{
  "node_id": "lat-spiritus",
  "language": "Latin",
  "lang_code": "lat",
  "time_period": "~ 1st century CE",
  "word_form": "spiritus",
  "meaning": "呼吸；风；灵魂",
  "derivation_type": "DERIVED",
  "source_confidence": "ATTESTED",
  "first_attested": "~ 1st century CE"
}
```

> `node_id` 命名约定：`{lang_code}-{word_form}`（如 `lat-spiritus`、`fro-espirit`、`enm-spirit`）。node_id 全项目唯一，是 validator 硬规则的基础。
> 删除 `target_language`（见 §13 决策点 5）：它是 root-centric 时代"chain 内多语言分支"的标签，word-centric 下 chain 单线化，功能被结构消除。

### `sound_changes`：跟随节点归属

音变记录在两个相邻节点之间。v6.1 的归属规则：

- **两个节点都在 `shared_upstream`** → 音变记在 root 文件（可选字段 `shared_sound_changes`）。
- **两个节点都在 `local_chain`** → 音变记在 word 文件的 `data.sound_changes`，用 `from_node` / `to_node` 引用 `local_chain` 内的 `node_id`。
- **跨边界（shared_upstream 末 → local_chain 首）** → 罕见，暂不处理；如遇记录放 word 文件。

> 这样 spirit 家族里"Proto-Italic *speizāō → Latin spirare"这个音变（四个词共享）只存一份在 root 文件；"OF espirit → ME spirit"（spirit 独有）存在 word 文件。归一化贯穿到音变层。

### `divergent_relatives`（替代 `divergent_descendants`）

字段结构不变（`language / word / meaning / relationship_type / contrast`），改名 + 语义微调：

- **旧名 `descendants`** 暗示"后代"，但词条里的这些词是"共享词根、语义分化的亲属词"，不是"后代"。
- **新名 `relatives`** 更精确，同时保留"divergent 分叉"的意味（命运分叉是 VerbSphere 的叙事灵魂）。
- v5.3：spirare entry 的 divergent_descendants = [spirit, expire]（词根的后代）
- v6.1：spirit_1 entry 的 divergent_relatives = [expire, inspire]（词自己的亲属）

### `story`：视角反转，结构不变

结构 100% 保留 v5.3（`label / narrative / core_meaning / quiet_word_note`），但语义焦点变化：

- **v5.3 的卡片**讲"词根 spirare 如何同时孕育 spirit 和 expire"
- **v6.1 的卡片**讲"spirit 这个词如何从呼吸演变为精神、灵魂、烈酒"

同一批事实，叙事焦点从"词根的分叉"收敛到"词的旅程"。`inspire` / `expire` 不再出现在 spirit 的卡片主体里，而是作为"共享词根的亲属词"出现在 `divergent_relatives` 和 `word_family`，通过根标签链接出去。
---

## 8. index/ 反向索引 + 主索引（generator 自动生成）

多对多的"根→词"方向由反向索引承担，**不需要 LLM 参与**：

### index/root_index.json（根 → 词）

```json
{
  "lat-spirare": {
    "root_form": "spirare",
    "root_gloss": "to breathe, blow",
    "root_language": "Latin",
    "words": ["spirit_1", "inspire_1", "expire_1", "respire_1"]
  },
  "gem-pro-bankon": {
    "root_form": "*bankô",
    "root_gloss": "ridge, bank, hill",
    "root_language": "Proto-Germanic",
    "words": ["bank_1"]
  },
  "gem-pro-bankiz": {
    "root_form": "*bankiz",
    "root_gloss": "bench, shelf",
    "root_language": "Proto-Germanic",
    "words": ["bank_2"]
  }
}
```

### index/manifest.json（词 → 元信息）

```json
{
  "spirit_1": { "spelling": "spirit", "disambiguation": null, "root_ids": ["lat-spirare"] },
  "bank_1": { "spelling": "bank", "disambiguation": "河岸", "root_ids": ["gem-pro-bankon"] },
  "bank_2": { "spelling": "bank", "disambiguation": "银行", "root_ids": ["gem-pro-bankiz"] }
}
```

**生成方式**：generator 在写完所有 word entry 后，扫描每个 entry 的 `roots[].root_id`，聚合出 `root_index.json`；扫描 `word_id` / `word.spelling` / `disambiguation`，生成 `manifest.json`。纯机械操作，一个 Python 脚本即可，零 LLM 成本。

**展示层用途**：点击词卡底部的根标签（如 `spirare`）→ 滑出 Nexus 抽屉 → 读 `root_index.json["lat-spirare"].words` 列出所有词；主列表读 `manifest.json`。

**对比 v5.3 的 manifest**：v5.3 按 `root_id` 索引，v6.1 主索引按 `word_id`，反向索引是新增的第二张表。

---

## 9. 示例：spirit_1 完整 v6.1 entry

这是把现有 `lat-spirare_v4_20260812_122150.json` 拆成 word-centric + 归一化后的结果。注意两个关键变化：(1) 词条不再内联共享上游，`data.local_chain` 从 `spiritus` 开始；(2) `divergent_descendants` 改名 `divergent_relatives`。

### words/spirit_1.json

```json
{
  "schema_version": "6.1",
  "word_id": "spirit_1",
  "disambiguation": null,

  "meta": {
    "schema_version": "6.1",
    "word_id": "spirit_1",
    "language": "zh",
    "word_level": "A",
    "publishing_level": "FULL",
    "level_reason": "从呼吸到精神、灵魂、烈酒的语义旅程层层叠加，具备丰富的隐喻转折和隐藏关联。",
    "generated_by": "deepseek-v4-pro",
    "generated_at": "2026-08-13T12:00:00Z",
    "source": "Training data"
  },

  "word": {
    "spelling": "spirit",
    "variant_spellings": [],
    "pronunciation": {
      "ipa": "/ˈspɪrɪt/",
      "uk_ipa": "/ˈspɪr.ɪt/",
      "us_ipa": "/ˈspɪr.ɪt/",
      "variants": []
    },
    "pos": "n.",
    "gloss": "soul, mind, supernatural being, essence, alcohol",
    "register": "common"
  },

  "roots": [
    {
      "root_id": "lat-spirare",
      "role": "primary",
      "attach_node": "lat-spirare"
    }
  ],

  "story": {
    "label": {
      "main": "一口气吹出的灵魂",
      "sub": "从呼吸到精神、幽灵与烈酒——同一个词的语义宇宙如何层层展开。"
    },
    "narrative": {
      "cards": [
        {
          "card_type": "hook",
          "text": "spirit 今天既是"精神"，也是"幽灵"，还是"烈酒"。这三种看似无关的意思，源头只有两个字：呼吸。"
        },
        {
          "card_type": "origin",
          "text": "拉丁动词 spirare（呼吸、吹气）派生出名词 spiritus，本义是"气息、风"。古罗马人相信，呼吸是生命最直观的标志——没有气息便没有存在，所以 spiritus 顺理成章成了"生命的本质"。"
        },
        {
          "card_type": "turning_point",
          "text": "基督教语境把 spiritus 固定为"圣灵"的译词，这个词被彻底升华到纯粹精神域。与此同时，古法语 espirit 进入英语时脱落了首元音 e-，成为 spirit。"呼吸"的本义被渐渐淡忘，但"气息=生命=灵魂"的隐喻一直留在词里。"
        },
        {
          "card_type": "present",
          "text": "如今 spirit 的多义并存——school spirit（校风）、spirit of the law（法律精神）、spirits（烈酒，因蒸馏时升腾的"精气"得名）——都是那条古老隐喻的不同支流。"
        }
      ],
      "story_engine_tag": "HIDDEN_LINK",
      "narrative_type": "ACCRETION",
      "narrative_type_explanation": "呼吸的原始含义沉淀为底层，精神义、幽灵义、烈酒义逐层叠加，形成多义共存。"
    },
    "core_meaning": {
      "short_def": "spirit 源自拉丁 spirare（呼吸），经 spiritus 演变为"精神、灵魂、幽灵、烈酒"，串起气息与灵魂的古老隐喻。",
      "pos": "n."
    },
    "quiet_word_note": null
  },

  "evidence": {
    "evolution_snapshot": [
      {
        "language": "Latin",
        "form": "spirare",
        "meaning": "呼吸，吹气",
        "era": "~ 1st century BCE",
        "what_changed": "作为基本动词，描述生命体的气息动作。",
        "why": "呼吸是生命最直观的标志，是最早被命名的动作之一。"
      },
      {
        "language": "Latin",
        "form": "spiritus",
        "meaning": "呼吸；风；灵魂",
        "era": "~ 1st century CE",
        "what_changed": "产生名词形式，从具体呼吸引申为无形的"精神"和"生命之气"。",
        "why": "古代哲学将呼吸视为灵魂的载体，斯多葛派和基督教思想强化了这一隐喻。"
      },
      {
        "language": "Old French",
        "form": "espirit",
        "meaning": "精神，灵魂",
        "era": "~ 12th century",
        "what_changed": "拉丁 spiritus 进入古法语，词首添加元音 e-。",
        "why": "诺曼征服后，古法语大量借入英语。"
      },
      {
        "language": "Middle English",
        "form": "spirit",
        "meaning": "灵魂，精神",
        "era": "~ 13th century",
        "what_changed": "吸收法语 espirit，脱落首元音。",
        "why": "英语音系简化，本族词替换。"
      }
    ],
    "semantic_shifts": [
      {
        "from_meaning": "呼吸",
        "to_meaning": "灵魂",
        "mechanism": "METAPHOR",
        "why": "古人相信呼吸与灵魂一体，最后一息即灵魂离去，因此 spiritus 成为灵魂的代名词。",
        "era": "古典时期"
      },
      {
        "from_meaning": "灵魂",
        "to_meaning": "幽灵",
        "mechanism": "SPECIALIZATION",
        "why": "灵魂脱离肉体独立存在的意象，衍生出"鬼魂"的具体指称。",
        "era": "中世纪"
      },
      {
        "from_meaning": "灵魂",
        "to_meaning": "烈酒",
        "mechanism": "METAPHOR",
        "why": "蒸馏时酒精蒸汽升腾，古人视之为提取了物质的"精气"，故称烈酒为 spirits。",
        "era": "近代"
      }
    ],
    "morphology_insight": {
      "applies": false,
      "note": "spirit 是简单词，无内部词法结构可拆解，派生靠前缀（in-、ex-、re-）叠加。",
      "question": null,
      "breakdown": [],
      "revelation": null
    },
    "divergent_relatives": [
      {
        "language": "English",
        "word": "expire",
        "meaning": "到期；死亡；呼出",
        "relationship_type": "shared_root",
        "contrast": "expire 紧抓"呼气"的终结情景，从断气延伸到合同、证件的终止，与 spirit 的永恒精神形成对立。"
      },
      {
        "language": "English",
        "word": "inspire",
        "meaning": "启发；激励；吸入",
        "relationship_type": "shared_root",
        "contrast": "inspire 保留"吹入气息"的意象，转向"赋予灵感"，与 spirit 的静态名词性形成动作/状态的对比。"
      }
    ],
    "cultural_notes": [
      "古罗马斯多葛派认为 pneuma（精神之气）是宇宙的理性原则，拉丁 spiritus 继承此概念。",
      "基督教将 spiritus 作为"圣灵"的翻译，使该词染上神圣色彩。",
      "呼吸与灵魂的等同观念广泛存在于古希腊、印度等文化中，spirit 的语义演变反映了这种跨文明的原始思维。"
    ]
  },

  "data": {
    "local_chain": [
      {
        "node_id": "lat-spiritus",
        "language": "Latin",
        "lang_code": "lat",
        "time_period": "~ 1st century CE",
        "word_form": "spiritus",
        "meaning": "呼吸；风；灵魂",
        "derivation_type": "DERIVED",
        "source_confidence": "ATTESTED",
        "first_attested": "~ 1st century CE"
      },
      {
        "node_id": "fro-espirit",
        "language": "Old French",
        "lang_code": "fro",
        "time_period": "~ 12th century",
        "word_form": "espirit",
        "meaning": "精神，灵魂",
        "derivation_type": "BORROWED",
        "source_confidence": "ATTESTED",
        "first_attested": "~ 12th century"
      },
      {
        "node_id": "enm-spirit",
        "language": "Middle English",
        "lang_code": "enm",
        "time_period": "~ 13th century",
        "word_form": "spirit",
        "meaning": "灵魂，精神",
        "derivation_type": "BORROWED",
        "source_confidence": "ATTESTED",
        "first_attested": "~ 13th century"
      },
      {
        "node_id": "en-spirit",
        "language": "Modern English",
        "lang_code": "en",
        "time_period": "~ 16th century onward",
        "word_form": "spirit",
        "meaning": "精神；灵魂；幽灵；烈酒",
        "derivation_type": "INHERITED",
        "source_confidence": "ATTESTED",
        "first_attested": null
      }
    ],
    "sound_changes": [
      {
        "from_node": "fro-espirit",
        "to_node": "enm-spirit",
        "from_form": "espirit",
        "to_form": "spirit",
        "rule": "古法语词首 e- 在借入英语时脱落，简化为 spirit。",
        "linguistic_term": "Apheresis"
      }
    ],
    "all_cognates": [
      {
        "language": "Italian",
        "lang_code": "it",
        "word": "spirare",
        "meaning": "呼吸；吹；散发",
        "relationship_type": "COGNATE",
        "shared_root": "拉丁语 spirare"
      },
      {
        "language": "French",
        "lang_code": "fr",
        "word": "esprit",
        "meaning": "精神；机智",
        "relationship_type": "COGNATE",
        "shared_root": "拉丁语 spiritus"
      },
      {
        "language": "Spanish",
        "lang_code": "es",
        "word": "espíritu",
        "meaning": "精神；灵魂",
        "relationship_type": "COGNATE",
        "shared_root": "拉丁语 spiritus"
      }
    ],
    "word_family": [
      { "word": "spiritual", "pos": "adj.", "meaning": "精神的；宗教的" },
      { "word": "spirituality", "pos": "n.", "meaning": "灵性；精神性" },
      { "word": "spirited", "pos": "adj.", "meaning": "精神饱满的；勇猛的" },
      { "word": "spiritless", "pos": "adj.", "meaning": "无精打采的" },
      { "word": "spirits", "pos": "n.", "meaning": "烈酒；情绪" }
    ],
    "etymology_hypotheses": [
      {
        "hypothesis": "拟声起源说：spirare 可能源自模仿吹气或喘息的声音。",
        "support": "de Vaan 等学者指出缺乏可靠的印欧同源词，音义可能来自拟声。",
        "credibility": "MAINSTREAM"
      }
    ],
    "quality": {
      "overall_flag": "GOOD",
      "data_completeness": "FULL",
      "notes": "PIE 词源无普遍认可的构拟，根据主流观点设为 null。派生词的语义发展脉络清晰。"
    }
  }
}
```

### 关键对比：v5.3 → v6.1 的翻译动作

| 原 v5.3 位置 | 动作 | v6.1 位置 |
|---|---|---|
| `modern_forms[0]`（spirit, is_main_focus=true） | 提升为顶层主体 | `word` + `story` 焦点 |
| `modern_forms[1,2]`（inspire, expire） | 降为亲属词 | `divergent_relatives` + `word_family` |
| `modern_forms[3]`（意大利语 spirare） | 降为同源词 | `all_cognates` |
| `root` 对象 | 抽离为独立文件 + 词条只留引用 | `roots/*.json` + `roots[0]` |
| `full_evolution_chain`（9 步，含上游+分支） | 剪掉分支 + 上游归一化，只留 spirit 主线 | `data.local_chain`（4 步，从 spiritus 起） |

> 注意 `full_evolution_chain` → `local_chain` 的双重变化：v5.3 的 chain 有 9 步，因为混入了 inspirare/expirare/inspiren/expiren 四条分支 + Proto-Italic/Latin 上游；v6.1 剪掉分支后 spirit 主线剩 6 步，再归一化掉共享上游（Proto-Italic → Latin spirare 两步移入 root 文件的 shared_upstream），词条里只剩 4 步。**这是结构重组，不是内容重写**——每一步的事实都没变，只是不再把别的词的分支和共享上游塞进 spirit 的链里。
---

## 10. 示例：bank 同形异源（word_id 防碰撞 + 借词回流修正）

这是 v6 最关键的新能力——root-centric 无法表达的场景。两个 bank 共享拼写，来自不同词根，有完全不同的演化链。

**本版相对 draft 的关键修正**：bank_2（银行）不是意大利原生，而是**日耳曼借词回流**。路线是 PGmc `*bankiz`（长凳）→ 伦巴第语 → 意大利 banca → 法语 banque → 英语 bank。所以 bank_2 的 root 是日耳曼词根 `gem-pro-bankiz`，不是 draft 里的 `it-banca`。

### bank_1（河岸）— PGmc *bankô

```json
{
  "schema_version": "6.1",
  "word_id": "bank_1",
  "disambiguation": "河岸",
  "word": {
    "spelling": "bank",
    "variant_spellings": [],
    "pronunciation": { "ipa": "/bæŋk/", "uk_ipa": null, "us_ipa": null, "variants": [] },
    "pos": "n.",
    "gloss": "sloping land beside a river",
    "register": "common"
  },
  "roots": [
    { "root_id": "gem-pro-bankon", "role": "primary", "attach_node": "gem-pro-bankon" }
  ]
  /* story / evidence / data.local_chain 省略，聚焦 word_id + roots 的差异 */
}
```

### bank_2（银行）— 日耳曼借词回流（修正后）

```json
{
  "schema_version": "6.1",
  "word_id": "bank_2",
  "disambiguation": "银行",
  "word": {
    "spelling": "bank",
    "variant_spellings": [],
    "pronunciation": { "ipa": "/bæŋk/", "uk_ipa": null, "us_ipa": null, "variants": [] },
    "pos": "n.",
    "gloss": "financial institution",
    "register": "common"
  },
  "roots": [
    { "root_id": "gem-pro-bankiz", "role": "primary", "attach_node": "gem-pro-bankiz" }
  ]
  /* story / evidence / data.local_chain 省略 */
}
```

### 两个 root 文件（关键观察）

```jsonc
// roots/gem-pro-bankon.json（河岸）
{
  "root_id": "gem-pro-bankon",
  "root_form": "*bankô",
  "root_gloss": "ridge, bank, hill",
  "root_language": "Proto-Germanic",
  "root_language_code": "gem-pro",
  "root_pie": "*bʰeg-",
  "root_pie_gloss": "to bend, curve",
  "shared_upstream": [
    { "node_id": "pie-bheg", "word_form": "*bʰeg-", "meaning": "弯曲", "derivation_type": "ORIGIN", "source_confidence": "RECONSTRUCTED" },
    { "node_id": "gem-pro-bankon", "word_form": "*bankô", "meaning": "斜坡，堤岸", "derivation_type": "INHERITED", "source_confidence": "RECONSTRUCTED" }
  ]
}

// roots/gem-pro-bankiz.json（银行，长凳）
{
  "root_id": "gem-pro-bankiz",
  "root_form": "*bankiz",
  "root_gloss": "bench, shelf",
  "root_language": "Proto-Germanic",
  "root_language_code": "gem-pro",
  "root_pie": "*bʰeg-",
  "root_pie_gloss": "to bend, curve",
  "shared_upstream": [
    { "node_id": "pie-bheg", "word_form": "*bʰeg-", "meaning": "弯曲", "derivation_type": "ORIGIN", "source_confidence": "RECONSTRUCTED" },
    { "node_id": "gem-pro-bankiz", "word_form": "*bankiz", "meaning": "长凳，架子", "derivation_type": "INHERITED", "source_confidence": "RECONSTRUCTED" }
  ]
}
```

### 关键观察

1. **bank_1 和 bank_2 是两个独立 entry**，各自有完整的 story、演化链、同源词族。
2. **它们共享同一个更早的 PIE 祖先 `*bʰeg-`（弯曲）**：河岸是"弯曲的斜坡"，长凳是"弯曲的木头"。但这是**往深处追的重构**，可靠性中等。
3. **重逢锚点在日耳曼层，不在 PIE 层**：两个 bank 都在日耳曼层有 `*bank-` 形态的同源词（一个堤岸、一个长凳）。这个日耳曼层重逢**可靠且更精彩**——尤其银行义 bank 是"同一个日耳曼词根绕道意大利（banca 长凳）再回到英语（bank）"，本身就是一条漂亮的"借词回流"弧线。
4. **PIE `*bʰeg-` 降级处理**：在 story 里标 Layer 3 低置信度（`source_confidence: "RECONSTRUCTED"` + LOW flag），不拿它当 HIDDEN_LINK 高潮。HIDDEN_LINK 的高潮锚点放在日耳曼层 `*bank-` 的重逢。
5. **`disambiguation` 字段**让用户搜索 "bank" 时看到两个清晰区分的条目，而不是一个混在一起的大杂烩。

> **Claude 的洞察**（已采纳）：draft 把 bank_2 写成 `it-banca` 暗示"意大利原生 vs 日耳曼"两条独立路径，但真相是"同一个日耳曼词根，一支直接进英语（河岸）、一支绕道意大利再回来（银行）"。这个"绕道回流"比"两条独立路径"更精彩，也更准确。修正后 bank_2 的 root 从 `it-banca` 改为 `gem-pro-bankiz`。
---

## 11. Validator 硬规则（新增，归一化的护栏）

归一化如果只靠 prompt 约定，下一批生成一定会漂回去——LLM 会"顺手"把 spirare、PIE 又塞进 local_chain。必须写进 `schema_v6.py` 当硬校验，生成时直接报错。

### 硬规则（schema_v6.py 必须实现）

1. **node_id 不重复**：`data.local_chain[].node_id` 不得等于任何被引用 root 的 `shared_upstream[].node_id`。违者 ERROR。
   - 例：spirit_1 引用了 `lat-spirare`，则 local_chain 里不得出现 `node_id: "lat-spirare"` 或 `"itc-pro-speizao"`（这俩在 shared_upstream 里）。
2. **挂靠点存在**：`roots[].attach_node` 必须等于对应 root 文件 `shared_upstream` 里某个 `node_id`（通常是最后一项 = 词根本体）。违者 ERROR。
3. **local_chain 首步衔接**：`local_chain[0]` 的 `derivation_type` 必须是 `DERIVED` / `BORROWED` 等（不能是 `ORIGIN`，ORIGIN 只出现在 shared_upstream 首步）。违者 WARNING。
4. **node_id 命名一致**：`local_chain[].node_id` 必须匹配 `{lang_code}-{word_form}` 的约定（允许连字符内变体）。违者 WARNING。
5. **root 引用完整性**：`roots[].root_id` 必须对应 `roots/{root_id}.json` 存在。违者 ERROR（防止生成时引用不存在的 root 文件）。

### 为什么这些规则必须硬编码

- 规则 1 是**本次讨论最大的收获之一**：它把"共享链归一化"从"约定"变成"约束"。没有它，LLM 生成 inspire_1 时会因为上下文里只有 inspire 的词义而"顺手"补上 spirare、PIE 上游，归一化形同虚设。
- 规则 2/3 保证 local_chain 和 shared_upstream 的边界清晰：上游在 root 文件，自家线在 word 文件，中间用 attach_node 焊接。
- 规则 4/5 是数据卫生：node_id 约定统一，引用不悬空。

---

## 12. 下游影响清单（改动范围）

schema 改动会波及五层，需要按顺序更新：

| 层 | 文件 | 改动 | 优先级 |
|---|---|---|---|
| **1. prompt** | `spec/story-engine-prompt-v5.3.md` → v6.1 | 主键 `root_id`→`word_id`；`root`→`roots`（引用）；`modern_forms`→`word`；`full_evolution_chain`→`local_chain`；`divergent_descendants`→`divergent_relatives`；删 `target_language`；§0 Root Triage 改为 Word Triage + root 文件生成流程 | P0 先改 |
| **2. schema 定义** | `spec/schema_v5.py` → `schema_v6.py` | 顶层字段校验重写；§11 五条硬规则落地；`REQUIRED_TOP/ROOT/FORM` 常量更新 | P0 |
| **3. generator** | `src/webapp/server.py` + 反向索引脚本 | 生成后聚合 `index/root_index.json` + `manifest.json`；root 文件存在性检查；三目录写入 | P1 |
| **4. display** | `src/display/index.html` + `build_manifest.py` | 词卡主键、根标签→Nexus 抽屉（读 root_index）、展示层 JOIN（word + root） | P1 |
| **5. evaluation** | ground truth 文件 | 按现代词编写 ground truth（`word.spelling` + `roots[].root_id`） | P2 |

### 改动顺序建议

1. 先定 schema（本稿已定 → `schema_v6.py`）
2. 再改 prompt（生成层，产出符合 v6.1 的 JSON + root 文件）
3. 然后反向索引脚本（机械操作，零 LLM 成本）
4. 最后 display（消费层，读 word-centric 数据 + 根标签抽屉 + JOIN）

> **注意**：这四层不要并行改。schema 定稿前改 prompt 会白做；prompt 没改好就改 display 会读不到新字段；generator 的三目录写入逻辑要先于 display 的 JOIN 完成。

---

## 13. 决策点最终结论（收束）

| # | 决策点 | 最终结论 | 理由 |
|---|---|---|---|
| 1 | word_id 编号 | ✅ 总是带序号（`spirit_1`） | 主键永不变，防未来新增同形异源时击穿引用 |
| 2 | `role` 字段 | ✅ 显式写 `role`（`primary`/`secondary`） | 数组顺序是脆弱契约，序列化/重排会静默改变语义 |
| 3 | `divergent_descendants` 改名 | ✅ 改为 `divergent_relatives` | 精确（不是"后代"是"亲属"）+ 保留"分叉"意味 + 现在改最便宜 |
| 4 | bank 的隐藏关联 | ✅ 用 HIDDEN_LINK，锚点下移到日耳曼层 `*bank-` | 日耳曼层可靠且更精彩（借词回流）；PIE `*bʰeg-` 降 Layer 3 标 LOW |
| 5 | `target_language` 去留 | ✅ 删 | 它是 chain 内多语言分支标签，word-centric 下 chain 单线化，功能被结构消除（见下） |
| 6 | root 内联 vs 独立文件 | ✅ 方案 B：root 独立成 `roots/*.json` | 真正归一化，共享上游只存一份（A 方案本质是软化上次决议） |

### 决策点 5 的完整依据（删 target_language）

`target_language` 在 v5.3 里的定义（`story-engine-prompt-v5.3.md` 第 472 行）：

> *"ISO 639-1 code if this step belongs to a specific modern language's evolutionary line, or null for ancestral steps"*

它是 **root-centric 时代"chain 内多语言分支"的标签**——因为 v5.3 一个 root 会演化出 spirit(英)、esprit(法)、espíritu(西) 多条线，`target_language` 用来区分"这一步属于哪条现代语言线"。

**在 word-centric 的 v6.1 下，这个功能被结构本身消除**：每个 entry 只有一个现代词，chain 是单线的，不再有多语言分支需要区分。

至于 Phase N（目标语言扩展，查中文词/日语词）：那时需要的是**顶层 `word` 对象加单一 `language` 字段**（标记"这个词是中文词还是英语词"），不是 chain 每步的 `target_language`（语义是"这一步属于哪条现代语言线"）。两者不是一回事，所以删掉 `target_language` 不会堵死 Phase N 的路。

---

## 附：本草案文件结构

v6.1 分 8 段写（`_v6.1_parts/part1~8.md`），合并为 `spec/schema-v6.1.md` 后删除临时文件。
