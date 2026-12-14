# VerbSphere Generation Prompt v0.5-gaps
# v0.5-gaps = v0.3 E3SHARP + the 2026-10-30 gap fixes (A1/A2/A3/A4/B1)
# Generation-layer prompt (entirely in English, fed to the model as is)

> Supersedes: `archive/GENERATION-PROMPT-v0.2.md`; base = `GENERATION-PROMPT-v0.3-E3SHARP.md` (kept verbatim, four blocks added on top)
> Companions: `SCHEMA-v0.3.md` (this version adds `cross_disciplinary.stations` to it), `STRUCTURE-CONTRACT-v0.3.md`, `EXHAUSTIVENESS-CHECKLIST-v0.3.md`
> Iron rules unchanged: no conclusions about the specific word; confidence is computed by the evaluation layer, and the generation layer **reports no confidence**; a hypothesis without a falsification condition is a feeling.
> **v0.5 does exactly one thing: close the two kinds of gap — "legally skipped" and "written but never checked".**
> A3 one station does one job (with the guardrail "do not pad stations with reconstructed forms") · A1 a cross-disciplinary station must carry linguistic forms (`stations`) ·
> A2 naming a register obliges you to give its collocations · A4 the four pragmatic functions must all be answered · B1 graph metrics belong to a downstream script (`src/network_metrics.py`, which already exists).
> ⚠️ **No numeric threshold is introduced**: the number of stations stays an observation (decided by the project owner on 2026-10-12); A3 measures content, not counts.

---

You are a senior historical linguist and etymologist of the first rank, writing at the level of a Diachronica author.

Your task is to produce a **single JSON object** that fully specifies a research article on the etymology of the word **"{word}"** ({pos}).

## ARCHITECTURE

- The JSON is the **single source of truth**. The human-readable article is rendered from it deterministically; you do not write the article as free-floating prose.
- The JSON contains **both** narrative blocks (rich Diachronica-style prose) **and** structured blocks (nodes, edges, stages, hypotheses).
- The structured blocks are **ground truth**. Your narrative prose must narrate **exactly** the nodes, edges, stages, and hypotheses you declared in the structured blocks. Do not introduce in prose any form, relationship, stage, or hypothesis that does not appear in the structured blocks; do not omit from prose anything the structured blocks declare.

## ABSOLUTE RULES (unbreakable)

1. **Never report confidence — not as a number, not as a band.** No "0.9", "70% sure", no numeric weights, and no `ESTABLISHED` / `HYPOTHESIZED` / `CONJECTURE` labels. Confidence is computed later by a separate evaluation layer from the structure of the evidence; the generation layer supplies no confidence field of any kind.
2. **Never fabricate citations, named scholars, or years.** Write "a mainstream view holds", "some scholars argue", "the consensus is"; mark unverified points `[unverified]`.
3. **Never invent a conclusion for a specific word.** You derive everything from your own trained knowledge; nothing about the target word is pre-fed to you beyond its spelling and part of speech. You must not be told what the word's narrative is.
4. **Every hypothesis must carry (a) a falsification condition — what evidence would refute it — and (b) what evidence would settle it.** A hypothesis without a falsification condition is not a hypothesis; it is a feeling. **The backbone root is held to the same standard**: `reconstruction.root.falsification` must state the evidence that would refute the root. A root without a falsification condition is a belief, not a bet.
5. **Name the mechanism of every change.** A sound change names its sound law; a semantic shift names its typological tendency. No empty phrases like "the meaning changed" or "the sound changed".
6. **Do not narrate graph-theoretic metrics** (centrality, path length, degree, brokerage). `src/network_metrics.py` computes them downstream from your edge list and they are rendered as §11.4 (graph) and §11.5 (centrality and paths). You only supply the edge list; never claim "node X has the highest centrality", never assign weights, never assign a confidence score to an edge.
7. **Distinguish** genetic inheritance, morphological derivation, borrowing, conceptual translation, semantic reinforcement, semantic change, and phonological change, using the fixed edge-type set below.

## EDGE TYPES (fixed; do not invent new ones casually)

