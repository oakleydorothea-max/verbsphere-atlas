# VerbSphere Structure Contract v0.3
# 结构契约 — 研究文骨架（generation layer）

> 状态：v0.3
> 取代：`ARTICLE-REQUIREMENTS-v0.1.md` / `ARTICLE-PROMPT-v0.1.md`（v0.1 的「三层置信度散文」方案已废弃，它与「置信度由评估层算」铁律冲突）
> 配套：`GENERATION-PROMPT-v0.3.md`（prompt）、`SCHEMA-v0.3.md`（JSON）
> 铁律回顾：**置信度由评估层从证据算，模型绝不自己报；没有可证伪条件的假设是感觉。**
> 与 v6.2 的关系：v6.2 是「词传记」形态（story.narrative.cards）；v0.3 是「研究文」形态，同一套「JSON=真相 + 散文块/结构化块」思想，但骨架不同。

---

## 0. 本契约解决什么

一套 prompt 要能生产 8 个词（乃至所有词）的研究文，且格式、水平、深度与 sample（`lexi-article-1.md`，actually 研究文）对齐，就必须先有一份「文章骨架」：哪些节、每节必选/可选、触发条件、生成顺序、冻结点。

本契约 = 那张骨架。文章（渲染产物）和 JSON（唯一真相）都从它派生。

## 1. 文章骨架（section 总表）

| 节 | 标题（英文） | 性质 | 触发条件 | JSON 位置 | 批次步 | 冻结 |
|---|---|---|---|---|---|---|
| — | Abstract | 必选 | 无 | `abstract` | 步6（最后生成，渲染置顶） | 是 |
| §1 | The object of reconstruction | 必选 | 无 | `object_of_reconstruction` | 步2 | 是 |
| §2 | Evidence, scope, and degrees of certainty | 必选 | 无 | `evidence_scope_certainty` | 步2 | 是 |
| §3 | Earliest reconstructible ancestor | 条件 | 词有早于首证的祖语词根（多数词有；纯现代新造词可并入链叙述） | `reconstruction.root`（含 `falsification` 证伪条件） | 步2 | 是 |
| §4–8 | Derivational & transmission chain | 必选 | 无（内部子节是条件） | `reconstruction.chain` | 步2 | 是 |
| §4–8a | Borrowing & transmission | 条件 | 词跨了语言边界 | `borrowing_transmission` | 步4 | 是 |
| §4–8b | Conceptual / cross-disciplinary interface | 条件 | 词穿过专门知识域（哲学/神学/法律/科学等） | `cross_disciplinary` | 步4 | 是 |
| §9 | Semantic trajectory | 条件 | 多阶段意义发展；稳定词单阶段简述 | `semantic_trajectory.stages`（每 stage 带 `node_id` 指向 §11.1 节点，轨迹↔网络双射） | 步3 | 是 |
| §9.x | Sentence-level function (presence vs absence) | 条件·三态 | 见 §4 三态规则 | `semantic_trajectory.sentence_function` | 步3 | 是 |
| §10 | Phonological & orthographic development | 条件 | 有值得记的音/形变 | `phonology_orthography` | 步4 | 是 |
| §11 | Formal network model | 必选 | 无（地图本体） | `network` | 步1（冻结） | 是 |
| §11.1 | Node inventory | 必选 | 无 | `network.nodes` | 步1 | 是 |
| §11.2 | Edge types used | 必选 | 无（从固定核心集选） | `network.edge_types_used` | 步1 | 是 |
| §11.3 | Edge list | 必选 | 无 | `network.edges` | 步1 | 是 |
| §11.4 | Graph | 必选 | 无 | **（渲染器从边表画，模型不写）** | — | — |
| §11.5 | Centrality & path metrics | 必选 | 无 | **（脚本从边表算，模型不写）** | — | — |
| §12 | Collateral members of the wider family | 条件 | 有丰富的同源/派生家族 | `collateral_family` | 步4 | 是 |
| §13 | Explicitly marked hypotheses | 必选 | 无（任意条数可证伪，0 条合法） | `hypotheses` | 步5 | 是 |
| §13a | Rejected hypotheses | 必选 | 无（被否假设 + 为何被否） | `rejected_hypotheses` | 步5 | 是 |
| §14 | Conclusion | 必选 | 无 | `conclusion` | 步6 | 是 |

