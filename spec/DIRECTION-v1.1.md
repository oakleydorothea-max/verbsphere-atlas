# VerbSphere Direction, final v1.1

> Finalised 2026-08-17; updated to v1.1 on 2026-08-19.
> v1.1 changes: corrected "PhD-dissertation level" → "PhD-level journal article (Diachronica standard)"; added §8 "the five Diachronica axes" as the scoring basis for "evidence → confidence".
> This is the first formal direction document after VerbSphere turned from a "popular-science etymological dictionary" into a "research-grade etymological knowledge base".
> It supersedes `VISION_v3_launch.md` and every earlier framing centred on "popularisation / story / renegades".
> Everything later — design, development, external communication — stands on this document.

## 0. Position in one sentence

VerbSphere is an **open-source, cross-disciplinary etymological knowledge base for professional researchers**. It does not hand out "authoritative answers"; it opens up, for a word, "what we know, what we do not know, and why" — at a precision and honesty researchers can actually use.

Its basic unit is not the "dictionary entry" but:

```
Hypothesis ／ Claim ／ Evidence ／ Confidence ／ Uncertainty
```

---

## 1. Goals

Build a map of hypotheses, not a dictionary of answers.

1. Lay out every evolutionary hypothesis a word has, instead of compressing it into one settled conclusion.
2. Attach to every hypothesis and every key claim a confidence that is public, checkable and explainable.
3. Use the breadth of an LLM to make cross-disciplinary connections (linguistics / history / archaeology / anthropology / sociology / psychology …), and mark honestly which parts are inference.
4. Turn "uncertainty" into an asset: low confidence = a paper seed = a research gap = an entry point for community contributions.

---

## 2. Who uses it, and how

1. **Professors / lecturers preparing classes**: the full landscape of a word's etymological dispute — the competing accounts, who proposed them, what each rests on.
2. **Master's and PhD students looking for a topic**: scan low-confidence, high-dispute entries = ready-made research gaps.
3. **Historical and comparative linguists**: structured data on cross-linguistic cognates and sound-change rules.
4. **NLP / AI researchers**: etymology as structured data with confidence weights (training, interpretability, knowledge graphs).
5. **Translators, writers, general educators**: the deeper cultural lineage of a word's meanings.

---

## 3. Vision

Make the people, history and culture behind a language open to everyone (and to machines), while honestly marking how much we know and how much we do not.

We are not building "another dictionary more authoritative than OED". We are doing what OED cannot: opening up **all the possibilities** that OED compresses into one line of "probably X", and labelling each of them with a confidence.

---

## 4. Background: why now, why us

Traditional authorities such as OED have structural limits:

1. **Conservative**: edited by humans, so the breadth and depth of each entry is bounded by one editor's range.
2. **Beyond any one person**: to treat a word properly you cross linguistics, history, culture, subject expertise, archaeology, anthropology, computing, sociology, psychology — nobody masters all of it.
3. **Paywalls**: intellectual property protection is legitimate, but "you must pay to look" is bad for the spread of knowledge.
4. **No open alternative**: language research matters to people and to machines, and yet nothing open-source systematically lays out etymological uncertainty.

LLMs, for the first time, make "a research dossier for every word" affordable. They have read far more than any single scholar, and can pick up latent patterns in very large text collections that humans have not yet systematised.

**Conclusion: human expert writing cannot cover the whole space of etymological uncertainty. VerbSphere generates provisional, confidence-labelled research dossiers with an LLM at scale, and raises reliability layer by layer through automated audit, community contribution and expert review.**

---

## 5. Core principles (iron rules)

1. **The LLM is a widener of hypothesis space, not an extractor of hidden knowledge.** Most connections it emits are noise, and only a small part is right. So we *collect*, we do not *extract*.
2. **Confidence is constructed, not asked for.** A model saying "I am 70% sure" is a meaningless number. Confidence must be computed by the evaluation layer from the structure of the evidence.
3. **A hypothesis without a falsification condition is not a hypothesis, it is a feeling.** Every hypothesis must carry: what evidence would refute it, and what evidence would settle it.
4. **Generate wide, evaluate strict, display honestly.** Three systems, each with its own job.
5. **Source-later, not source-never.** Sources are the basis of evaluation, not a precondition for generation.
6. **Not yet checked ≠ uncertain.** "We have not looked yet" must never be written as "this is doubtful".
7. **Form delivered, depth not yet.** What we deliver are "seeds that could grow into a paper", not papers. Our confidence ceiling aims at "PhD-level journal article (Diachronica standard)", but we never claim that an entry *has reached* it — unless it has genuinely passed all five axes (§8).