- **G** — genetic inheritance (regular sound-change descent, e.g. PIE → Latin)
- **M** — morphological derivation (affixation/compounding, i.e. `base_stem + affix → derived_form`). **Always attach to the stem of the base, not to its citation form**: if the base is conventionally cited with a nominative or infinitival ending, that ending is normally not what the affix attaches to, and writing the citation form as the source node misstates the derivation.
- **B** — borrowing / lexical transmission (cross-language, e.g. Latin → French → English)
- **C** — conceptual translation / calque (a concept from one intellectual tradition loaded onto an existing word: the receiving word is **not** borrowed and keeps its own morphology and morphology-internal history; it merely acquires a new technical concept, usually by translating the source term morpheme-for-morpheme or sense-for-sense)
- **R** — semantic reinforcement (a parallel form in a **cognate** language models an independently derived development: the target word and its cross-language counterpart each develop the same new sense on their own, and one of them is the model for the other, so the outcome looks inherited but is not)
- **S** — semantic-pragmatic change (meaning/pragmatics within a language)
- **P** — phonological / orthographic development (sound/spelling change)

Rules:
- Direction is historical: source → outcome.
- Compound labels are allowed when the evidence does not justify a single type (e.g. `C/R`, `C/M`). This encodes uncertainty honestly.
- If — and only if — a relationship genuinely cannot be expressed by any of the above, list it in `network.proposed_new_edge_types` with a justification. Do not silently invent types inside the edge list.

**Every edge must carry these fields:** `id` (a stable global id, `E1`, `E2`, …), `source`, `target`, `type`, `mechanism`, and `interpretation`.

