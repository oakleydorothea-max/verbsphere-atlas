# VerbSphere Exhaustiveness Checklist v0.3
# the "depth rules" reverse-engineered from one high-quality reference article (*actually*)

> Companions: `GENERATION-PROMPT-v0.3.md` (the English prompt fed to the model), `SCHEMA-v0.3.md`, `STRUCTURE-CONTRACT-v0.3.md`
> This document is a design note for the project owner. It answers three questions: **where these rules come from, why they are phrased this way, and how the validation layer backstops them.**

---

## 0. What this file settles

The v0.2 problem was already located: **the schema forced "field compliance", not "exhaustiveness".** The model spent its 5,000 words on "every field conforms to the band / falsification format" instead of "dig this word down to the depth a Diachronica paper should have". So the word count came out almost identical to the reference article (5,395 vs 5,136 words) while the granularity was a tier worse — 3 semantic stages vs 9, 11 nodes vs 21, one layer of philosophical interface vs 3, phonology waved away in a sentence vs rules plus four variants.

The conclusion reached in discussion: **depth does not come from "free writing", it comes from an exhaustiveness standard.** That reference article is deep because its author had a complete map in their head of "which dimensions an etymological paper should dig into, and how deep each one goes" — a map that was never written down, so free writing hit it by luck, unstably.

The one thing v0.3 does: **write that map into the schema explicitly, as rules.** Depth then becomes reproducible instead of depending on "one good day of free performance".

---

## 1. How the reverse engineering works: abstract the *method*, never carry over the *conclusions*