---

## 6. Three-system architecture

```
Generation system (wide) ──→ Hypothesis cloud
                                  ↓
Display system (honest)  ──→ Layered presentation: status / sources / confidence / gaps
                                  ↓
Evaluation system (strict) ──→ Evidence graph
                                  ↓
                       Confidence / research gaps / community tasks
```

### 6.1 Generation system — widening the hypothesis space
- **Responsibility**: breadth, variety, creativity, structure, testability; never dress inference up as fact.
- **Allowed**: cross-disciplinary connections, transmission routes, semantic metaphor, intermediary languages that may have been overlooked.
- **Forbidden**: reporting confidence (the field stays empty); a tone of certainty; citing sources (that is the evaluation layer's job).
- **Output**: hypotheses + claims + evidence needs + falsification conditions.

### 6.2 Evaluation system — narrowing, checking, down-weighting, upgrading
- **Responsibility**: chase sources, verify, look for counter-evidence, compute confidence, generate review tasks, decide which tier a piece of content belongs to.
- **Must work both ways**: look for support *and* for counter-evidence (no shooting the arrow first and then painting the target).
- **Confidence computed by rules**: score each hypothesis axis by axis (§8 five axes: regularity of sound change / documentary evidence / semantic plausibility / originality and dialogue with the literature / technical conventions) → map onto the confidence ladder.

### 6.3 Display system — honest presentation
- **Responsibility**: let a user see at a glance what is settled knowledge, what is model inference, what has sources, what has been refuted, and what is worth researching.
- **Status labels**: LLM-generated / source-pending / source-linked / verified / disputed / obsolete / folk-etymology …
- **Let users tune the "speculation dial"**: consensus only, or all hypotheses.

---

## 7. The confidence ladder = project maturity

| Tier | Meaning | What it means for a researcher |
|---|---|---|
| Speculative | proposed by one scholar / inferred by an LLM, no direct source | a paper seed |
| Contested | several schools in parallel | "scholars are arguing about this — worth following" |
| Mainstream | majority accept, a minority object | usable with care |
| Consensus | authoritative dictionaries agree | safe to cite |
| Attested | directly confirmed by an inscription or a dated document | reference-tool grade |

> There is a parallel disposal label, **Rejected / Obsolete**: not "low confidence" but "confidently wrong" — kept for its value in the history of scholarship, not deleted.

**Key insight: the confidence ladder *is* project maturity.**

- "From seed to reference tool", in engineering terms, means **the average confidence of the collection rises over time**.
- The mechanism is evaluation plus community (someone checks a claim, it moves up one tier).
- **Success criterion (honest and measurable): the share of entries at Consensus / Attested level.**

---

## 8. The scoring basis: the five Diachronica axes

**Key insight: confidence is not something we invented; it is the discipline's own rulebook.** The review standards of *Diachronica* (and of the *Journal of Historical Linguistics*, *Indogermanische Forschungen*) *are* a mapping table from evidence to confidence. Score a hypothesis axis by axis; the number of axes it passes is the number of tiers it climbs.

| # | Diachronica review axis | Translated into our evaluation rule |
|---|---|---|
| 1 | Regularity of sound change (comparative method) | Every sound-change step must land on a known sound law; exceptions must be explained by analogy or borrowing. `day`↔`dies` fails Grimm's law and is out; `cow`↔`beef` are in fact cognate (PIE root \*gʷou-) |
| 2 | Documentary evidence | Trace back to the earliest attestation; strictly distinguish "attested" from "reconstructed" (reconstructed forms take a leading `*`) |
| 3 | Semantic plausibility | Semantic change must follow typological tendencies (e.g. space → time); a jump like "stone → joy" with no intermediate evidence is rejected outright |
| 4 | Originality and dialogue with the literature | Must state what earlier scholars said (Karlgren / Wang Li / Mei Tsu-lin / Meillet / Vendryes …), where the gaps are, and what the new evidence is |
| 5 | Technical conventions | IPA, Leipzig glossing, asterisks on reconstructions |

**These five axes generate the confidence ladder of §7:**

| Confidence tier | Standing on the five axes |
|---|---|
| Speculative | passes almost none (an association an LLM made up) |
| Contested | each school satisfies a few axes, none passes all |
| Mainstream | axes 1 (sound change) and 2 (documents) solid, one or two axes disputed |
| Consensus | all five pass (≈ what Diachronica would accept) |
| Attested | axis 2 backstopped by an inscription or a dated document |

**Two principles that must be written in hard:**

1. **Diachronica is the ceiling, not the threshold.** Folk etymology is not banned; it is placed at tier zero and labelled "this tier Diachronica would reject". Our honesty consists precisely in this: bad hypotheses are kept and labelled, so you can see how far they are from the ceiling.
2. **The "regularity of sound change" axis changes with the language family.** Indo-European goes through Grimm's law, Verner's law and so on; Chinese goes through another set — Old Chinese reconstruction (xiesheng series, rhymes, variant graphs, phonetic loans) + Middle Chinese fanqie + Tibeto-Burman corroboration. VerbSphere currently does English→English (Indo-European), so axis 1 with Indo-European sound laws is fine; when Chinese is added, the evaluation layer must swap in a different definition of "sound law".

## 9. Key distinctions (so we do not fool ourselves)

| The confusion | The right distinction |
|---|---|
| "Diachronica-level paper" | Target (ceiling) vs current state (seed). We set a journal article as the bar, but today's entries are seeds, and we never claim one "has reached Diachronica level". **A seed ≠ a paper.** |
| "The LLM knows more than people do" | The LLM widens hypothesis space; it does not extract knowledge. |
| "No source found" | "Not yet looked" vs "looked and found none". The two must be labelled separately. |
| "There is a source" | "The source supports it" vs "the source merely mentions it". A tangential source cannot whitewash a hypothesis. |
| Low confidence | Low confidence + high testability = a good research question (separate Truth Confidence from Research Potential). |
| Polysemy | One word growing several senses, **genetically related** (head → leader / top); one chain, one tree. |
| Homonymy | Two words that happen to look alike, **not related** (bat¹ animal, from a Scandinavian dialect / bat² club, from French batte); two chains, two trees. Merging them = inventing a false etymology. |

---

## 9.5 Handling homonymy: a unit error, and split by default (MVP version)

> Finalised 2026-09-17. This is a natural consequence of iron rules 2 and 4 for the homonymy problem, not a new architecture.
> After reviewing another model's proposal, the independent judgement was: the core call stands, but drop the over-engineering (multi-agent orchestration) and compress it to an MVP.

### The parent question (answered before any wording is changed, added 2026-09-17)

Before touching the A/B/C wording, answer a higher-level non-question: **when the gate consults a dictionary, what entity is it checking?**

**Ruling: the gate consumes only the "split / no-split" label, never the "root".**

The ontological distinction between the two kinds of root (this is the key that unties the knot "does the root the gate looks up get fed to the generation layer?"):
- **The gate wants a split/no-split label** (should this be split?). It borrows disambiguation work lexicographers have already done — the headword number (`bat n.¹` animal / `bat n.²` club) *is* the homonymy judgement an etymologist made.
- **Only the generation layer pursues a root hypothesis** (widening hypothesis space). One is a "looked-up fact", the other a "reconstruction hypothesis": different entities, **never in contact**.

The iron rule this preserves is "**the generation layer has zero sources**": the gate never feeds a dictionary's root string into the generation layer; the generation layer still chases blindly and cites nothing. Treating "the gate does not consult dictionaries" as a founding iron rule was a misremembering — the real iron rule is "the generation layer has zero sources", and this ruling exists to make that rule land, not to reinstate a constraint that never existed.

### Three unit errors (diagnosis)
1. **Wrong unit**: the atomic unit should be the **sense**, not the orthographic word. One spelling ≠ one tree.
2. **Wrong task level**: "is this homonymy?" is a **judgement**, belonging to the evaluation layer, and should not be a gate in front of the generation layer. Make one LLM both trace and adjudicate inside one context and its instinct for coherence will "stitch" two senses into a common ancestor.
3. **Wrong asymmetry**: the cost of the two errors is not symmetric — **false merge** (treating homonyms as polysemy) produces a tree polluted by an invented bridge, and downstream that is very hard to notice (catastrophic); **false split** (treating polysemy as homonymy) produces two honest but redundant trees, which the evaluation layer collapses in one step by comparing against a dictionary (cheap and reversible). → The gate should **favour recall, sacrifice precision, and lean towards splitting**.

### MVP pipeline (2 steps, no multi-agent; the gate does not touch the root)
```
spelling
 └─ [0] sense division: **dictionary headword split labels are the primary signal** (bat¹/bat² = split; beef polysemy = merge)
        where dictionaries cover the word → collect each dictionary's headword split/no-split decision, no LLM call, no root involved;
        edge cases no dictionary covers → LLM sense enumeration as a fallback (a synchronic vocabulary task, zero etymological commitment)
 └─ [1] decision (asymmetric fallback: split by default):
        all dictionaries converge cleanly (all split / all merge) → adopt that decision
        disagreement (some dictionaries split bank, others do not) / contains UNKNOWN → **split by default**, mark quarantine, hand to the evaluation layer
     └─ each sense → handed to the generation layer (blindly pursues a root hypothesis, recorded in `reconstruction.root.form`)
```

| headword split signal | Ruling | Action |
|---|---|---|
| all dictionaries split (bat¹/bat²) | homonymy signal | split (bat_1 / bat_2) |
| all dictionaries merge (beef polysemy) | polysemy signal | allow a single tree |
| dictionaries disagree / contains UNKNOWN | undecidable | **split by default**, mark quarantine, hand to the evaluation layer for cross-source comparison |

### Three anti-hallucination levers (all consequences of the iron rules, not new tricks)
1. **Isolation**: never let the adjudicating step see "both senses at once" — deprive it of the raw material for hallucination (iron rules 2 and 4).
2. **Allow failure**: give UNKNOWN a legal exit (iron rule 6: not yet checked ≠ uncertain; iron rule 3: no falsification condition = a feeling).
3. **Split by default, merge downstream**: defer certainty to the dictionary-backed evaluation layer (iron rule 4: evaluate strictly).

### Boundary (a temporary state during the MVP)
Homonymy is "a lexeme-level question the evaluation layer should decide". During the MVP the evaluation layer is not implemented, so this gate *is* a dictionary-first mini-evaluation: for words dictionaries cover, it collects each dictionary's headword **split label** (that is itself a minimal evaluation — zero LLM, no root, equivalent to "run it through the evaluation layer"); only for words no dictionary covers does it fall back to LLM sense enumeration, and anything with disagreement or UNKNOWN is marked quarantine for the future evaluation layer. The final judgement never belongs to the generation layer. **Blind tracing does not disappear**; it moves wholesale into the generation layer as the tracing signal for a root hypothesis, and no longer serves as the gate's main mechanism.

### Possible later additions (not MVP)
- Semantic-bridge cost (synchronic bridgeability between senses, a second orthogonal signal that will not make the same mistake as backward tracing)
- Multi-agent orchestration (the engineered form of isolation; a single LLM called in separate steps is enough, no framework required)
- A full JSON schema plus structural-comparison pseudocode

---

## 10. Evaluation rules forced out by the tea sample

1. **Strip fake confidence**: everything the generation layer reports as confidence is void and is recomputed.
2. **Merge fake oppositions**: when one hypothesis has been split into two by granularity, merge them back.
3. **Correct oversimplification**: the model can only mark "this has been simplified"; refinement comes from the evaluation layer checking sources (tea: not "maritime vs inland", but "port dialect").
4. **Identify fake gaps**: separate "not yet checked" from "genuinely uncertain", and keep only the genuine gaps as paper seeds.

---

## 11. Explicitly not doing / not claiming

- Never say "we are more authoritative than OED".
- Never claim "this entry has reached Diachronica-level journal quality" — unless it has genuinely passed all five axes (§8).
- Never build a "dictionary of authoritative answers".
- Never delete an obsolete hypothesis (keep it and label it).

---

## 12. Next steps

1. [ ] Lock down sample words (tea has run through; optionally verify again with dog / girl etc.)
2. [ ] Refine the "pass criteria per axis" of §8 — from "how many axes passed" to "how each axis is judged passed" (which table to check the sound laws against, how deep to trace the documents, how wide a semantic jump needs intermediate evidence …)
3. [ ] Decide the presentation format for the samples (ignore JSON for now; use a readable document)
4. [ ] Once the direction is approved, sync README / ACTIVE_TASK / PROJECTS.md

---

## Appendix: what the tea sample taught us

The tea sample demonstrated both the hope and three predicted failure modes:

- **The hope**: the generation layer can get the skeleton right, ask the right questions, and sense that "something may be off".
- **Failure mode 1**: the generation layer reports fake confidence ("high confidence" sitting next to "source pending").
- **Failure mode 2**: the generation layer splits one chain into two fake-opposed hypotheses.
- **Failure mode 3**: the generation layer treats "not yet checked" as "uncertain".
- **What the evaluation layer is worth**: verify → merge fake oppositions → fix factual errors (maritime → port dialect) → recompute confidence from evidence → what remains is a genuine gap.

**Conclusion: the source-later architecture holds. The generation layer widens; the evaluation layer narrows and refines. Neither can be dropped.**
