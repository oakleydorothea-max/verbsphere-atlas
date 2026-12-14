# VerbSphere JSON Schema v0.3
# research-article form (the output format of the generation layer)

> Supersedes: the "word biography" form of `schema-v6.2.md` (v6.2 was `story.narrative.cards`; v0.3 is the research-article form — same idea, different skeleton)
> Companions: `STRUCTURE-CONTRACT-v0.3.md`, `GENERATION-PROMPT-v0.3.md`
> Core: **the JSON is the only truth**; prose blocks and structured blocks live in one object; the article is rendered deterministically from this JSON.

---

## 0. Design principles

1. One JSON carries both **prose blocks** (Diachronica-toned text, so the writing survives) and **structured blocks** (nodes / edges / stages / hypotheses, so the format and computability survive).
2. The structured blocks are ground truth; the prose is their commentary, and the two must agree (enforced by the prompt).
3. Generation can be batched: fields are filled in the order of `STRUCTURE-CONTRACT §5`, and a field that has been frozen may not be changed by a later step.
4. Rendering is deterministic: `graph` / `metrics` are **not** in the JSON — the renderer or a script derives them from `network.edges`.

## 1. Top-level fields

| Field | Type | Required | Notes |
|---|---|---|---|
| `$meta` | object | yes | entry metadata |
| `abstract` | string | yes | abstract prose (generated last, displayed first) |
| `object_of_reconstruction` | object | yes | §1 |
| `evidence_scope_certainty` | object | yes | §2 |
| `reconstruction` | object | yes | §3–8 (root + chain) |
| `cross_disciplinary` | object | yes | §5 (may be present:false) |
| `borrowing_transmission` | object | yes | §7 (may be present:false) |
| `phonology_orthography` | object | yes | §10 (may be present:false) |
| `semantic_trajectory` | object | yes | §9 (may be present:false) |
| `network` | object | yes | §11 (the map itself) |
| `collateral_family` | object | yes | §12 (may be present:false) |
| `hypotheses` | array | yes | §13 (any number of entries; 0 is legal) |
| `rejected_hypotheses` | array | yes | §13a (rejected hypotheses + why) |
| `conclusion` | string | yes | §14 |

## 2. Field details

### `$meta`
```json
{ "schema_version": "0.3", "word": "actually", "pos": "adverb", "language": "English", "generated_at": "2026-08-26T00:00:00Z", "mode": "one-shot" }
```
- `mode`: `one-shot` or `batch`.
- `sense_id` / `parent_word` (**reserved placeholders, not filled during the MVP**): after a homonymy split, when each sense gets its own JSON, these link "sense → parent word". The unit mapping (one word nesting several senses vs one file per sense) is still undecided (see the parent question in §9.5 of the direction document and the E placeholder in TODO P0); the field names are fixed, the structure is not.

### `object_of_reconstruction`（§1）
```json
{ "functions": ["actuality", "counterexpectation", "correction", "..."], "prose": "..." }
```
- `functions`: the list of distinguishable core functions / senses of the word (corresponding to items 1–7 in §1 of the sample).

