# VerbSphere Structure Contract v0.3
# the structural contract — the skeleton of a research article (generation layer)

> Status: v0.3
> Supersedes: `ARTICLE-REQUIREMENTS-v0.1.md` / `ARTICLE-PROMPT-v0.1.md` (the v0.1 idea of "three-tier confidence prose" is abandoned — it conflicts with the iron rule "confidence is computed by the evaluation layer")
> Companions: `GENERATION-PROMPT-v0.3.md` (the prompt), `SCHEMA-v0.3.md` (the JSON)
> Iron rules, restated: **confidence is computed by the evaluation layer from the evidence; the model never reports it itself; a hypothesis without a falsification condition is a feeling.**
> Relation to v6.2: v6.2 was the "word biography" form (`story.narrative.cards`); v0.3 is the "research article" form. Same idea — JSON is the truth, prose blocks plus structured blocks — but a different skeleton.

---

## 0. What this contract settles

For one prompt to produce a research article for eight words (let alone all words) at the format, standard and depth of the sample (`lexi-article-1.md`, the *actually* article), there has to be a **skeleton first**: which sections exist, which are required and which optional, what triggers them, in what order they are generated, and where they freeze.

This contract is that skeleton. Both the article (the rendered artefact) and the JSON (the only truth) derive from it.

## 1. The article skeleton (all sections)

| Section | Title | Kind | Trigger | JSON location | Batch step | Frozen |
|---|---|---|---|---|---|---|
| — | Abstract | required | none | `abstract` | step 6 (generated last, displayed first) | yes |
| §1 | The object of reconstruction | required | none | `object_of_reconstruction` | step 2 | yes |
| §2 | Evidence, scope, and degrees of certainty | required | none | `evidence_scope_certainty` | step 2 | yes |
| §3 | Earliest reconstructible ancestor | conditional | the word has an ancestral root older than its first attestation (most words do; a pure modern coinage may fold this into the chain narrative) | `reconstruction.root` (including the `falsification` condition) | step 2 | yes |
| §4–8 | Derivational & transmission chain | required | none (the sub-sections inside are conditional) | `reconstruction.chain` | step 2 | yes |
| §4–8a | Borrowing & transmission | conditional | the word crossed a language boundary | `borrowing_transmission` | step 4 | yes |
| §4–8b | Conceptual / cross-disciplinary interface | conditional | the word passed through a domain of expertise (philosophy / theology / law / science …) | `cross_disciplinary` | step 4 | yes |
| §9 | Semantic trajectory | conditional | multi-stage semantic development; for a stable word, a one-stage sketch | `semantic_trajectory.stages` (each stage carries a `node_id` pointing at a §11.1 node; trajectory ↔ network is a bijection) | step 3 | yes |
| §9.x | Sentence-level function (presence vs absence) | conditional, three states | see the three-state rule in §4 | `semantic_trajectory.sentence_function` | step 3 | yes |
| §10 | Phonological & orthographic development | conditional | there is a sound or spelling change worth recording | `phonology_orthography` | step 4 | yes |
| §11 | Formal network model | required | none (the map itself) | `network` | step 1 (frozen) | yes |
| §11.1 | Node inventory | required | none | `network.nodes` | step 1 | yes |
| §11.2 | Edge types used | required | none (chosen from the fixed core set) | `network.edge_types_used` | step 1 | yes |
| §11.3 | Edge list | required | none | `network.edges` | step 1 | yes |
| §11.4 | Graph | required | none | **(drawn by the renderer from the edge list; the model does not write it)** | — | — |
| §11.5 | Centrality & path metrics | required | none | **(computed by a script from the edge list; the model does not write it)** | — | — |
| §12 | Collateral members of the wider family | conditional | there is a rich cognate / derivative family | `collateral_family` | step 4 | yes |
| §13 | Explicitly marked hypotheses | required | none (any number, each falsifiable; 0 is legal) | `hypotheses` | step 5 | yes |
| §13a | Rejected hypotheses | required | none (rejected hypotheses + why) | `rejected_hypotheses` | step 5 | yes |
| §14 | Conclusion | required | none | `conclusion` | step 6 | yes |

> **No `density_report` field**: v0.3 originally had `density_report` (model self-audit metadata against E1–E8). It is deleted — it induced the model to *perform* self-audit in order to hit a quota, one of the sources of Goodhart effects. Depth is counted by the validation layer from the structured blocks; it does not rely on the model describing itself.