> **无 density report 字段**：v0.3 曾设 `density_report`（模型对 E1–E8 的自审元数据），现已删除——它诱导模型「为达标而表演自审」，是 Goodhart 效应的来源之一。深度由验证层从结构化块自动统计，不靠模型自述。

> **主干根的证伪条件 `root.falsification`（2026-10-03 定）**：文章最承重的一句断言是「这个词的根是 X」，而历史重构没有终审法官。故给 `reconstruction.root` 配一句可证伪条件（「什么证据出现，这个根就不成立」），让主干从**信念**变成**赌注**。
>
> **拆两半、两层各管一半**：
> - **生成层**（本契约）：写**条件本身**，与 `root` 同时在**步2冻结**，渲染进 §3。
> - **评估层 / validator**（后置）：写**该条件有没有被踩中**（状态）。**状态不进本 JSON。**
>
> 理由：**条件必须在「去找证据之前」写下来才算赌注**；让评估层事后补 = 打哪指哪，会写成一条永远不倒的条件。此拆分与「评估层后置」兼容——现在先跑生成层那一半，状态那半等评估层做出来再接，不新增机制。
>
> 与 §13/§13a 同构：`falsified_by`（🟡 条件写了、未踩中）= `reason_rejected`（🔴 条件已被踩中）= `root.falsification`（主干根的条件）。三者是同一张卡的三种落位。

## 2. 固定核心边类型（generation 层只用这些）

| 类型 | 全称 | 含义 | 方向 |
|---|---|---|---|
| **G** | Genetic inheritance | 语音规则遗传（PIE → Latin） | 祖 → 后 |
| **M** | Morphological derivation | 加缀/复合构词（actu- + -alis → actualis；用词干，不用词目形） | 基 → 派生 |
| **B** | Borrowing / lexical transmission | 跨语言借用（Latin → French → English） | 源 → 借 |
| **C** | Conceptual translation (calque) | 概念跨知识域译入既有词（Greek energeia → Latin actus） | 概念源 → 载体 |
| **R** | Semantic reinforcement | 他语言平行形式为独立派生提供语义模型（Latin actualiter → English actually） | 模型 → 被强化 |
| **S** | Semantic-pragmatic change | 语言内语义/语用演变（in fact → counterexpectation） | 旧义 → 新义 |
| **P** | Phonological / orthographic development | 音变/形变（yod coalescence） | 旧形 → 新形 |

规则：
- 边类型是**固定核心集**，模型不逐词发明——否则 8 张图用 8 套图例，无法横向比较。
- 允许**复合标签**（如 `C/R`、`C/M`），用于证据不足以区分单一类型时；把「分不清」诚实编码。
- 模型遇到核心集确实覆盖不了的，填入 `network.proposed_new_edge_types`（escape hatch），人审后决定是否升级进核心。8 词测试预期用不到。
- 注意：sample 正文写「Five principal edge types」却列了六种，是展示层笔误；本契约明确核心集为 **7 种**（G/M/B/C/R/S/P）。

**渲染层义务（2026-09-04 沉淀，LESSONS 见 actually 修订）**：渲染器在 §11.2 输出 `edge_types_used` 时，**必须同时输出全称定义表**（type → 全称 → 含义），不能只输出缩写。只列缩写会产生「某类型（如 R）没定义」的表象——实际是渲染层缺定义文字，不是 JSON 层用了未定义类型。判断一个边类型是否「合法」，查本表，不查渲染产物。

### 每条边的字段（与 SCHEMA / prompt 逐字一致）

每条边必带字段：`id`（全局稳定 id，`E1`/`E2`…）、`source`、`target`、`type`、`mechanism`、`interpretation`。

- **`mechanism`**（必填，与 `reconstruction.chain[].mechanism` 同源）：命名这条变化**借由什么机制/过程发生**。音变必须命名音律或音变过程（如 *yod coalescence*、*palatalization*、*Verner's law*）；语义演变必须命名类型学趋势或机制（如 *pragmaticalization*、*semantic broadening*、*calquing*、*analogical reinforcement*）。禁止空短语（"the sound changed"、"the meaning changed"）。
- **`interpretation`**（必填，语义收紧）：这条边在词源叙事中的**关系解读**——用一句人话说明 source 与 target 之间是 type 所标的那类关系、具体讲了什么（如 "Latin inherited the PIE root by regular descent"）。它是 mechanism 的叙事展开，不引入 mechanism 未提的新过程。
- **区分尺**：interpretation 回答 **"what is this edge"**（关系定性，名词性判断）；mechanism 回答 **"how did it happen"**（过程机制，可被文献指认的名词）。当 type 本身已完整命名机制时，mechanism 可与之等价；interpretation 仍需独立写出关系叙述。
- `edges[].id` 可被 `hypotheses[].derivation_from_network` 引用（节点 id 与边 id 混用）。