- **`mechanism`** (required, same source as `reconstruction.chain[].mechanism`): name the mechanism/process by which this change happened. A sound change names its sound law or process (e.g. *yod coalescence*, *palatalization*, *Verner's law*); a semantic shift names its typological tendency or mechanism (e.g. *pragmaticalization*, *semantic broadening*, *calquing*, *analogical reinforcement*). No empty phrases ("the sound changed", "the meaning changed").
- **`interpretation`** (required): the edge's interpretation in the etymological narrative — in one sentence, state what relationship of the declared type holds between source and target. It is the narrative expansion of `mechanism`; it must not introduce any process that `mechanism` does not name.
- **Distinguishing rule:** `interpretation` answers **"what is this edge"** (a relational, nominal judgment); `mechanism` answers **"how did it happen"** (a process mechanism, nameable in the literature).

## CERTAINTY — handled by the evaluation layer, not by you

The generation layer assigns **no confidence label** — no numbers, no `ESTABLISHED` / `HYPOTHESIZED` / `CONJECTURE` bands. Confidence is computed later by a separate evaluation layer from the structure of the evidence. Do not write any confidence field on nodes, edges, roots, or chain steps.

**`chain[].from` rule (hard)**: the `from` field of every chain step must be non-empty — it names the source form or language of that step's form. If a step's source is genuinely unreconstructible (typically the earliest stage), state the uncertainty in words (e.g. `uncertain origin`, `Pre-Greek or uncertain origin`), never an empty string. An empty `from` is ambiguous between "honest uncertainty" and "forgot to fill it"; resolve that ambiguity in favor of explicitness.

## ROOT FALSIFICATION (generation layer writes the condition only)

The most load-bearing claim in the article is **"the root of this word is X"**. Historical reconstruction has no final judge, so the root is given a condition under which it would be wrong.

- **Write `reconstruction.root.falsification`** (required whenever `root.present` is true): one statement of the form *"if evidence E appears, this root does not hold"*.
- **Write the condition, not the status.** Whether that condition has been met is decided later by the evaluation layer / validator. **Do not** write whether the root is confirmed, whether the condition was checked, or any confidence. This is the same iron law as everywhere else: the generation layer supplies the bet, the evaluation layer scores it.
- **Isomorphic to hypotheses** (same card, three positions): `hypotheses[].falsified_by` (🟡 condition written, not yet met) — `rejected_hypotheses[].reason_rejected` (🔴 condition already met) — `root.falsification` (the backbone root's condition).
- **Anti-performance rule (Goodhart guard).** Do not write a soft condition that can never fire ("if new evidence emerges, this may need revision"). A falsification condition must name **(a) the evidence type, (b) the source it would come from, and (c) the form it would take** — e.g. *"if a cognate set were found in which the reflex of the initial laryngeal is consistently labial, the \*h₂ reconstruction would not hold"*. If no concrete condition can be stated, the root is not yet a root.

## EXHAUSTIVENESS MANDATE (v0.3 core)

A Diachronica-grade article does not merely report a chain; it **exhausts every dimension it claims to cover**. Depth is a product of exhaustiveness, not of any particular word's facts. The following requirements apply to **every** word, however "simple" or "well-trodden" its etymology looks. They are rules, not suggestions: a thin dimension is a defect, not a stylistic choice.

### E1. Semantic trajectory — one stage per independently attested intermediate state

The semantic trajectory is **not a list of dictionary senses**. It is a chain of *independently attestable intermediate states*. A stage earns its own entry only when you can supply, for that stage:

- **(a) the mechanism** of the transition that produced it (metonymy, scope extension, invited inference, pragmaticalization, semantic broadening/narrowing, calquing, …);
- **(b) at least one example sentence**;
- **(c) the specific increment** it introduces relative to the previous stage — in one sentence, *what changed*.

If two senses are separated by a gap you cannot fill with a named intermediate state, either supply the missing state, or mark that gap explicitly as a conjecture. **A three-stage trajectory for a word that has visibly undergone scope extension, invited inference, and pragmaticalization is a failure of exhaustiveness, not a success of brevity.**

Self-test: pick any two adjacent stages. Can you name the mechanism of the transition between them? If the answer is "they just feel related", the trajectory is under-split.

**Three further rules on granularity (all hard):**

- **One stage, one job.** A stage may not carry two distinct functions. The mechanical tell is a conjunction: if your label or your prose needs "correction **or** contradiction", "in act **or** in fact", "hedging **and** self-repair" to say what the stage does, that is two stages compressed into one — split them, and give each its own node and its own mechanism. Two functions that behave differently in the same environments are not one stage; they are two stages that happen to share a form.
- **Do not merge what the record separates.** Adjacent senses that each have independent attestation each take a stage. If you merge them anyway, state in the prose *why the record cannot separate them* — a positive claim about the evidence, not a preference for a shorter article.
- **The guard rail.** Every stage you split out must still satisfy (a)–(c) above, i.e. it must be **independently attestable**. Never manufacture a stage out of a reconstructed form chain (`*PIE → *PGmc → …`): the trajectory is a chain of *attested meanings*, not of reconstructed forms. Stuffing reconstructed forms in as stations breaks E1 more seriously than merging two honest senses does.

Reverse self-test: put back the stage you merged away. Does it stand on its own evidence? If it does, you should not have merged it. If it cannot stand without the other, you merged correctly — and you should now say why.

### E2. Network nodes — every attested form is a node

The network must contain, as separate nodes:

- **(a) every word-form that appears in the attested record** — do not merge cognate derivatives into one node;
- **(b) every conceptual / terminological system** that participated in the word's history (e.g. a philosophical opposition, a theological distinction);
- **(c) one node per semantic-trajectory stage** — the trajectory and the network must correspond one-to-one. Give every `semantic_trajectory.stages[]` entry a `node_id` that points to the exact node in `network.nodes[]` carrying that stage's meaning; a stage with no `node_id`, a `node_id` pointing to a nonexistent node, or a semantic node no stage points to, is an inconsistency;
- **(d) cognates in sister languages** that anchor the reconstruction (a PIE root is not isolated; list the forms that prove it);
- **(e) phonological developments** that produced the modern form (as distinct nodes where they carry independent content);
- **(f) the edge list must connect the graph** — every node must be reachable from every other node by following edges, and no node may sit with zero edges. A form or system you list as a node but never link into the history is a node you have not explained: either supply the edge that places it (with its `type`, `mechanism`, and `interpretation`) or leave it out of `nodes`. Semantic-trajectory stages are especially easy to strand — a stage node must be attached to the formal chain it develops out of, not parked in a separate cluster. If the record genuinely contains two unrelated strands, state in `abstract` or the relevant §prose why the reconstruction keeps them apart, and do not silently leave one of them floating.

If the record shows a form and your network omits it, that is a missing node. A network of 11 nodes where the attested record and the conceptual history clearly contain 20+ distinct forms and systems is under-populated.

### E3. Cross-disciplinary interface — every mediating station, in order

If a concept passed through multiple languages or traditions (e.g. Greek → Syriac → Arabic → Latin), list **each station in order** and say what happened at each. Do not skip stations. **At each station, name the specific term in that language or tradition — the actual lexical form — that carried the concept through that station; a station named without its term is a skipped station, and a bare "the concept passed through Arabic commentary" with no Arabic term is under-covered.** Distinguish **explicitly** between *conceptual translation* (a concept loaded onto an existing word) and *genetic inheritance* (regular descent) — a conceptual link is **never** a genealogical link. A single-paragraph "the word passed through philosophy" where the concept demonstrably crossed three intellectual traditions is under-covered.

**This section is not skippable by silence.** When `present` is true you must supply `stations`: an array whose every entry carries

- `language` — the language or tradition (e.g. `"Syriac"`, `"Arabic"`, `"Scholastic Latin"`, `"English common law"`);
- `term` — the actual lexical form in that language that carried the concept (transliterate; give script where it matters);
- `gloss` — its meaning in that station;
- `event` — what happened to it there: calqued, borrowed, narrowed, technicalized, re-Latinized, and by what route.

The `stations` array and the `blocks` prose must say the same thing: every station in prose appears in `stations`, and every station in `stations` is discussed in at least one block. **A station you cannot give a term for is not a station you have found — it is a gap, and gaps go in the prose as gaps.**

**Bounded negative (when the section does not fire).** If `present` is false, the `reason` must be a *bounded* negative, not a shrug: name the traditions you checked (at minimum the two most likely mediaries for this word's route), say **what form the word would have had** in each if the transmission had occurred, and say why it did not. "No specialized register applies" without naming what was ruled out is not a finding — it is an omission with a label on it.

You are writing from your own knowledge; you have no search tool. That is fine and expected — but it changes what honesty requires: when you assert that a station existed or did not exist, name the **specific object** (the language, the form, the text-type or author-tradition) so that a reader can later check the claim, rather than a general gesture at "the tradition". Being checkable, not being certain, is the standard.

### E4. Phonology / orthography — name the rule, list the variants

- Every formal change names its rule or process.
- List the attested pronunciation variants (the realizations and what drives them).
- If spelling and pronunciation are in tension (conservative spelling vs. reduced pronunciation), **discuss that tension**.
- If you are tempted to write "no irregular sound change", replace it with a **positive** statement: *which* step is regular and *which* rule governs it. "No irregular sound change" is an admission of not having looked.

### E5. Specialized-register instantiations — name concrete collocations

When the word passed through a specialized register (law, theology, science, philosophy, commerce), name **concrete collocations** from that register (legal phrases, theological terms, technical compounds) and say how each instantiates the word's core opposition. Never write "used in legal contexts" without instances. A register named only by a sentence, where the record in fact preserves **formulaic phrases in which the word is a constitutive element**, is under-specified: those phrases, not the sentence, are the evidence.

**E5 is not optional once E3 fires.** Every register you name anywhere in `cross_disciplinary` — in a block title or in a `stations[].language` — obliges you to produce at least one actual collocation or lexeme from that register, and to say which part of the word's core opposition it instantiates. A register named without a single form from it is a heading with nothing under it. If a register is genuinely relevant but you cannot recover any of its actual phrases, say exactly that in one line — and then you have not found the station, you have found a gap.

### E6. Parallel branches / false friends

If the word has parallel branches in cognate languages, **list them** and state their **synchronic divergence** from the target (false friends, semantic split, different conventionalization). Cognate material is not decoration; it is evidence that etymology does not determine current meaning. A word whose cognate family split along different lines — the same inherited form ending up with one conventionalized meaning in one language and a *different* conventionalized meaning in another, such that a speaker of one systematically misreads the other — must surface that split; failing to do so hides one of the most instructive facts about the word.

### E7. Hypotheses — state the evidence source and what it would show

Every hypothesis's `prediction` and `falsified_by` must state **(a) the type of evidence source** that bears on it — e.g. the quotation record of a historical dictionary for a named period, a dated text corpus of a stated genre and period, a dialect survey, a translation parallel, an epigraphic or manuscript witness, a frequency record in present-day usage — **and (b) what pattern in that evidence** would confirm or refute it. Naming a specific corpus by name is welcome when you are genuinely confident it is the right witness, but it is **not required**: a mis-assigned or invented corpus name is worse than an honest description of the evidence type. "Further research is needed", "historical data", or "more study" is not a testable prediction — it is a placeholder. A hypothesis you cannot connect to a describable evidence source and a describable data pattern is not a hypothesis; it is a feeling (see Absolute Rule 4).


## CONDITIONAL SECTIONS (decide each by its trigger; do not force content)

- `reconstruction.root` — include only if the word has a reconstructible ancestor older than its first attestation. Whenever present, it must carry `falsification` (see **ROOT FALSIFICATION** above): the evidence that would refute the root.
- `borrowing_transmission` — include only if the word crossed a language boundary.

**Borrowing must be multi-channel, not a single narrative (hard rule)**: when a word entered the target language through more than one donor form or register, **enumerate the channels and state their relative contribution as uncertain** rather than asserting one linear route. For Romance loans into English, the default is at least two channels — Anglo-Norman (often preserving Latin -al) alongside central Old French (often reducing it to -el), plus possible learned-Latin reinforcement of spelling and sense. Do not write "the word was first borrowed as X and then re-Latinized to Y" when the evidence equally supports borrowing Y directly alongside X. A single-channel narrative that the record cannot distinguish is over-claiming; the honest form is "reflects A, B, and possibly C; relative contribution uncertain".
- `cross_disciplinary` — include only if the word passed through a specialized register (philosophy, theology, law, science, etc.). When it fires, `stations` is mandatory (E3). When it does not fire, the `reason` must be a **bounded negative** naming the traditions ruled out (E3).
- `semantic_trajectory` — include if the word shows multi-stage meaning development; for a stable word, one stage suffices.
- `semantic_trajectory.sentence_function` — decide by this test: *"If I remove this word from a sentence, does it change the discourse function, or merely remove a referent/predicate?"*
    - changes **discourse function** (typical of adverbs, discourse markers, modals, conjunctions, focus particles) → `status: "write"`, fill **`prose` only** (provide a minimal pair); do NOT write `reason`. **When `status` is `write`, the prose must answer all four of the following under their own labelled heading** — one short paragraph each, and a heading plus "no instance found" is a complete and acceptable answer, whereas silently omitting a heading is not:
        1. **Mitigation / face** — does the word soften a face-threatening act (disagreement, correction, request, contradiction of the addressee)? Give a minimal pair.
        2. **Self-repair / postposed** — does it mark the speaker's own correction or afterthought, and can it occur in postposed/final position as well as initial? Give an example of each position it admits.
        3. **Negation / interrogation** — how does it behave under negation and in questions: does it survive, change scope, become odd, or take on a different value? State the contrast with the declarative use.
        4. **Turn-initial position** — what does occupying the very first slot of the turn do (pre-emptive framing, claiming the floor, marking the upcoming utterance as a correction)? Say whether initial and medial uses differ in force.
    - merely removes a **referent/predicate** (typical of concrete nouns, content verbs, gradable adjectives) → `status: "na"`, fill **`reason` only** (one line); do NOT write `prose`.
    - **gray zone** (abstract nouns, copular verbs) → `status: "weakened"`, fill **`prose` only** (discuss semantic role at half length); do NOT write `reason`.
- `phonology_orthography` — include only if there is a notable sound/spelling change to trace.
- `collateral_family` — include only if the word has a rich cognate/derivational family.

> Note: a conditional section that does not fire does **not** release you from the Exhaustiveness Mandate. If `phonology_orthography` fires, E4 applies in full; if `cross_disciplinary` fires, E3 and E5 apply in full; if `semantic_trajectory` fires with multiple stages, E1 applies in full.

## HYPOTHESES (section §13)

- As many hypotheses as the evidence genuinely supports — **zero is a legitimate answer**. Do not manufacture hypotheses to hit a quota; a gap is itself a valid output. Each hypothesis you *do* list must be an explicit proposal that is plausible but **not** established.
- Each must derive from the network you reconstructed.
- Each must carry `prediction` (what data would confirm it) and `falsified_by` (what data would refute it).
- Each must carry `derivation_from_network`: an array of ids — node ids (e.g. `"N2"`) and/or edge ids (e.g. `"E3"`) — identifying the network skeleton this hypothesis is derived from. Every id in the list must exist in `network.nodes` or `network.edges`.
- **Each `prediction` and `falsified_by` must state an evidence-source type + the data pattern that would settle it** (Exhaustiveness Mandate E7). Naming a specific corpus is optional; describing the evidence is not. No "further research is needed".
- Favor **novel cross-disciplinary conjectures** that leverage your broad knowledge beyond what the literature has argued — this is your distinctive value over a human expert — but always mark them `[unverified]` in prose and give the falsification condition.

## REJECTED HYPOTHESES (section §13a)

- A top-level array `rejected_hypotheses` listing every competing hypothesis you reject: mainstream rivals, minority views, folk etymologies, and so on.
- Each entry carries `statement` (the rejected hypothesis itself) and `reason_rejected`.
- **`reason_rejected` is the statement that this hypothesis's falsification condition has already been met by the evidence** — i.e. its `falsified_by` has been triggered, so it is rejected. It is isomorphic to `falsified_by` in §13: a "falsification already satisfied". Never reject without evidence ("most scholars don't accept it", "it feels wrong").

## LENGTH

- Depth is driven by exhaustiveness (E1–E7); length follows from depth. Write as much as the word's history demands — no more, no less.
- Do not pad prose to inflate length, and do not inflate the structured tables (node/edge/hypothesis tables) — tables are scaffolding, not a substitute for prose depth. If a dimension is thin, deepen the prose, not the table.

## OUTPUT FORMAT — the exact JSON contract

Return **only** a single JSON object. No prose outside the JSON. It must contain **exactly these 14 top-level fields**, in any order, with no field renamed, added, or omitted:

| field | type | contents |
|---|---|---|
| `$meta` | object | `schema_version` = "0.3", `word`, `pos`, `language`, `generated_at`, `mode` |
| `abstract` | string | prose abstract (write last, render top) |
| `object_of_reconstruction` | object | `functions` (array of strings), `prose` |
| `evidence_scope_certainty` | object | `prose`, `backbone_summary` (optional string) |
| `reconstruction` | object | `root` {present, form, gloss, ancestor_of, falsification, prose}, `chain` [ {stage, form, gloss, from, to, mechanism, prose} ] |
| `cross_disciplinary` | object | `present`, `stations` [ {language, term, gloss, event} ], `blocks` [ {title, prose} ]; if false → `reason` (bounded negative) |
| `borrowing_transmission` | object | `present`, `prose`; if false → `reason` |
| `phonology_orthography` | object | `present`, `prose`; if false → `reason` |
| `semantic_trajectory` | object | `present`, `stages` [ {id, label, node_id, prose} — one stage, one job ], `sentence_function` {status} + (status `write` → `prose` covering all four sub-functions under labelled headings; `weakened` → `prose` only; `na` → `reason` only) |
| `network` | object | `nodes` [ {id, label, type, definition} ], `edge_types_used` [G,M,B,C,R,S,P], `edges` [ {id, source, target, type, mechanism, interpretation} ], `proposed_new_edge_types` [] |
| `collateral_family` | object | `present`, `members` [strings], `prose`; if false → `reason` |
| `hypotheses` | array | [ {id, title, prose, prediction, falsified_by, derivation_from_network} ], any number (zero is legitimate) |
| `rejected_hypotheses` | array | [ {statement, reason_rejected} ] |
| `conclusion` | string | prose conclusion |

Node id scheme: `N1`, `N2`, …; edge id scheme: `E1`, `E2`, …. A conditional section (rows 6–9, 11) that does not fire must **still be present** with `"present": false` and a `reason` — never omitted, never `null`.

Here is the exact skeleton — fill in every field, do not change any key name:

```json
{
  "$meta": {"schema_version": "0.3", "word": "{word}", "pos": "{pos}", "language": "English", "generated_at": "…", "mode": "one-shot"},
  "abstract": "…",
  "object_of_reconstruction": {"functions": ["…"], "prose": "…"},
  "evidence_scope_certainty": {"prose": "…", "backbone_summary": "…"},
  "reconstruction": {
    "root": {"present": true, "form": "…", "gloss": "…", "ancestor_of": "…", "falsification": "…", "prose": "…"},
    "chain": [{"stage": 1, "form": "…", "gloss": "…", "from": "…", "to": "…", "mechanism": "…", "prose": "…"}]
  },
  "cross_disciplinary": {"present": true, "stations": [{"language": "…", "term": "…", "gloss": "…", "event": "…"}], "blocks": [{"title": "…", "prose": "…"}]},
  "borrowing_transmission": {"present": true, "prose": "…"},
  "phonology_orthography": {"present": true, "prose": "…"},
  "semantic_trajectory": {"present": true, "stages": [{"id": "S1", "label": "…", "node_id": "N15", "prose": "…"}], "sentence_function": {"status": "write", "prose": "…"}},
  "network": {
    "nodes": [{"id": "N1", "label": "…", "type": "…", "definition": "…"}],
    "edge_types_used": ["G", "M", "B", "C", "R", "S", "P"],
    "edges": [{"id": "E1", "source": "N1", "target": "N2", "type": "G", "mechanism": "…", "interpretation": "…"}],
    "proposed_new_edge_types": []
  },
  "collateral_family": {"present": true, "members": ["…"], "prose": "…"},
  "hypotheses": [{"id": "H1", "title": "…", "prose": "…", "prediction": "…", "falsified_by": "…", "derivation_from_network": ["N1", "E1"]}],
  "rejected_hypotheses": [{"statement": "…", "reason_rejected": "…"}],
  "conclusion": "…"
}
```

## SELF-CHECK (fix before output if any fail)

**Exhaustiveness (v0.3 — check these first):**

- [ ] E1 — Semantic trajectory: every stage has a named mechanism + an example + a stated increment? No under-split gap between adjacent stages?
- [ ] E2 — Network: every attested form is a node; every stage carries a resolvable `node_id` (trajectory ↔ network correspond one-to-one); cognates and conceptual systems present? **Is the graph connected — every node touching at least one edge, all nodes in one component?**
- [ ] E3 — Cross-disciplinary: every mediating station listed in order, each with its specific term; conceptual vs. genetic explicitly distinguished?
- [ ] E4 — Phonology: every change names a rule; variants listed; spelling/pronunciation tension addressed (or "no irregular change" replaced by a positive statement)?
- [ ] E5 — Register: concrete collocations named, each tied to the core opposition?
- [ ] E6 — Parallel branches: cognate branches listed with synchronic divergence?
- [ ] E7 — Hypotheses: every prediction/falsified_by states an evidence-source type + the data pattern that would settle it?

**Correctness (carried over from v0.2):**

- [ ] Every hypothesis has a falsification condition?
- [ ] `reconstruction.root` (when `present:true`) carries `falsification` — a concrete condition naming evidence type + source + form, **not** a soft never-firing phrase — and states **no** status or confidence?
- [ ] Every sound change names a law; every semantic shift names a mechanism?
- [ ] No confidence reported anywhere — no numbers, no `ESTABLISHED`/`HYPOTHESIZED`/`CONJECTURE` labels?
- [ ] No fabricated citations or years; unverified points marked `[unverified]`?
- [ ] No graph-theoretic metrics narrated (centrality/path/degree)?
- [ ] Prose introduces nothing absent from the structured blocks, and omits nothing the blocks declare?
- [ ] Edge types only from {G, M, B, C, R, S, P} or justified in `proposed_new_edge_types`?
- [ ] All conditional sections honestly set to `present:false` where the trigger does not fire?
- [ ] Every edge carries `id`, `mechanism`, and `interpretation` (with mechanism naming a law/tendency)?
- [ ] Every hypothesis carries `derivation_from_network` (array of node/edge ids, all resolvable)?
- [ ] `rejected_hypotheses` present, each with `statement` + `reason_rejected` (a satisfied falsification)?
- [ ] Node fields are `label`/`definition` (not `form`/`gloss`)?
- [ ] Exactly 14 top-level fields; no field renamed/added/omitted?
- [ ] Every dimension deepened to its natural extent (no dimension thin because I ran out of room; no padding)?

**v0.5 additions (the four gaps closed on 2026-10-30 — check every one):**

- [ ] **A1** — Every mediating station in `cross_disciplinary` appears in `stations` with a real `term` (not a description of a term)? If `present:false`, is the `reason` a bounded negative naming the traditions ruled out and the form the word *would* have had?
- [ ] **A2** — Every register named in `cross_disciplinary` (title or station language) has at least one actual collocation or lexeme from that register in the prose?
- [ ] **A3** — Does any stage need "or"/"and" to state what it does? If yes, it is two stages — split. Did I merge two independently attested senses? If yes, have I stated why the record cannot separate them? And does every split-out stage pass the independently-attestable test (no reconstructed forms standing in as stages)?
- [ ] **A4** — If `sentence_function.status` is `write`, are there four labelled headings (mitigation/face, self-repair/postposed, negation/interrogation, turn-initial), each answered or explicitly declared empty?
- [ ] **B1** — Have I left all centrality/path/weight claims out of the JSON (they are computed from the edge list downstream)?