This is the single most important discipline in the whole operation (lesson #7: write rules in the prompt, not conclusions).

The reference article has 9 semantic stages, 21 nodes, 3 layers of philosophical interface, 6 hypotheses with corpora attached. If those **numbers and specifics** went into the prompt, it would be a spoiler — the model would repeat "actually has 9 stages" instead of learning "how to judge how many stages a word needs".

So the direction of the reverse engineering is:

> From the **specific content** of *actually*, extract the **criterion explaining why it was split that finely**, and write that criterion as a rule that applies to any word.

For example:
- ❌ conclusion: "the semantic trajectory must be split into 9 stages."
- ✅ method: "a stage is justified when you can name a mechanism for it, give an example sentence, and say what specifically changed relative to the previous stage; if you cannot split it finer, you have missed an intermediate state."

The first only works for *actually*; the second works for *beautiful*, *computer*, *spirit* alike.

---

## 2. Seven exhaustiveness dimensions (E1–E7)

Each dimension has three columns: **benchmark** (what the reference article did, as a reference for the pass mark) → **general rule** (the abstracted method, which goes into the prompt) → **validation-layer lower bound** (how to check programmatically that it was met).

| # | Dimension | Benchmark (*actually*) | General rule (into the prompt) | Validation lower bound (checkable in code) |
|---|---|---|---|---|
| **E1** | Granularity of the semantic trajectory | 9 stages: in reality → in fact → epistemic verification → counterexpectation → correction → discourse marker → hedging → self-correction → negative/interrogative bridge. Each stage has a mechanism, an example, and an increment | a stage = you can name the mechanism + give an example sentence + state the increment over the previous stage; a jump requires the intermediate state or a CONJECTURE label | `semantic_trajectory.stages.length` ≥ threshold; each stage's `prose` non-empty and containing an example sentence |
| **E2** | Node exhaustiveness in the network | 21 nodes: cognates (Greek ágō / Sanskrit ájati), every derivative listed separately (actualis / actualitas / actualiter), conceptual nodes, semantic nodes, phonological nodes, parallel-branch nodes | all five node classes must be listed: attested form / conceptual system / every semantic stage / sister-language cognates / phonological development; missing one = missing nodes | `network.nodes.length` ≥ threshold; every `stage.node_id` resolves to `nodes`, and stage ↔ semantic node is a **bijection** (no dangling references, no duplicate mapping) |
| **E3** | Layers of cross-disciplinary interface | 3 layers: Greek energeia / entelecheia itself + the distinction between translation and inheritance + the Arabic/Syriac intermediaries | list as many stations as the concept crossed, without skipping any; conceptual translation ≠ genetic inheritance, and the two must be distinguished explicitly | `cross_disciplinary.blocks.length` ≥ the number of stations the concept passed through; the prose contains an explicit distinction between "translation / calque" and "inheritance" |
| **E4** | Phonological exhaustiveness | /tj/ → /tʃ/ yod coalescence + unstressed vowel reduction + four pronunciation variants + the tension between conservative spelling and weakened pronunciation | name a rule for every sound change; ≥1 pronunciation-variant lineage; any spelling/pronunciation tension must be discussed; no empty "no irregular change" filler | `phonology_orthography.prose` contains ≥1 sound-law name + ≥1 variant; non-empty and not "no irregular" |
| **E5** | Instantiation in specialised registers | 4 legal phrases: actual possession / damage / notice / authority | when a word passes through a specialised register, list 2–4 concrete collocations and say how they express the core opposition; no vague "used in legal contexts" | ≥2 collocation instances, each appearing in the prose |
| **E6** | Parallel branches / false friends | the Romance "current" sense vs the English "real" sense, naming the false friends | if a cognate language has a parallel branch, list it and explain the synchronic divergence; cognate material is evidence, not decoration | the parallel branch is listed with a synchronic comparison |
| **E7** | Testability of hypotheses | 6 hypotheses, each stating the evidence type and what data to look at | every prediction / falsified_by must state ≥1 class of evidence source and what data to look at; **naming a specific corpus is optional, not required** (naming the wrong or an invented corpus is worse than honestly describing the evidence type) | each hypothesis's prediction / falsified_by contains a recognisable description of an evidence source (**warn-only, regex proxy; does not match against a corpus word list**) |

> **E7 (formerly E8), testability of hypotheses, is kept**; **the former E7 "underlying semantic architecture / deep schema" is deleted (2026-09-13)** — it forced the model to abstract "one invariant running through the whole history", which induced over-generalisation (one of the Goodhart sources confirmed in an external review). Deep abstraction is a judgement for the evaluation layer or the author, not a mandatory task for the generation layer.

**Key observation**: every place where the reference article is "deep" turns out, on inspection, to correspond to a rule with a checkable lower bound. E1–E7 is that map translated cell by cell into checks the schema can run.

## 3. Density report (deleted)

v0.3 briefly had a `density_report` field, asking the model to write one self-description `note` per dimension of E1–E8. **Deleted (2026-09-13)**: it induced the model to *perform* self-audit in order to hit a quota (write pretty self-descriptions instead of actually digging), one of the Goodhart sources confirmed in an external review. Where something is thin should be counted by the validation layer from the structured blocks, not described by the model.

## 4. How the validation layer fits in: check the lower bound, not the upper bound

Exhaustiveness has a natural difficulty: **the lower bound is verifiable, the upper bound is not.**

- The **lower bound** ("at least this finely split, at least this completely listed") can be checked in code: `stages.length ≥ N`, `nodes.length ≥ N`, semantic stage count == semantic node count, `prediction` names a corpus …
- The **upper bound** ("did it really exhaust every node") cannot be checked in code — that needs stronger retrieval, or a second LLM pass.

So the stability of v0.3 comes from **turning the pass mark into rules**: every word reliably gets dug "at least this deep", instead of depending on the author's state that day. The upper bound stays open — that is the difference between "good" and "better", not between "passing" and "failing".

This also answers the project owner's core worry directly: **free writing is unstable because even its lower bound depends on luck; once it is rule-based, the lower bound becomes a reproducible floor.**

## 5. Pitfall list (things hit while writing this checklist, and things to avoid)

1. **Lesson #7**: abstract the method only, never carry the conclusions. Not one item in E1–E7 contains "actually", "9 stages" or "21 nodes" as a concrete answer — what appears is "the criterion for a stage to count" and "all five node classes must be listed", methods that work for any word.
2. **Do not freeze the lower-bound numbers into "9"**: the lower bound of E1 is not "9 stages" but the **criterion** "every intermediate state with independent evidence is its own stage". Freezing the number walks back into heavy templating (in the spirit of lesson #8: rules must adapt across words, not force the shape of *actually* onto every word).
3. **Delete metrics that induce performance** (settled 2026-09-13): `density_report` (model describes its own coverage), a lower bound on "4–8 hypotheses", the forced abstraction of `deep_schema`, hard word-count budgets — all of them are mechanically checkable, so the model satisfies them first and sacrifices the truth, which is not mechanically checkable. Depth is counted by the validation layer from the structured blocks; it does not rely on the model grading itself, nor on writing extra hypotheses to fill a quota.
4. **E2's "trajectory ↔ network one-to-one" is a new invariant**: an extra hard constraint added in v0.3 (v0.2 did not have it). It locks the two otherwise independent blocks — semantic trajectory and network nodes — together, preventing the model from narrating a stage in the prose without building the corresponding node in the network.

## 6. What is still missing (stated honestly)

v0.3 is **a rework of the generation-layer prompt**. It only settles "how the model is pushed into depth". It does **not** settle:

- **The actual implementation of the validation layer**: the E1–E7 lower-bound checks are not yet code (right now they are only the design intent in the "validation lower bound" column). A separate validator is needed.
- **Calibration of the lower-bound thresholds**: ~~what N should be in `stages.length ≥ N` has no basis yet~~ ✅ **calibrated (2026-09-04)** — the distribution was measured on 5 words (actually / anything / children / computer / government) and fail/warn thresholds anchored; see `notes/2026-09-04_threshold-calibration.md`. Note: the thresholds are a conservative floor based on 5 words and must be re-checked after the next batch; and because the node `type` vocabulary is unstable, E2's "trajectory ↔ network correspondence" cannot be counted by type and needs a separate schema decision.
- **The evaluation layer and the evidence layer**: a bigger gap than the validator. Once the generation layer dropped `certainty_band`, confidence must be computed by the evaluation layer from the evidence (`DIRECTION-v1.1.md` §8, five axes), but the evaluation layer and the retrieval/evidence layer have no code at all — this is the load-bearing wall of v0.4.

## 7. Next steps (suggested order)

1. Run the v0.3 prompt (confidence / density_report / hypothesis floor / deep_schema / word targets all removed) on one complex word and one simple word (say *spirit* and *actually*), and see whether E1–E7 really force depth out and whether there are side effects (over-splitting, for instance).
2. ~~Calibrate the per-dimension lower-bound thresholds N from the results.~~ ✅ done (2026-09-04); thresholds in `notes/2026-09-04_threshold-calibration.md`.
3. **v0.4 load-bearing wall: claim ledger + evaluation layer** — split composite propositions in nodes into atomic claims and let confidence attach to claims rather than nodes; first implement the five-axis evaluation blueprint of `DIRECTION-v1.1.md` §8 as a scorer (the evaluation layer currently has zero implementation). This is the core of the next step, not a small patch to the validator.
4. Then decide whether to write the E1–E7 lower-bound checks as a formal validator.