## 3. 置信度由评估层算（generation 层不报）

生成层**不写任何置信度**——不写 0–1 小数权重，也不写 `ESTABLISHED` / `HYPOTHESIZED` / `CONJECTURE` 档位。这是铁律 2「置信度靠构造，不靠问」的落地：生成层只负责提出「需要评估什么」（候选形式、节点、边、机制、假设、缺口），置信度由评估层从证据结构算出来（见 `DIRECTION-v1.1.md` §8 五轴）。

v0.3 曾让生成层自报三档 `certainty_band`，这是架构漂移——把评估层的职责塞回了生成层，导致「ESTABLISHED 里出现问号」这类自相矛盾。现已删除该字段。

## 4. 条件段三态（针对 §9.x 有/无词功能段）

模型先跑触发测试：「把此词从句中拿掉，改变的是**话语功能**，还是仅去掉一个**指称/谓词**？」

| 态 | 判据 | 处理 |
|---|---|---|
| **write** | 改变话语功能（副词/话语标记/情态/连词/焦点小品词） | 必写，用 minimal pair 讲贡献 |
| **na** | 仅去掉指称/谓词（具体名词/实义动词/性质形容词） | 标 N/A + 一行理由，跳过 |
| **weakened** | 灰色（抽象名词/系动词等） | 弱化版：改讲语义角色，篇幅减半 |

规则是「**测试 + 规则**」，不是「adverb 就写、noun 就不写」的查表。查表是结论，测试是方法（LESSONS #7：prompt 写规则不写结论）。

## 5. 批次生成顺序（freeze + inject）

| 步 | 生成内容 | 依赖 | 冻结后注入到 |
|---|---|---|---|
| 步1 | 网络：节点表 + 边类型 + 边表 | 无 | 步2–5（作为 ground truth） |
| 步2 | 框架+链散文：§1/§2/§3 + §4–8 链叙述 | 步1 | 步3–6 |
| 步3 | 语义：§9 各阶段 + §9.x 有/无词功能段 | 步1+2 | 步4–6 |
| 步4 | 条件段：§5 跨学科 / §7 借词 / §10 音形 / §12 家族 | 步1+2 | 步5–6 |
| 步5 | 假设：§13（从冻结网络+证据反推）+ §13a 被否假设 | 步1–4 | 步6 |
| 步6 | 收尾：§14 结论 + Abstract | 步1–5 | — |
| 计算 | §11.4 图 / §11.5 度量 | 步1 | 渲染/脚本，模型不写 |

**冻结注入机制**：步1 产出的节点/边清单，在步2–6 里作为已冻结 ground truth 注入，明确禁止后续步骤改动（复用 v6.2 的「ground truth authority」思想）。这样分批生成不会漂移。

## 6. 一次性 vs 分批（实验设计）

用**同一份 GENERATION-PROMPT-v0.3** 做两版实验：
- **一次性**：一次产出完整 JSON。
- **分批**：按 §5 顺序分步产出，冻结前步注入。

比四项：格式符合率、深度、成本、漂移率。**赌分批赢，先实验后下结论。**

## 7. 篇幅

- **不设字数硬指标。** 深度由穷尽性（E1–E7）驱动，长度随深度自然浮动——该短就短，该长就长。
- 散文为 Diachronica 资深词源学家笔调；结构化表（节点表/边表）是脚手架，不是深度的替代品。
- **禁止为凑字数注水**：不 pad 散文，也不充填结构化表。一个维度的深度不够，是去深挖那个维度，不是给别处加字数。v0.3 曾设「渲染后 ≥3000 词」「prose 合计 ≥2400 词」的硬预算，已被删除——它诱导模型优先满足可机械核对的字数、牺牲无法机械核对的真实性。
