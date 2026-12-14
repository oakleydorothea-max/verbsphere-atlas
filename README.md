# VerbSphere Atlas — MVP

A generation pipeline that makes an LLM **propose its own etymological hypotheses**, and state for each one **what supports it** and **what would falsify it**.

The product is not a dictionary. It is a set of *checkable claims*, written in the shape of a short paper.

---

## What problem it targets

Dictionaries give you the conclusion (`actually < Latin actualis`) and nothing else: no reasoning, no indication of where the reasoning could be wrong.

The bet behind this project: **the value of an LLM is not that it is more accurate than a dictionary — it is that it can lay evidence from several disciplines side by side at once**: sound laws, the dating of attestations, cross-linguistic parallels, typology, semantic drift. And it can put forward hypotheses that *nobody has written down*, but that could be tested.

So the acceptance criteria are not accuracy. They are:

1. Every hypothesis is labelled with **what holds it up** (sound change / morphology / semantic drift / cross-linguistic parallel / pure association);
2. Every hypothesis states **its own falsification condition** (what finding would make it collapse);
3. Blatant defects — internal contradiction, inverted chronology, forms that do not fit — must not appear on the page.

**Criterion 3 is only half done** (see "What is not done" below).

## What it is not

- Not a dictionary, and no replacement for any reference work;
- Not "OED for AI": there is no online verification and no human review;
- Nothing here **may be cited as fact**. It is a list of testable guesses.

---

## What is done

| Component | What it does | Status |
|---|---|---|
| Gate `src/generator/gate.py` | Decides **how many trees** a spelling needs: homographs of different origin (bank river / bank finance) are split, polysemy (head) is kept as one. The criterion is "how many entries would a dictionary print" | v0.3; 13-word targeted test 13/13 (single sample — not a statistical result) |
| Generation `src/generator/` | schema 0.3 + prompt v0.6-NOLEAK: forbidden to cite a dictionary entry or page it has not actually seen; output is a fixed 14-section paper | Runs; measured at ≈¥0.26 per word on deepseek-flash |
| Validator | Graph must be connected, cross-disciplinary stations must be named, forms must concatenate with their parent node, no fractional confidence | On failure the model is sent back to rewrite; three failures and nothing is published |
| Model evaluation `src/evalfix/` | A judge model marks errors → a single model applies point fixes → re-render + validate | In the pipeline, optional |
| Display `src/display/paper.py` | Single-file HTML paper, opens offline | See `demo/` |

## What is not done (do not be misled by the demo)

- **Defect removal**: only the formal layer is partly done — the validator checks connectivity, naming, and form concatenation; there is also a standalone tool `src/checks/form_errors.py` that scans afterwards for edges pointing at missing nodes, inverted chronology, forms that do not fit, and broken stage numbering (pure code, ¥0; on 6 deliberately injected defects it caught 6/6). **"Content that contradicts the world" and "internal contradiction" are not detected.**
- **Confidence bands**: one version was attempted and abandoned — the model would invent "that is what OED says" from memory. There are now **no scores and no solid/dashed lines**, only one sentence saying what holds the hypothesis up.
- **Online verification**: none at all. Every claim comes from the model's own knowledge.
- **Human review**: none.

---

## File map

```
src/generator/     gate + generation + validation
src/evalfix/       model evaluation (judge → point fixes)
src/repair/        repairing broken polysemy chains
src/checks/form_errors.py  post-hoc formal check (no model calls, ¥0)
src/display/       paper-style HTML rendering
src/network_metrics.py  layering / centrality / paths over the formal network (deterministic, no model calls)
src/run_pipeline.py     one command: gate → generate → validate → evaluate → render
spec/              prompts (including v0.6-NOLEAK), schema, structure contract
demo/actually.html        one finished article (~93k characters)
demo/window.html          another finished article
demo/pipeline_window.html end-to-end visualisation (input and output of every step laid open)
```

The HTML in `demo/` is **self-contained**: double-click and it opens, no network needed.

**Left out on purpose.** An earlier design (schema 6.2, a web app, a separate story-engine prompt, sample words generated back then) is not in this repository: it no longer matches what runs, and its sample data was written in Chinese. The two oldest article-prompt documents are kept for provenance under `spec/archive/`.

**Language.** Everything in this repository is English, including the prompts actually sent to the judge / merge / fixer / evidence models (`src/evalfix/prompt_judge.md`, `src/condeval/prompt_evidence.md`, and the two system prompts in `src/evalfix/run.py`). The one Chinese pattern left in the code is a backwards-compatible branch in `src/evalfix/mapref.py` (`_REF_CHAIN_STEP`), which still recognises the `§4–8 第N站` wording used by reports produced before the translation; new reports write `§4–8 station 3` and take the English branch.

Two known consequences of that translation, both verified by a real end-to-end run on the same article: the parser reads straight and curly double quotes as well as the older `「…」` form, and `§number` / `E·N` entity ids are still what the reports are keyed on.

## How to run

```bash
pip install -r requirements.txt
export DEEPSEEK_API_KEY=...        # or any OpenAI-compatible endpoint, see src/generator/smoke_v03.py
python3 src/run_pipeline.py --words window --dry-run   # costs nothing, walks the flow
python3 src/run_pipeline.py --words window             # a real run
```

⚠️ Honest note: **this has never been installed from scratch on a clean machine.** You may have to add a couple of packages on top of `pip install`. You supply your own API key; the repository contains no keys.

## Known issues

1. **Single-model blind spot**: when generation and evaluation use the same model, it cannot find its own mistakes. A cheaper judge was tested at ≈¥0.14 per word; the quality comparison has not been done.
2. **No verifier**: math and code tasks can be checked by a compiler. Etymology has nothing of the kind — that, not the prompt, is the root reason costs cannot be pushed down.
3. **Output drifts**: the same prompt, run at different times, yields different section counts and levels of detail (one observed case: "stage count went from 10 to 4").
4. **Typesetting**: the display layer imitates an English-language paper (running head, section numbering, hanging indents). It is a look, not a journal template — it follows no particular style guide.

## Licence

Code is MIT (see `LICENSE`). The articles in `demo/` are model-generated text, **not guaranteed to be factually correct** — please do not cite them as a source.

---

*This repository is an MVP. It stops at "it can generate, and it is readable". Its main value is probably not the conclusions but the format: **every hypothesis has to state how it could be refuted**.*