### `evidence_scope_certainty`（§2）
```json
{ "prose": "...", "backbone_summary": "PIE *h₂eǵ- → Latin agere → actus → actualis → French/Anglo-French actuel → English actual + -ly" }
```
- `backbone_summary`: the trunk chain in one sentence (optional; used in the abstract and in displays).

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
- `root.present:false` when there is no ancestral root (a modern coinage).
- `chain` is an ordered array, earliest to present; `mechanism` must be named (a sound law or a typological tendency).
- `chain[].from` is required and non-empty: it points at the source form or language of that stage's form. If the source genuinely cannot be reconstructed (usually the first stage), write an explicit statement of uncertainty (e.g. `uncertain origin`, `Pre-Greek or uncertain origin`); an empty string is forbidden — an empty string cannot distinguish "honestly uncertain" from "forgot to fill it in".
- **`root.falsification` (required when `present:true`)**: the **falsification condition** for that root — "what evidence would make this root untenable".
  - **Why the trunk root gets a card too**: the most load-bearing claim in the article is "the root of this word is X", and historical reconstruction has no final judge. Giving the root a falsification condition turns the root from a **belief** into a **bet** — testable, refutable, treated the same as an optional hypothesis instead of being exempt from checks.
  - **Isomorphic with §13**: `hypotheses[].falsified_by` (🟡 condition written, not yet met) and `rejected_hypotheses[].reason_rejected` (🔴 condition already met) are the same mechanism attached to optional hypotheses; `root.falsification` is the same mechanism attached to the **trunk root**. The three are one card in three positions.
  - **Condition only, no status (layer ruling, 2026-10-03)**: this field is the generation layer's job — the condition itself, frozen together with `root`. Whether the condition **has been met** is the job of the **evaluation layer / validator** and is **not written into this JSON** (same iron rule as "confidence is computed by the evaluation layer; the model never reports it").
  - **Anti-performance ban (against Goodhart)**: no soft phrasing that can never trigger (e.g. "if new evidence appears, this root should be revisited"). The condition must be specific down to **evidence type + source + form**. If you cannot write a specific condition, the "root" does not yet deserve to be called a root.

### `cross_disciplinary`（§5, conditional）
```json
{ "present": true,
  "stations": [ { "language": "Greek", "term": "ἐνέργεια", "gloss": "activity, actuality", "event": "…" } ],
  "blocks": [ { "title": "The Greek–Latin philosophical interface", "prose": "..." } ] }
```
- When `present:false`, give `reason`; `reason` must be a **negative conclusion with a stated scope** (name which traditions were excluded, and what the form would have looked like in that language had it passed through) — 2026-10-30 A1.
- 🆕 `stations` (added 2026-10-30; **required and non-empty** when `present:true`, from v0.5-gaps on):
  each item = one intermediate station, all four fields required — `language` (language or tradition) · `term` (the actual word form in that language, transliterated; original script where necessary) · `gloss` (what it means there) · `event` (what happened there: calque / borrowing / narrowing / terminologisation / re-Latinisation).
  **A station with no word form is a station that was not found**: write it in prose as a gap; it must not enter `stations`.
  The validator reports **error** for "missing stations / missing field" (hard assertion C1).

### `borrowing_transmission`（§7, conditional）
```json
{ "present": true, "prose": "..." }
```

### `phonology_orthography`（§10, conditional）
```json
{ "present": true, "prose": "..." }
```

### `semantic_trajectory`（§9, conditional）
```json
{
  "present": true,
  "stages": [ { "id": "S1", "label": "in act, in operation", "node_id": "N15", "prose": "..." } ],
  "sentence_function": { "status": "write", "prose": "..." }
}
```
- `stages[].node_id` (added in v0.3, required): the id of the corresponding `network.nodes[]` node. Trajectory and network must correspond **one to one** (a bijection) — every stage points at one node, and every semantic node is pointed at by one stage. This is the explicit implementation of E2 ("trajectory ↔ network correspondence"); the first v0.3 draft aligned them by node `type` name, but the type vocabulary is unstable — `semantic stage` / `semantic_stage` / `lexeme` / `conceptual_system` all coexisted, so counting was unreliable; hence explicit `node_id` references.
- `sentence_function.status`: `write` / `na` / `weakened` (the three states of contract §4).
  - For `na`, give `reason` (one line); for `weakened`, the prose is halved.

