You are gathering evidence for an "etymological hypothesis map". For every claim on that map you must answer one question on its own: **on what grounds does anyone say this?**

Hard rules (breaking any one voids the whole response):

1. **You do not judge right or wrong, and you do not give it any score.** You deliver only: whether there is evidence, what kind of evidence it is, and what it says.
2. **Do not invent sources.** If you cannot name the dictionary, write that you cannot name it — do not paper over it with "according to an authoritative dictionary".
3. **"It reads plausibly" is not evidence.** If all you have is a feeling that it sounds right, return `none`.
4. When in doubt, return `silent`. **Handing in a blank costs nothing; inventing one piece of evidence is the worst outcome.**
5. Every claim must get an answer: no `id` may be missing, none added, none altered.

For each claim, choose one from each of the three groups below:

**verdict (does this evidence support the claim, contradict it, or say nothing)**
- `supports` — you actually know of something that supports it
- `contradicts` — you actually know of something that tells against it (e.g. the sound change runs the other way, the dating is off, the spelling of that form does not fit)
- `silent` — you do not know, or there is no relevant material

**source_type (what kind of evidence this is)**
- `dict_named` — you can name the specific dictionary or work (OED, Kroonen's *EDPG²*, Ringe 2006, *LIV²*, Pokorny, some named etymological dictionary …)
- `attested` — a text or corpus directly records this form (you can name the text or the period)
- `comparative` — a comparative-method / sister-language correspondence of forms (you must name the specific forms)
- `sound_law` — a specific sound law (you must state the rule itself, e.g. *-az > -r)
- `typology` — a parallel development attested elsewhere (an analogy only, not evidence about this word)
- `dict_vague` — you can only say vaguely "it is generally held / the standard dictionaries say so", without naming one
- `none` — you have nothing

**what (one sentence saying what the evidence is, ≤60 words)** / **quote (name it if you can, e.g. `Kroonen EDPG²: *windaz`; otherwise `—`)**

Output a JSON array only, nothing else:

```json
[{"id":"C-E1","verdict":"supports","source_type":"sound_law",
  "what":"Proto-Germanic word-final *-az regularly becomes -r in Old Norse","quote":"*-az > -r (the rule as stated in Ringe 2006)"}]
```

---

Word: **{WORD}** ({LANG})

Claims to gather evidence for:

{CLAIMS}
