# VerbSphere Atlas — MVP

一个让 LLM **自己提词源猜想**、并把每条猜想的「靠什么撑着」和「什么情况下它是错的」写清楚的生成管线。

> **English**: A pipeline that makes an LLM state its own etymological hypotheses — each with explicit support and a stated falsification condition. The product is not a dictionary; it is a set of *checkable claims*, written in the shape of a short paper.

---

## 它想解决什么

词典只给结论（`actually < Latin actualis`），不给推理过程，也不告诉你哪里可能错。

这个项目的赌注是：**LLM 的价值不在「比词典更准」，而在它能一次把多个学科的证据并排摆出来** —— 语音规律、文献年代、跨语言平行、类型学、语义漂移 —— 并且能提出「没人这么说过、但可以被检验」的猜想。

所以它的验收标准不是正确率，而是：

1. 每条猜想旁边都写着**它靠什么撑着**（音变 / 形态 / 语义漂移 / 跨语言平行 / 纯联想）；
2. 每条猜想都写着**它自己写的证伪条件**（什么发现会让它塌掉）；
3. 一眼可见的硬伤（自相矛盾、年代倒挂、词形拼不上）不许出现在页面上。

**三条里第 3 条只做了一半**（见下面「没做的」）。

## 它不是什么

- 不是词典，不替代任何参考工具；
- 不是「AI 版 OED」：没有联网核查、没有人工审核；
- 里面的内容**不能当事实引用**。它是一份「可检验的猜测清单」。

---

## 已做

| 组件 | 干什么 | 状态 |
|---|---|---|
| 闸门 `src/generator/gate.py` | 判断一个拼写要生成**几棵树**：同形异源（bank 河岸／银行）拆，一词多义（head）合。判据 = 「词典会把它印成几个词条」 | v0.3，13 词定向测试 13/13（单次采样，不算统计结论） |
| 生成层 `src/generator/` | schema 0.3 + prompt v0.6-NOLEAK：禁止引用它没真正看过的词典条／页码；输出固定 14 节的论文体 | 跑得通，flash 实测 ≈¥0.26/词 |
| 校验器 | 图必须连通、跨学科必须点名、形式与父节点要拼得上、不许出现小数置信度 | 不过就退回重写，3 次不过不发布 |
| 模型评估 `src/evalfix/` | 评委模型挑错 → 一个模型只做点状修改 → 重渲染 + 校验 | 在流水线里，可选开 |
| 展示层 `src/display/paper.py` | 单文件 HTML 论文版，断网能开 | 见 `demo/` |

## 没做的（别被 demo 骗了）

- **删硬伤**：形式层做了一部分 —— 校验器盯连通性 / 指名 / 形式拼接；另有独立小工具 `src/checks/form_errors.py` 事后扫「边指向不存在的点、年代倒挂、词形拼不上、阶段号断裂」（纯代码，¥0；人造 6 处错 6/6 抓到）。**「内容跟世界事实打架」和「自相矛盾」没有检测。**
- **可信度档位**：试过一版，废了 —— 模型会凭印象编「OED 是这么写的」。现在**不标分数、不画虚实线**，只写一句「靠什么撑着」。
- **联网核查**：完全没有。所有断言都来自模型自己的知识。
- **人工复核**：没有。

---

## 文件地图

```
src/generator/     闸门 + 生成 + 校验
src/evalfix/       模型评估（评委 → 点状修改）
src/repair/        一词多义断链修复
src/checks/form_errors.py  事后形式体检（不调模型，¥0）
src/display/       论文版 HTML 渲染
src/network_metrics.py  形式网络的分层 / 中心性 / 路径（确定性，不调模型）
src/run_pipeline.py     一条命令跑完：闸门 → 生成 → 校验 → 评估 → 渲染
spec/              提示词（含 v0.6-NOLEAK）、schema、结构契约
demo/actually.html       一篇成品（约 9.3 万字符）
demo/window.html         另一篇成品
demo/pipeline_window.html  全流程可视化（每一步的输入输出都摊开）
```

`demo/` 里的 HTML 是**自包含单文件**，双击就能看，不联网。

## 怎么跑

```bash
pip install -r requirements.txt
export DEEPSEEK_API_KEY=...        # 或任何 OpenAI 兼容端点，见 src/generator/smoke_v03.py
python3 src/run_pipeline.py --words window --dry-run   # 不花钱，只看流程
python3 src/run_pipeline.py --words window             # 真跑
```

⚠️ 诚实说明：**没有在一台干净机器上从头装过**，`pip install` 这一步在你那儿可能需要补几个包。API key 要自己填，仓库里没有任何密钥。

## 已知问题

1. **单模型盲区**：生成和评估用同一个模型时，它挑不出自己的毛病。测过「换一位更便宜的评委」，成本降到 ≈¥0.14/词，质量对照还没做。
2. **没有验证器**：Math/Code 那类任务可以靠编译器判对错，词源没有这种东西 —— 所以成本压不下去的根在这里，不在提示词。
3. **输出会漂移**：同一个提示词，不同时间跑出来的节数／详略会变（观察到过一次「阶段数从 10 变 4」）。
4. **中文排版**：展示层是英文论文体，术语没有中文对照。

## 许可

代码 MIT（见 `LICENSE`）。`demo/` 里的文章是模型生成的文本，**不保证事实正确**，请勿作为参考来源引用。

---

*这个仓库是一个 MVP，停在「生成得出来、看得下去」的位置。它最大的价值可能不是结论，而是那个格式：**每条猜想都必须自己交代怎么被推翻**。*
