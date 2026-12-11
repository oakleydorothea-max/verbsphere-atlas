# VerbSphere JSON Schema v0.3
# 研究文形态（generation layer 输出格式）

> 取代：`schema-v6.2.md` 的「词传记」形态（v6.2 是 story.narrative.cards；v0.3 是研究文形态，同一思想不同骨架）
> 配套：`STRUCTURE-CONTRACT-v0.3.md`、`GENERATION-PROMPT-v0.3.md`
> 核心：**JSON 是唯一真相**；散文块 + 结构化块一体；文章由渲染器从此 JSON 确定性渲染。

---

## 0. 设计原则

1. 一个 JSON 同时承载 **散文块**（Diachronica 腔文字，保住文采）与 **结构化块**（节点/边/阶段/假设，保住格式与可计算性）。
2. 结构化块是 ground truth；散文块是它的解说，两者必须一致（prompt 强制）。
3. 支持分批生成：字段按 `STRUCTURE-CONTRACT §5` 顺序填充，先冻结的字段后步不得改。
4. 支持确定性渲染：`graph` / `metrics` **不在 JSON 里**，由渲染器/脚本从 `network.edges` 派生。

## 1. 顶层字段

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `$meta` | object | 是 | 词条元信息 |
| `abstract` | string | 是 | 摘要散文（最后生成，渲染置顶） |
| `object_of_reconstruction` | object | 是 | §1 |
| `evidence_scope_certainty` | object | 是 | §2 |
| `reconstruction` | object | 是 | §3–8（root + chain） |
| `cross_disciplinary` | object | 是 | §5（可为 present:false） |
| `borrowing_transmission` | object | 是 | §7（可为 present:false） |
| `phonology_orthography` | object | 是 | §10（可为 present:false） |
| `semantic_trajectory` | object | 是 | §9（可为 present:false） |
| `network` | object | 是 | §11（地图本体） |
| `collateral_family` | object | 是 | §12（可为 present:false） |
| `hypotheses` | array | 是 | §13（任意条数，0 条合法） |
| `rejected_hypotheses` | array | 是 | §13a（被否假设 + 为何被否） |
| `conclusion` | string | 是 | §14 |

## 2. 字段详解

### `$meta`
```json
{ "schema_version": "0.3", "word": "actually", "pos": "adverb", "language": "English", "generated_at": "2026-08-26T00:00:00Z", "mode": "one-shot" }
```
- `mode`：`one-shot` 或 `batch`。
- `sense_id` / `parent_word`（**预留占位，MVP 期不填**）：同形异源拆分后，每个义项 sense 一份 JSON 时，用来关联「义项 → 父词」。单位映射（一个词嵌套多义项 vs 每义项一个文件）待定（见 §9.5 母问题裁定 + TODO P0 的 E 占位），先锁字段名，不锁结构。

### `object_of_reconstruction`（§1）
```json
{ "functions": ["actuality", "counterexpectation", "correction", "..."], "prose": "..." }
```
- `functions`：该词可区分的核心功能/义项清单（对应 sample §1 的 1–7 条）。

### `evidence_scope_certainty`（§2）
```json
{ "prose": "...", "backbone_summary": "PIE *h₂eǵ- → Latin agere → actus → actualis → French/Anglo-French actuel → English actual + -ly" }
```
- `backbone_summary`：直接主干链一句话（可选，用于摘要/展示）。

### `reconstruction`（§3–8）
```json
{
  "root": { "present": true, "form": "*h₂eǵ-", "gloss": "drive, lead, set in motion",
            "ancestor_of": "Latin agere",
            "falsification": "If a cognate set were found in which the reflex of the initial laryngeal is consistently labial, the *h₂ reconstruction would not hold.",
            "prose": "..." },
  "chain": [
    { "stage": 1, "form": "Latin agō, agere", "gloss": "drive, conduct, perform, do",
      "from": "*h₂eǵ-", "to": "actus", "mechanism": "inheritance + semantic broadening",
      "prose": "..." }
  ]
}
```
- `root.present:false` 当无祖语词根（现代新造词）。
- `chain` 是有序数组，从最早到现代；`mechanism` 必须命名（音律/类型学趋势）。
- `chain[].from` 必填非空：指向该阶段形式的来源形式/语言。若来源确实不可构拟（通常是首阶段），写明确的「不确定」表述（如 `uncertain origin`、`Pre-Greek or uncertain origin`），禁止留空字符串——空串无法区分「诚实的不确定」与「漏填」。
- **`root.falsification`（`present:true` 时必填）**：该根的**可证伪条件**——「什么证据出现，这个根就不成立」。
  - **为什么主干根也要发卡**：文章最承重的一句断言就是「这个词的根是 X」，而历史重构没有终审法官。给根配一句证伪条件，等于把「根」从**信念**变成**赌注**——可被检验、可被推翻，与可选假设同等待遇，不再免检。
  - **与 §13 同构**：`hypotheses[].falsified_by`（🟡 条件写了、未踩中）与 `rejected_hypotheses[].reason_rejected`（🔴 条件已被踩中）是同一机制挂在可选假设上；`root.falsification` 是同一机制挂在**主干根**上。三者是「一张卡」的三种落位。
  - **只写条件，不写状态（归属层裁定，2026-10-03）**：本字段是**生成层**的活——条件本身，跟 `root` 一起冻结。该条件**有没有被踩中**，是**评估层 / validator** 的活，**不写进本 JSON**（同铁律「置信度由评估层算，模型绝不自己报」）。
  - **反表演禁令（防 Goodhart）**：禁止写永不触发的软话（如「若有新证据，则需重新审视此根」）。条件必须具体到**证据类型 + 来源 + 形态**。写不出具体条件的，说明这个「根」还不配叫根。