> **The falsification condition on the trunk root, `root.falsification` (settled 2026-10-03)**: the most load-bearing claim in the article is "the root of this word is X", and historical reconstruction has no final judge. So `reconstruction.root` gets a falsification condition ("what evidence would make this root untenable"), which turns the trunk from a **belief** into a **bet**.
>
> **Split in two, each layer owns half**:
> - **Generation layer** (this contract): writes **the condition itself**, frozen at **step 2** together with `root`, rendered into §3.
> - **Evaluation layer / validator** (downstream): writes **whether the condition has been met** (status). **Status does not enter this JSON.**
>
> Why: **a condition only counts as a bet if it is written down *before* going to look for the evidence.** Letting the evaluation layer add it afterwards is shooting the arrow and then painting the target; it would produce a condition that can never fail. This split is compatible with "evaluation comes later" — the generation-layer half runs now, the status half is plugged in when the evaluation layer exists, and no new mechanism is added.
>
> Isomorphic with §13/§13a: `falsified_by` (🟡 condition written, not met) = `reason_rejected` (🔴 condition already met) = `root.falsification` (the condition on the trunk root). Three positions of one card.

## 2. The fixed core edge types (the generation layer uses only these)

| Type | Full name | Meaning | Direction |
|---|---|---|---|
| **G** | Genetic inheritance | regular sound-change descent (PIE → Latin) | ancestor → descendant |
| **M** | Morphological derivation | affixation / compounding (actu- + -alis → actualis; use the stem, not the citation form) | base → derivative |
| **B** | Borrowing / lexical transmission | cross-linguistic borrowing (Latin → French → English) | source → loan |
| **C** | Conceptual translation (calque) | a concept translated across domains into an existing word (Greek energeia → Latin actus) | concept source → carrier |
| **R** | Semantic reinforcement | a parallel form in another language provides the semantic model for an independent derivation (Latin actualiter → English actually) | model → reinforced |
| **S** | Semantic-pragmatic change | language-internal semantic or pragmatic change (in fact → counterexpectation) | old sense → new sense |
| **P** | Phonological / orthographic development | sound change or spelling change (yod coalescence) | old form → new form |

Rules:
- The edge types are a **fixed core set**; the model does not invent types per word — otherwise eight maps come with eight legends and cannot be compared.
- **Compound labels** (`C/R`, `C/M`) are allowed when the evidence cannot separate a single type; that encodes "we cannot tell" honestly.
- If the core set genuinely does not cover something, the model puts it in `network.proposed_new_edge_types` (an escape hatch); a human decides afterwards whether it is promoted into the core. The eight-word test was not expected to need it.
- Note: the sample prose says "Five principal edge types" but lists six — a typo in the display layer. This contract states the core set as **7 types** (G/M/B/C/R/S/P).

**Obligation on the render layer (settled 2026-09-04; see the lessons from the *actually* revision)**: when the renderer outputs `edge_types_used` in §11.2, it **must also output the full-name definition table** (type → full name → meaning); abbreviations alone are not enough. Listing only abbreviations produces the appearance that "some type (e.g. R) is undefined" — in fact the definition text is missing from the render layer, not an undefined type in the JSON. To decide whether an edge type is legitimate, consult this table, not the rendered output.

### The fields on every edge (verbatim identical to SCHEMA and prompt)

Every edge carries: `id` (globally stable, `E1`/`E2`…), `source`, `target`, `type`, `mechanism`, `interpretation`.