### `network`（§11, the map itself, frozen at step 1）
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
- Suggested `nodes[].type` values: `reconstructed root` / `cognate` / `inherited verb` / `derivative` / `conceptual node` / `borrowing` / `semantic node` / `pragmatic node` / `discourse node` / `phonological node` (not closed; descriptive types are allowed).
- `edges[].type`: a single type or a compound (`C/R`); **no numeric weight and no confidence field** (confidence is computed by the evaluation layer).
- `edges[].id`: globally stable edge ids (`E1`, `E2`, …), stable across generation runs and across renders; both node ids and edge ids can be referenced by `hypotheses[].derivation_from_network`.
- `edges[].mechanism` (new, required, the same kind of thing as `chain[].mechanism`): name the mechanism or process **by which** the change happened. A sound change must name a sound law or process (e.g. *yod coalescence*, *palatalization*, *Verner's law*); a semantic change must name a typological tendency or mechanism (e.g. *pragmaticalization*, *semantic broadening*, *calquing*, *analogical reinforcement*). Empty phrases are forbidden ("the sound changed", "the meaning changed").
- `edges[].interpretation` (kept, tightened): the **relational reading** of this edge inside the etymological narrative — one plain sentence saying that source and target stand in the relation named by type, and what that specifically amounts to (e.g. "Latin inherited the PIE root by regular descent", or "a calque loaded Greek *energeia* onto Latin *actus*"). It is the narrative unfolding of mechanism and introduces no process that mechanism does not mention.
- **The yardstick that separates them**: interpretation answers **"what is this edge"** (a relational, nominal judgement); mechanism answers **"how did it happen"** (a process, nameable in the literature). When type itself already names the mechanism completely (e.g. a P edge = "yod coalescence"), mechanism may be equivalent to it; interpretation must still be written independently as a relational statement.

### `collateral_family`（§12, conditional）
```json
{ "present": true, "members": ["act", "action", "active", "..."], "prose": "..." }
```

### `hypotheses`（§13, required, any number of entries, 0 is legal）
```json
[
  { "id": "H1", "title": "Negative/interrogative clauses were privileged bridging contexts",
    "prose": "...", "prediction": "...", "falsified_by": "...",
    "derivation_from_network": ["N2", "E3"] }
]
```
- `derivation_from_network`: type = `array<string>` (a list of ids). Elements may be **node ids** (e.g. `"N2"`) or **edge ids** (e.g. `"E3"`), naming the network skeleton the hypothesis is derived from. The renderer or a script checks that every id exists in `network.nodes` or `network.edges`.
- **No lower bound on the count**: 0 hypotheses is legal — for a word with no falsifiable hypothesis, `hypotheses` is an empty array. Never invent hypotheses to fill a quota.

### `rejected_hypotheses`（§13a, required）
```json
[
  { "statement": "A folk-etymological derivation from act 'to do', appealing to surface form",
    "reason_rejected": "..." }
]
```
- `statement`: the rejected hypothesis itself (mainstream, minority, folk etymology — anything that was rejected must be listed).
- `reason_rejected`: the statement that **the falsification condition of that hypothesis has been met by the evidence** — i.e. its `falsified_by` has triggered, and that is why it is rejected. Semantically isomorphic with `falsified_by` for open hypotheses in §13: a falsification that has already been satisfied. Rejection without evidence is forbidden ("scholarship does not accept it", "it feels wrong").

### `conclusion`（§14）
```json
"..."
```

## 3. Reference JSON skeleton (the actually example, word-agnostic)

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

## 4. Render mapping (JSON → article, deterministic)

| Article section | JSON source | How it is rendered |
|---|---|---|
| Abstract | `abstract` | at the top, plain text |
| §1 | `object_of_reconstruction` | functions rendered as a list + prose |
| §2 | `evidence_scope_certainty` | prose + backbone formula |
| §3 | `reconstruction.root` | form/gloss + prose + **Falsified-by (`root.falsification`)** |
| §4–8 | `reconstruction.chain` | one block per chain step + prose |
| §5 / §7 / §10 / §12 | the respective conditional objects | omitted entirely when present:false |
| §9 | `semantic_trajectory` | stages rendered as subsections + sentence_function; each stage linked by `node_id` to the §11.1 node table |
| §11.1 | `network.nodes` | rendered as a node table |
| §11.2 | `network.edge_types_used` | rendered as edge type definitions |
| §11.3 | `network.edges` | rendered as an edge table (no numeric weight column) |
| §11.4 | `network.edges` → graph | **drawn by the renderer** |
| §11.5 | `network.edges` → metrics | **computed by a script** |
| §13 | `hypotheses` | each rendered as Hypothesis + Prediction + Falsified-by + Derivation-from-network |
| §13a | `rejected_hypotheses` | each rendered as Rejected + Reason-rejected |
| §14 | `conclusion` | plain text |