### `cross_disciplinary`（§5，条件）
```json
{ "present": true,
  "stations": [ { "language": "Greek", "term": "ἐνέργεια", "gloss": "activity, actuality", "event": "…" } ],
  "blocks": [ { "title": "The Greek–Latin philosophical interface", "prose": "..." } ] }
```
- `present:false` 时给 `reason`；`reason` 必须是**带范围的阴性结论**（点名排除了哪些传统、若发生过该语言里会是什么形态）——2026-10-30 A1。
- 🆕 `stations`（2026-10-30 新增，v0.5-gaps 起 `present:true` 时**必填、不可空**）：
  每一项 = 一个中转站，四个字段全必填 —— `language`（语言/传统）· `term`（该语言的实际词形，
  转写；必要时给原文）· `gloss`（该站的含义）· `event`（在那儿发生了什么：仿译/借入/收窄/术语化/再拉丁化）。
  **没有词形的站 = 没找到的站**，应写进 prose 当空白，不得进 `stations`。
  validator 对「缺 stations / 缺字段」报 **error**（C1 硬断言）。

### `borrowing_transmission`（§7，条件）
```json
{ "present": true, "prose": "..." }
```

### `phonology_orthography`（§10，条件）
```json
{ "present": true, "prose": "..." }
```

### `semantic_trajectory`（§9，条件）
```json
{
  "present": true,
  "stages": [ { "id": "S1", "label": "in act, in operation", "node_id": "N15", "prose": "..." } ],
  "sentence_function": { "status": "write", "prose": "..." }
}
```
- `stages[].node_id`（v0.3 新增，必填）：该阶段对应的 `network.nodes[]` 节点 id。轨迹与网络必须**一一对应**（双射）——每个 stage 指向一个节点、每个语义节点被一个 stage 指向。这是 E2「轨迹↔网络对应」的显式落地（v0.3 初版靠节点 `type` 名对齐，但 type 词汇不稳定：`semantic stage` / `semantic_stage` / `lexeme` / `conceptual_system` 四种写法并存，无法可靠计数，故改用 node_id 显式引用）。
- `sentence_function.status`：`write` / `na` / `weakened`（见 contract §4 三态）。
  - `na` 时给 `reason`（一行理由）；`weakened` 时散文减半。

### `network`（§11，地图本体，步1 冻结）
```json
{
  "nodes": [
    { "id": "N1", "label": "PIE *h₂eǵ-", "type": "reconstructed root",
      "definition": "drive, lead, set in motion" }
  ],
  "edge_types_used": ["G", "M", "B", "C", "R", "S", "P"],
  "edges": [
    { "id": "E1", "source": "N1", "target": "N4", "type": "G",
      "mechanism": "regular sound-change descent",
      "interpretation": "Latin inherited the PIE root by regular descent" }
  ],
  "proposed_new_edge_types": []
}
```
- `nodes[].type` 建议值：`reconstructed root` / `cognate` / `inherited verb` / `derivative` / `conceptual node` / `borrowing` / `semantic node` / `pragmatic node` / `discourse node` / `phonological node`（非封闭，允许说明性类型）。
- `edges[].type`：单类型或复合（`C/R`）；**无数字权重，也无置信度字段**（置信度由评估层算）。
- `edges[].id`：全局稳定边 id（`E1`、`E2`…），跨生成运行、跨渲染稳定；节点 id 与边 id 都可被 `hypotheses[].derivation_from_network` 引用。
- `edges[].mechanism`（新增，必填，与 `chain[].mechanism` 同源）：命名这条变化**借由什么机制/过程发生**。音变必须命名音律或音变过程（如 *yod coalescence*、*palatalization*、*Verner's law*）；语义演变必须命名类型学趋势或机制（如 *pragmaticalization*、*semantic broadening*、*calquing*、*analogical reinforcement*）。禁止空短语（"the sound changed"、"the meaning changed"）。
- `edges[].interpretation`（保留，语义收紧）：这条边在词源叙事中的**关系解读**——用一句人话说明 source 与 target 之间是 type 所标的那类关系、具体讲了什么（如 "Latin inherited the PIE root by regular descent"，或 "a calque loaded Greek *energeia* onto Latin *actus*"）。它是 mechanism 的叙事展开，不引入 mechanism 未提的新过程。
- **区分尺**：interpretation 回答 **"what is this edge"**（关系定性，名词性判断）；mechanism 回答 **"how did it happen"**（过程机制，可被文献指认的名词）。当 type 本身已完整命名机制时（如 P 边 = "yod coalescence"），mechanism 可与之等价；interpretation 仍需独立写出关系叙述。

