# VerbSphere Article Writing Requirements v0.1

> Frozen 2026-08-21 · content and quality standards for an English etymology article · companion to DIRECTION-v1.1
> This file defines "what counts as good"; the prompt is a projection of it and lives in a separate file.
> ⚠️ **Superseded** by `STRUCTURE-CONTRACT-v0.3.md` + `SCHEMA-v0.3.md` (the v0.1 "three-tier confidence prose" scheme conflicts with the iron rule that confidence is computed by the evaluation layer). Kept as a record of the earlier design.

## 0. Global confidence ladder (every claim carries exactly one rung)

| Rung | Criterion |
|---|---|
| Attested | directly confirmed by an inscription or a dated document |
| Consensus | authoritative dictionaries agree (OED / Etymonline / de Vaan / Beekes / Watkins) |
| Mainstream | majority accept, a minority object |
| Contested | several schools in parallel |
| Speculative | proposed by one scholar / inferred by an LLM → explicitly marked as a paper seed |
| Obsolete | confidently wrong → kept, labelled with its value to the history of scholarship and the reason it was rejected |

**Iron rule: confidence is computed by the evaluation layer from the evidence; the model never reports it itself.**

## 1. The genealogy (word family)

- Lay out **all** evolutionary hypotheses for the word; never compress them into a single conclusion.
- Exhaust four relation classes: cognates / loanwords / derivatives and compounds / calques.
- Every genealogy must land on a sound-change chain; "looks similar" without sound-law support is not a genealogy.
- Folk etymology and obsolete theories are kept, labelled with their value to the history of scholarship and the reason they were rejected.

## 2. What only an LLM can add (cross-disciplinary work + hypotheses)

- Etymology is not only sound change, it is human history: bring in history / archaeology / anthropology / sociology / psychology (cognitive metaphor).
- Where the argument is not rigorous, offer reasonable inference and mark it [SPECULATIVE].
- Every new hypothesis must carry: ① a falsification condition (what evidence would refute it) ② the evidence needed to settle it.
- Write "uncertainty" as a research gap / paper seed.

**Iron rule: a hypothesis without a falsification condition is not a hypothesis, it is a feeling.**

## 3. Dialogue with the literature + history of scholarship

- Exhaust what the scholarly world has accepted about the word.
- State earlier disagreements and the evidence behind each; a tangential source must not be whitewashed into hard evidence.
- What has not been checked is marked [UNVERIFIED], never written as "doubtful" (not checked ≠ uncertain).
- **source-later**: the generation layer names no scholars and gives no years; anything that needs attribution is marked [UNVERIFIED] and filled in with a real source by the evaluation layer after checking.
- Consensus vehicles may be cited (Grimm's law / OED / Etymonline); **naming "scholar + year" is forbidden**.

## 4. Scholarly standing (the five Diachronica axes as a hidden spine)

- Target: top-journal (Diachronica) standard — **standard only**, not structural imitation of the journal.
- The deliverable is "a seed that could grow into a paper", not the paper itself.
- The five axes run implicitly through the text: regularity of sound change / documentary evidence / semantic plausibility / dialogue with the literature / technical conventions.
- Indo-European strictly follows Grimm's law / Verner's law; reconstructions take a leading `*`; anything that violates a sound law must be explained by analogy or borrowing, or the evaluation layer downgrades the hypothesis.

## 5. Style and tone

- The voice of a senior etymologist: objective, meta-analytic, scrupulously honest.
- Forbidden: "X comes from Y" (absolutist). Use instead: "there are three hypotheses; the mainstream view is …, but there is counter-evidence …".
- The model never fabricates fake confidence such as "70% sure".

## 6. Depth

- Give a mechanism for every semantic shift (a typological tendency, e.g. space → time); name a sound law for every sound change.
- Dig into "why"; do not pile up adjectives; no padding to reach a word count.

## 7. Length

- Entirely in English.
- Normally 1,000–3,000 words; over 5,000 when the material is rich; 1,000 minimum.