- **`mechanism`** (required; the same kind of thing as `reconstruction.chain[].mechanism`): name the mechanism or process **by which** the change happened. A sound change must name a sound law or process (e.g. *yod coalescence*, *palatalization*, *Verner's law*); a semantic change must name a typological tendency or mechanism (e.g. *pragmaticalization*, *semantic broadening*, *calquing*, *analogical reinforcement*). Empty phrases are forbidden ("the sound changed", "the meaning changed").
- **`interpretation`** (required, tightened): the **relational reading** of this edge in the etymological narrative — one plain sentence saying that source and target stand in the relation named by type, and what that specifically amounts to (e.g. "Latin inherited the PIE root by regular descent"). It is the narrative unfolding of mechanism and introduces no process mechanism does not mention.
- **The yardstick**: interpretation answers **"what is this edge"** (a relational, nominal judgement); mechanism answers **"how did it happen"** (a process, nameable in the literature). When type itself already names the mechanism completely, mechanism may be equivalent to it; interpretation must still be written independently.
- `edges[].id` may be referenced by `hypotheses[].derivation_from_network` (node ids and edge ids are used interchangeably there).

## 3. Confidence is computed by the evaluation layer (the generation layer reports none)

The generation layer writes **no confidence at all** — no 0–1 weights, and no `ESTABLISHED` / `HYPOTHESIZED` / `CONJECTURE` bands. This is iron rule 2 ("confidence is constructed, not asked for") in practice: the generation layer only proposes "what needs evaluating" (candidate forms, nodes, edges, mechanisms, hypotheses, gaps), and confidence is computed by the evaluation layer from the structure of the evidence (see §8 five axes of `DIRECTION-v1.1.md`).

v0.3 briefly had the generation layer report three `certainty_band` levels; that was architectural drift — pushing the evaluation layer's job back into the generation layer, which produced contradictions such as question marks inside ESTABLISHED. The field is deleted.

## 4. The three states of a conditional section (for the §9.x function section)

The model first runs a trigger test: "if I remove this word from the sentence, does the **discourse function** change, or is it only a referent / predicate that disappears?"

| State | Criterion | Treatment |
|---|---|---|
| **write** | the discourse function changes (adverbs / discourse markers / modals / conjunctions / focus particles) | must be written; demonstrate the contribution with a minimal pair |
| **na** | only a referent or predicate disappears (concrete nouns / lexical verbs / qualitative adjectives) | mark N/A plus a one-line reason, skip |
| **weakened** | grey zone (abstract nouns / copulas etc.) | weakened version: discuss the semantic role instead, half the length |

The rule is **test + rule**, not a lookup table of "adverbs get written, nouns do not". A lookup table is a conclusion; a test is a method (lesson: write rules in the prompt, not conclusions).

## 5. Batch generation order (freeze + inject)

| Step | What is generated | Depends on | Injected into after freezing |
|---|---|---|---|
| step 1 | network: node table + edge types + edge list | none | steps 2–5 (as ground truth) |
| step 2 | frame + chain prose: §1 / §2 / §3 and the §4–8 chain narrative | step 1 | steps 3–6 |
| step 3 | semantics: §9 stages + the §9.x function section | steps 1+2 | steps 4–6 |
| step 4 | conditional sections: §5 cross-disciplinary / §7 borrowing / §10 phonology and orthography / §12 family | steps 1+2 | steps 5–6 |
| step 5 | hypotheses: §13 (read back out of the frozen network and the evidence) + §13a rejected hypotheses | steps 1–4 | step 6 |
| step 6 | wrap-up: §14 conclusion + Abstract | steps 1–5 | — |
| computed | §11.4 graph / §11.5 metrics | step 1 | renderer or script; the model does not write them |

**The freeze-and-inject mechanism**: the node and edge lists produced in step 1 are injected into steps 2–6 as frozen ground truth, and later steps are explicitly forbidden to change them (the "ground truth authority" idea reused from v6.2). This is why batched generation does not drift.

## 6. One-shot vs batched (experiment design)

Run two versions with **the same GENERATION-PROMPT-v0.3**:
- **one-shot**: produce the complete JSON in one call.
- **batched**: produce it step by step in the order of §5, injecting the frozen earlier steps.

Compare four things: format compliance, depth, cost, drift rate. **The bet is that batching wins; experiment first, conclude later.**

## 7. Length

- **No hard word-count target.** Depth is driven by exhaustiveness (E1–E7) and the length follows depth naturally — short where short is right, long where long is right.
- The prose is in the voice of a senior Diachronica etymologist; the structured tables (node table / edge table) are scaffolding, not a substitute for depth.
- **No padding to hit a word count**: neither pad the prose nor fill the structured tables. If one dimension is shallow, dig into that dimension; do not add words elsewhere. v0.3 briefly had hard budgets ("≥3000 words after rendering", "prose ≥2400 words" in total); they are deleted — they pushed the model to satisfy mechanically checkable word counts at the cost of the truth, which is not mechanically checkable.