### `collateral_family`（§12，条件）
```json
{ "present": true, "members": ["act", "action", "active", "..."], "prose": "..." }
```

### `hypotheses`（§13，必选，任意条数，0 条合法）
```json
[
  { "id": "H1", "title": "Negative/interrogative clauses were privileged bridging contexts",
    "prose": "...", "prediction": "...", "falsified_by": "...",
    "derivation_from_network": ["N2", "E3"] }
]
```
- `derivation_from_network`：类型 = `array<string>`（id 列表）。元素可为**节点 id**（如 `"N2"`）或**边 id**（如 `"E3"`），标识该假设赖以推出的网络骨架。渲染器/脚本校验每个 id 均存在于 `network.nodes` 或 `network.edges`。
- **数量不设下限**：0 条假设合法——没有可证伪假设的词，`hypotheses` 就是空数组；不要为凑数编假设。

### `rejected_hypotheses`（§13a，必选）
```json
[
  { "statement": "A folk-etymological derivation from act 'to do', appealing to surface form",
    "reason_rejected": "..." }
]
```
- `statement`：被否假设本身的陈述（主流、少数派、民间词源等，凡是被拒绝的都要列出）。
- `reason_rejected`：该假设的 **falsification 条件已被证据满足** 的陈述——即它的 `falsified_by`（可证伪条件）已经触发、故它被否。语义与 §13 开放假设的 `falsified_by` **同构**：一条「已被满足的 falsification」。禁止无证据否定（"学界不接受""直觉不对"）。

### `conclusion`（§14）
```json
"..."
```

## 3. 参考 JSON 骨架（actually 示例，词无关）

```json
{
  "$meta": { "schema_version": "0.3", "word": "actually", "pos": "adverb",
             "language": "English", "generated_at": "…", "mode": "one-shot" },
  "abstract": "…prose…",
  "object_of_reconstruction": { "functions": ["…"], "prose": "…" },
  "evidence_scope_certainty": { "prose": "…", "backbone_summary": "…" },
  "reconstruction": {
    "root": { "present": true, "form": "*h₂eǵ-", "gloss": "…", "ancestor_of": "…",
              "falsification": "…the evidence that would refute this root…", "prose": "…" },
    "chain": [ { "stage": 1, "form": "…", "gloss": "…", "from": "…", "to": "…",
                 "mechanism": "…", "prose": "…" } ]
  },
  "cross_disciplinary": { "present": true, "blocks": [ { "title": "…", "prose": "…" } ] },
  "borrowing_transmission": { "present": true, "prose": "…" },
  "phonology_orthography": { "present": true, "prose": "…" },
  "semantic_trajectory": {
    "present": true,
    "stages": [ { "id": "S1", "label": "…", "node_id": "N15", "prose": "…" } ],
    "sentence_function": { "status": "write", "prose": "…" }
  },
  "network": {
    "nodes": [ { "id": "N1", "label": "…", "type": "…", "definition": "…" } ],
    "edge_types_used": ["G", "M", "B", "C", "R", "S", "P"],
    "edges": [ { "id": "E1", "source": "…", "target": "…", "type": "…",
                 "mechanism": "…", "interpretation": "…" } ],
    "proposed_new_edge_types": []
  },
  "collateral_family": { "present": true, "members": ["…"], "prose": "…" },
  "hypotheses": [ { "id": "H1", "title": "…", "prose": "…",
                    "prediction": "…", "falsified_by": "…",
                    "derivation_from_network": ["…", "…"] } ],
  "rejected_hypotheses": [ { "statement": "…", "reason_rejected": "…" } ],
  "conclusion": "…"
}
```

## 4. 渲染映射（JSON → 文章，确定性）

| 文章节 | JSON 来源 | 渲染方式 |
|---|---|---|
| Abstract | `abstract` | 置顶，纯文本 |
| §1 | `object_of_reconstruction` | functions 渲染成列表 + prose |
| §2 | `evidence_scope_certainty` | prose + backbone 公式 |
| §3 | `reconstruction.root` | form/gloss 渲染 + prose + **Falsified-by（`root.falsification`）** |
| §4–8 | `reconstruction.chain` | 链步渲染 + prose |
| §5 / §7 / §10 / §12 | 各条件对象 | present:false 则整节省略 |
| §9 | `semantic_trajectory` | stages 渲染成小节 + sentence_function；stage 用 `node_id` 关联到 §11.1 节点表 |
| §11.1 | `network.nodes` | 渲染成节点表 |
| §11.2 | `network.edge_types_used` | 渲染成边类型定义 |
| §11.3 | `network.edges` | 渲染成边表（无数字权重列） |
| §11.4 | `network.edges` → 图 | **渲染器画** |
| §11.5 | `network.edges` → 度量 | **脚本算** |
| §13 | `hypotheses` | 每条渲染成 Hypothesis + Prediction + Falsified-by + Derivation-from-network |
| §13a | `rejected_hypotheses` | 每条渲染成 Rejected + Reason-rejected |
| §14 | `conclusion` | 纯文本 |
