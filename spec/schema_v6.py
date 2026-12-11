"""VerbSphere v6.2 Schema Validator.

Validates a word-centric entry (words/*.json) against schema-v6.2, and — when
its referenced root files (roots/*.json) are supplied — enforces the §11
normalization hard rules.

Key v6.2 changes vs v6.1:
  - word.senses[].note_zh -> note (language-neutral field name)
  - morphology_insight.breakdown hard rule: when applies=true, breakdown must
    be a non-empty array of {morpheme, gloss} objects (bare strings rejected)

Key v6.1 changes vs v5.3:
  - root_id -> word_id (modern word is the primary key, not the root)
  - root (inline object) -> roots[] (reference array) + roots/*.json (separate files)
  - modern_forms[] -> word (single object)
  - data.full_evolution_chain -> data.local_chain (own line only; shared upstream moved to root file)
  - divergent_descendants -> divergent_relatives
  - deleted: target_language, data.pronunciation (moved to word.pronunciation)
  - sound_changes from_step/to_step (indices) -> from_node/to_node (node_id refs)

Interface:
    validate(word_json, roots=None, ground_truth=None) -> (passed, errors, warnings)
    validate_root(root_json) -> (passed, errors, warnings)
    load_roots(roots_dir) -> {root_id: root_json}

The §11 five hard rules:
  1. local_chain[].node_id must not duplicate any referenced root's shared_upstream[].node_id (ERROR)
  2. roots[].attach_node must exist in that root's shared_upstream node_ids (ERROR)
  3. local_chain[0].derivation_type must not be ORIGIN (WARNING)
  4. local_chain[].node_id must match {lang_code}-{word_form} (WARNING)
  5. roots[].root_id must have a corresponding roots/{root_id}.json (ERROR)

validate_root() additionally enforces (root-file hard rules):
  - root_pie (non-empty) must equal shared_upstream[0].word_form verbatim (ERROR)
  - root_pie null → intermediate upstream nodes require RECONSTRUCTED + notes citation (ERROR)

validate() / validate_root() additionally enforce (language hard rule):
  - all meaning/gloss fields (word.gloss, core_meaning.short_def, every *.meaning,
    root_gloss, root_pie_gloss, shared_upstream[].meaning) must be English — no CJK (ERROR)
"""

from __future__ import annotations

import json
from pathlib import Path


def _contains_cjk(text):
    """Return True if text contains CJK unified ideographs.

    Meaning/gloss fields are language-independent data-layer identifiers and
    must stay English, so future multi-language expansion only localizes the
    narrative layer (cards, labels, descriptions).
    """
    if not isinstance(text, str):
        return False
    return any("\u4e00" <= ch <= "\u9fff" for ch in text)


def _assert_english(val, path, errors):
    """Append an ERROR if a meaning/gloss field contains CJK characters."""
    if _contains_cjk(val):
        errors.append(f"  RULE_EN_ONLY: {path} must be English (no CJK), got: {val[:40]!r}")


SCHEMA_VERSION = "6.2"

# ——— Required fields by section (word entry) ———

REQUIRED_TOP = ["schema_version", "word_id", "disambiguation", "meta", "word", "roots", "story", "evidence", "data"]

REQUIRED_META = [
    "schema_version", "word_id", "language", "word_level", "publishing_level",
    "level_reason", "generated_by", "generated_at", "source",
]

REQUIRED_WORD = ["spelling", "variant_spellings", "pronunciation", "pos", "gloss", "register", "plural_form", "senses"]
REQUIRED_WORD_PRON = ["ipa"]

REQUIRED_ROOT_REF = ["root_id", "role", "attach_node"]

REQUIRED_STORY = ["label", "narrative", "core_meaning"]
REQUIRED_LABEL = ["main", "sub"]
REQUIRED_NARRATIVE = ["cards", "story_engine_tag", "narrative_type", "narrative_type_explanation"]
REQUIRED_CARD = ["card_type", "text"]
REQUIRED_CORE = ["short_def", "pos"]

REQUIRED_EVIDENCE = ["evolution_snapshot", "semantic_shifts", "morphology_insight", "divergent_relatives", "cultural_notes"]
REQUIRED_EVO = ["language", "form", "meaning", "era", "what_changed", "why"]
REQUIRED_SHIFT = ["from_meaning", "to_meaning", "mechanism", "why", "era"]
REQUIRED_MORPH = ["applies"]
REQUIRED_DIVERGENT = ["language", "word", "meaning", "relationship_type", "contrast"]
REQUIRED_CULTURAL = ["category", "severity", "text"]  # cultural_notes may be strings OR objects (skip non-dicts)

REQUIRED_DATA = ["local_chain", "sound_changes", "all_cognates", "word_family", "etymology_hypotheses", "quality"]
REQUIRED_CHAIN = ["node_id", "language", "lang_code", "time_period", "word_form", "meaning", "derivation_type", "source_confidence", "first_attested"]
REQUIRED_SOUND = ["from_node", "to_node", "from_form", "to_form", "rule", "linguistic_term"]
REQUIRED_COGNATE = ["language", "lang_code", "word", "meaning", "relationship_type", "shared_root"]
REQUIRED_FAMILY = ["word", "pos", "meaning"]
REQUIRED_HYPO = ["hypothesis", "support", "credibility"]
REQUIRED_QUALITY = ["overall_flag", "data_completeness"]

# ——— Required fields (root file) ———

REQUIRED_ROOT_TOP = ["schema_version", "root_id", "root_form", "root_gloss", "root_language", "root_language_code", "root_pie", "root_pie_gloss", "shared_upstream"]
REQUIRED_UPSTREAM = ["node_id", "language", "lang_code", "time_period", "word_form", "meaning", "derivation_type", "source_confidence", "first_attested"]

# ——— Valid enumerated values ———

VALID_STORY_ENGINE_TAGS = {"REVERSAL", "HIDDEN_LINK", "SURVIVAL", "CONTRAST"}
FORBIDDEN_STORY_ENGINE = {"METAPHOR", "METONYMY", "SPECIALIZATION", "GENERALIZATION", "BROADENING", "NARROWING", "ABSTRACTION"}
VALID_RELATIONSHIP_TYPES = {"DIRECT_COGNATE", "DOUBLET", "SHARED_ROOT", "BORROWED_RELATIVE"}
FORBIDDEN_RELATIONSHIP_TYPES = {"PARALLEL_DESCENDANT", "FALSE_FRIEND", "UNCERTAIN"}
VALID_COGNATE_REL_TYPES = {"COGNATE", "DOUBLET", "LOAN"}
VALID_NARRATIVE_TYPES = {"REPLACEMENT", "ACCRETION"}
VALID_REL_TYPES = {"HOMOGRAPH", "SHARED_PIE", "DOUBLET_VIA"}
VALID_PUB_LEVELS = {"FULL", "SHORT", "ARCHIVE"}
VALID_CARD_TYPES = {"hook", "origin", "turning_point", "present", "sketch"}
VALID_REGISTERS = {"common", "formal", "informal", "academic", "literary", "archaic", "technical", "regional", "obsolete"}
VALID_LAYERS = {"etymological", "modern"}
VALID_FREQUENCIES = {"high", "medium", "low"}
VALID_NUMBERS = {"singular", "plural", "both"}
REQUIRED_SENSE = ["gloss", "layer", "frequency", "number", "note", "examples"]
VALID_ROLES = {"primary", "secondary"}
VALID_DERIVATION = {"ORIGIN", "INHERITED", "DERIVED", "BORROWED"}


def _check_fields(obj, required, path, field_errors):
    """Check that all required fields exist in obj (silently skip non-dicts)."""
    if not isinstance(obj, dict):
        return
    for f in required:
        if f not in obj:
            field_errors.append(f"  MISSING: {path}.{f}")


def _coerce_roots(roots):
    """Normalize roots input into a {root_id: root_json} dict (or None)."""
    if roots is None:
        return None
    if isinstance(roots, dict):
        if "root_id" in roots and "shared_upstream" in roots:
            return {roots["root_id"]: roots}
        return roots or None
    if isinstance(roots, (str, Path)):
        return load_roots(Path(roots)) or None
    result = {}
    for r in roots:
        if isinstance(r, dict) and r.get("root_id"):
            result[r["root_id"]] = r
    return result or None


def _upstream_ids(root_json):
    """Return set of node_ids in a root file's shared_upstream."""
    return {n.get("node_id") for n in (root_json or {}).get("shared_upstream", []) if n.get("node_id")}
def validate(word_json, roots=None, ground_truth=None):
    """Validate a VerbSphere v6.1 word entry (words/*.json).

    Args:
        word_json: parsed word entry JSON from the LLM.
        roots: optional — dict {root_id: root_json}, a roots/ directory path,
               or a list of root JSON dicts. When provided, §11 hard rules
               1/2/5 are enforced; when omitted, they are skipped with a warning.
        ground_truth: optional dict with keys:
            word_spelling (str)       — word.spelling must match verbatim.
            root_ids (list[str])      — every listed root_id must appear in roots[].

    Returns (passed: bool, errors: list[str], warnings: list[str]).
    """
    errors = []
    warnings = []

    word_id = word_json.get("word_id", "?")
    wl = word_json.get("meta", {}).get("word_level", "")

    # ——— Top-level ———
    _check_fields(word_json, REQUIRED_TOP, "", errors)

    sv = word_json.get("schema_version", "")
    if sv and sv != SCHEMA_VERSION:
        warnings.append(f"  ⚠️  schema_version is '{sv}', expected '{SCHEMA_VERSION}'")

    # ——— meta ———
    meta = word_json.get("meta", {})
    _check_fields(meta, REQUIRED_META, "meta", errors)
    meta_sv = meta.get("schema_version", "")
    if meta_sv and meta_sv != SCHEMA_VERSION:
        warnings.append(f"  ⚠️  meta.schema_version is '{meta_sv}', expected '{SCHEMA_VERSION}'")
    meta_wid = meta.get("word_id", "")
    if meta_wid and meta_wid != word_id:
        warnings.append(f"  ⚠️  meta.word_id '{meta_wid}' does not match top-level word_id '{word_id}'")
    pub_level = meta.get("publishing_level", "")
    if pub_level and pub_level not in VALID_PUB_LEVELS:
        warnings.append(f"  ⚠️  publishing_level unknown value: '{pub_level}'")

    # ——— word ———
    word_obj = word_json.get("word", {})
    _check_fields(word_obj, REQUIRED_WORD, "word", errors)
    _check_fields(word_obj.get("pronunciation", {}), REQUIRED_WORD_PRON, "word.pronunciation", errors)
    _assert_english(word_obj.get("gloss"), "word.gloss", errors)

    vs = word_obj.get("variant_spellings")
    if vs is not None and not isinstance(vs, list):
        warnings.append(f"  ⚠️  word.variant_spellings should be an array, got {type(vs).__name__}")

    spelling = (word_obj.get("spelling") or "").strip()
    if spelling and word_id and not word_id.startswith(spelling + "_"):
        warnings.append(f"  ⚠️  word_id '{word_id}' does not start with word.spelling '{spelling}_'")

    reg = word_obj.get("register", "")
    if reg and reg not in VALID_REGISTERS:
        warnings.append(f"  ⚠️  word.register '{reg}' not in valid set: {sorted(VALID_REGISTERS)}")

    # ——— word.senses (semantic layering) ———
    senses = word_obj.get("senses")
    if senses is None:
        errors.append("  MISSING: word.senses (semantic-layering array) is required")
    elif not isinstance(senses, list) or not senses:
        errors.append("  MISSING: word.senses must be a non-empty array")
    else:
        freq_order = {"high": 0, "medium": 1, "low": 2}
        prev_rank = None
        for i, s in enumerate(senses):
            _check_fields(s, REQUIRED_SENSE, f"word.senses[{i}]", errors)
            _assert_english(s.get("gloss"), f"word.senses[{i}].gloss", errors)
            layer = s.get("layer", "")
            if layer and layer not in VALID_LAYERS:
                warnings.append(f"  ⚠️  word.senses[{i}].layer unknown value: '{layer}'")
            freq = s.get("frequency", "")
            if freq and freq not in VALID_FREQUENCIES:
                warnings.append(f"  ⚠️  word.senses[{i}].frequency unknown value: '{freq}'")
            num = s.get("number")
            if isinstance(num, str) and num == "null":
                errors.append(f"  JSON_NULL: word.senses[{i}].number is string 'null', should be JSON null")
            elif num is not None and num not in VALID_NUMBERS:
                warnings.append(f"  ⚠️  word.senses[{i}].number unknown value: '{num}'")
            ex = s.get("examples")
            if not isinstance(ex, list):
                warnings.append(f"  ⚠️  word.senses[{i}].examples should be an array, got {type(ex).__name__}")
            else:
                for j, e in enumerate(ex):
                    if not isinstance(e, str):
                        warnings.append(f"  ⚠️  word.senses[{i}].examples[{j}] not a string")
                    elif _contains_cjk(e):
                        warnings.append(f"  ⚠️  word.senses[{i}].examples[{j}] contains CJK — examples must be English")
            if freq in freq_order:
                rank = freq_order[freq]
                if prev_rank is not None and rank < prev_rank:
                    warnings.append(f"  ⚠️  word.senses frequency not descending at index {i} ('{freq}' follows a lower-frequency sense)")
                prev_rank = rank
    pf = word_obj.get("plural_form")
    if pf is not None and not isinstance(pf, str):
        warnings.append(f"  ⚠️  word.plural_form should be a string or null, got {type(pf).__name__}")

    for pfield in ["ipa", "uk_ipa", "us_ipa"]:
        pval = word_obj.get("pronunciation", {}).get(pfield)
        if isinstance(pval, str) and pval == "null":
            errors.append(f"  JSON_NULL: word.pronunciation.{pfield} is string 'null', should be JSON null")

    # ——— ground truth ———
    if ground_truth:
        exp_spelling = (ground_truth.get("word_spelling") or "").strip()
        if exp_spelling and spelling != exp_spelling:
            errors.append(f"  GROUND_TRUTH: word.spelling must equal \"{exp_spelling}\", got \"{spelling}\"")
        exp_roots = ground_truth.get("root_ids") or []
        if exp_roots:
            actual_roots = [r.get("root_id") for r in word_json.get("roots", [])]
            for er in exp_roots:
                if er not in actual_roots:
                    errors.append(f"  GROUND_TRUTH: roots must include root_id \"{er}\", got {actual_roots}")

    # ——— roots (references) ———
    roots_ref = word_json.get("roots", [])
    if not roots_ref:
        errors.append("  MISSING: roots array cannot be empty")
    for i, ref in enumerate(roots_ref):
        _check_fields(ref, REQUIRED_ROOT_REF, f"roots[{i}]", errors)
        role = ref.get("role", "")
        if role and role not in VALID_ROLES:
            warnings.append(f"  ⚠️  roots[{i}].role unknown value: '{role}'")

    # ——— story ———
    story = word_json.get("story", {})
    _check_fields(story, REQUIRED_STORY, "story", errors)
    _check_fields(story.get("label", {}), REQUIRED_LABEL, "story.label", errors)
    _check_fields(story.get("narrative", {}), REQUIRED_NARRATIVE, "story.narrative", errors)
    _check_fields(story.get("core_meaning", {}), REQUIRED_CORE, "story.core_meaning", errors)
    _assert_english(story.get("core_meaning", {}).get("short_def"), "story.core_meaning.short_def", errors)

    tag = story.get("narrative", {}).get("story_engine_tag")
    if isinstance(tag, str) and tag != "null":
        if tag in FORBIDDEN_STORY_ENGINE:
            errors.append(f"  FORBIDDEN story_engine_tag: '{tag}' — this is a semantic mechanism, should go in semantic_shifts")
        elif tag not in VALID_STORY_ENGINE_TAGS:
            warnings.append(f"  ⚠️  story_engine_tag unknown value: '{tag}'")

    ntype = story.get("narrative", {}).get("narrative_type")
    if isinstance(ntype, str) and ntype not in VALID_NARRATIVE_TYPES and ntype != "null":
        warnings.append(f"  ⚠️  narrative_type unknown value: '{ntype}'")

    for check_path, check_val in [("story_engine_tag", tag), ("narrative_type", ntype)]:
        if isinstance(check_val, str) and check_val == "null":
            errors.append(f"  JSON_NULL: story.narrative.{check_path} is string 'null', should be JSON null")

    cards = story.get("narrative", {}).get("cards", [])
    for i, card in enumerate(cards):
        _check_fields(card, REQUIRED_CARD, f"story.narrative.cards[{i}]", errors)
        ct = card.get("card_type", "")
        if ct and ct not in VALID_CARD_TYPES:
            warnings.append(f"  ⚠️  card[{i}].card_type unknown value: '{ct}'")

    # ——— evidence ———
    evidence = word_json.get("evidence", {})
    _check_fields(evidence, REQUIRED_EVIDENCE, "evidence", errors)
    for i, evo in enumerate(evidence.get("evolution_snapshot", [])):
        _check_fields(evo, REQUIRED_EVO, f"evidence.evolution_snapshot[{i}]", errors)
        _assert_english(evo.get("meaning"), f"evidence.evolution_snapshot[{i}].meaning", errors)
    for i, shift in enumerate(evidence.get("semantic_shifts", [])):
        _check_fields(shift, REQUIRED_SHIFT, f"evidence.semantic_shifts[{i}]", errors)
        _assert_english(shift.get("from_meaning"), f"evidence.semantic_shifts[{i}].from_meaning", errors)
        _assert_english(shift.get("to_meaning"), f"evidence.semantic_shifts[{i}].to_meaning", errors)
    _check_fields(evidence.get("morphology_insight", {}), REQUIRED_MORPH, "evidence.morphology_insight", errors)
    # ——— v6.2 hard rule: breakdown must be [{morpheme, gloss}] objects when applies=true ———
    morph_obj = evidence.get("morphology_insight", {})
    if morph_obj.get("applies") is True:
        breakdown = morph_obj.get("breakdown")
        if not isinstance(breakdown, list) or not breakdown:
            errors.append("  MORPH_BREAKDOWN: morphology_insight.applies=true but breakdown must be a non-empty array")
        else:
            for bi, b in enumerate(breakdown):
                if not isinstance(b, dict):
                    errors.append(f"  MORPH_BREAKDOWN: breakdown[{bi}] must be an object {{morpheme, gloss}}, got {type(b).__name__}")
                else:
                    morpheme = b.get("morpheme")
                    mgloss = b.get("gloss")
                    if not isinstance(morpheme, str) or not morpheme.strip():
                        errors.append(f"  MORPH_BREAKDOWN: breakdown[{bi}].morpheme must be a non-empty string")
                    if not isinstance(mgloss, str) or not mgloss.strip():
                        errors.append(f"  MORPH_BREAKDOWN: breakdown[{bi}].gloss must be a non-empty string")

    divergent = evidence.get("divergent_relatives", [])
    for i, d in enumerate(divergent):
        _check_fields(d, REQUIRED_DIVERGENT, f"evidence.divergent_relatives[{i}]", errors)
        _assert_english(d.get("meaning"), f"evidence.divergent_relatives[{i}].meaning", errors)
        rt = (d.get("relationship_type") or "").strip()
        rt_upper = rt.upper()
        if rt in FORBIDDEN_RELATIONSHIP_TYPES or rt_upper in FORBIDDEN_RELATIONSHIP_TYPES:
            errors.append(f"  FORBIDDEN divergent_relatives[{i}].relationship_type: '{rt}'")
        elif rt and rt not in VALID_RELATIONSHIP_TYPES and rt_upper not in VALID_RELATIONSHIP_TYPES:
            warnings.append(f"  ⚠️  divergent_relatives[{i}].relationship_type unknown value: '{rt}'")
        elif rt and rt_upper in VALID_RELATIONSHIP_TYPES and rt != rt_upper:
            warnings.append(f"  ⚠️  divergent_relatives[{i}].relationship_type '{rt}' should be uppercase '{rt_upper}'")
        if rt_upper == "SHARED_ROOT":
            contrast = d.get("contrast", "")
            forbidden_phrases = ["同一个祖先", "同一个完整", "同一个词直接", "同一个词 直接",
                                 "the same word", "the same direct ancestor", "directly split from"]
            if any(bad in contrast for bad in forbidden_phrases):
                warnings.append(f"  ⚠️  divergent_relatives[{i}] SHARED_ROOT but contrast uses forbidden phrasing")

    for i, cn in enumerate(evidence.get("cultural_notes", [])):
        _check_fields(cn, REQUIRED_CULTURAL, f"evidence.cultural_notes[{i}]", errors)

    # ——— data ———
    data = word_json.get("data", {})
    _check_fields(data, REQUIRED_DATA, "data", errors)
    local_chain = data.get("local_chain", [])
    for i, chain in enumerate(local_chain):
        _check_fields(chain, REQUIRED_CHAIN, f"data.local_chain[{i}]", errors)
        _assert_english(chain.get("meaning"), f"data.local_chain[{i}].meaning", errors)
        dt = chain.get("derivation_type", "")
        if dt and dt not in VALID_DERIVATION:
            warnings.append(f"  ⚠️  local_chain[{i}].derivation_type unknown value: '{dt}'")
    for i, sc in enumerate(data.get("sound_changes", [])):
        _check_fields(sc, REQUIRED_SOUND, f"data.sound_changes[{i}]", errors)
    for i, cog in enumerate(data.get("all_cognates", [])):
        _check_fields(cog, REQUIRED_COGNATE, f"data.all_cognates[{i}]", errors)
        _assert_english(cog.get("meaning"), f"data.all_cognates[{i}].meaning", errors)
        rt = cog.get("relationship_type", "")
        if rt and rt not in VALID_COGNATE_REL_TYPES:
            warnings.append(f"  ⚠️  all_cognates[{i}].relationship_type unknown value: '{rt}'")
    for i, wf in enumerate(data.get("word_family", [])):
        _check_fields(wf, REQUIRED_FAMILY, f"data.word_family[{i}]", errors)
        _assert_english(wf.get("meaning"), f"data.word_family[{i}].meaning", errors)
    for i, hyp in enumerate(data.get("etymology_hypotheses", [])):
        _check_fields(hyp, REQUIRED_HYPO, f"data.etymology_hypotheses[{i}]", errors)
    _check_fields(data.get("quality", {}), REQUIRED_QUALITY, "data.quality", errors)

    # ——— §11 hard rules (1/2/5 need root files) ———
    root_map = _coerce_roots(roots)
    _check_hard_rules(word_json, root_map, errors, warnings)

    # ——— sound_changes reference integrity (soft) ———
    chain_ids = {c.get("node_id") for c in local_chain if c.get("node_id")}
    for i, sc in enumerate(data.get("sound_changes", [])):
        for ref_key in ("from_node", "to_node"):
            nid = sc.get(ref_key)
            if nid and chain_ids and nid not in chain_ids:
                warnings.append(f"  ⚠️  data.sound_changes[{i}].{ref_key} '{nid}' does not reference a local_chain node_id")

    # ——— quiet_word_note ———
    qwn = story.get("quiet_word_note")
    if wl in ("A", "B"):
        if isinstance(qwn, str) and qwn != "":
            errors.append(f"  QUIET_WORD_NOTE: Level {wl} should have null, got string '{qwn[:50]}...'")
        elif qwn == "":
            errors.append(f"  QUIET_WORD_NOTE: Level {wl} got empty string — should be JSON null")
    elif wl == "C":
        if qwn is None or qwn == "":
            errors.append(f"  QUIET_WORD_NOTE: Level C must have a non-empty string, got {repr(qwn)}")

    # ——— morphology_insight.applies=false consistency ———
    morph = evidence.get("morphology_insight", {})
    if morph.get("applies") is False:
        if morph.get("question") is not None:
            warnings.append("  ⚠️  morphology_insight.applies=false but question is not null")
        if morph.get("breakdown") not in (None, []):
            warnings.append("  ⚠️  morphology_insight.applies=false but breakdown is not empty array")
        if morph.get("revelation") is not None:
            warnings.append("  ⚠️  morphology_insight.applies=false but revelation is not null")

    # ——— C-level checks ———
    if wl == "C":
        if cards:
            errors.append("  C_LEVEL: cards should be empty array for Level C")
        if story.get("core_meaning", {}).get("short_def") == "":
            warnings.append("  ⚠️  Level C word's core_meaning appears empty")
        if len(local_chain) > 4:
            warnings.append(f"  ⚠️  Level C word has {len(local_chain)} local_chain steps (recommend ≤4)")
        if data.get("sound_changes"):
            warnings.append(f"  ⚠️  Level C word has {len(data['sound_changes'])} sound_changes (consider [])")
        if data.get("etymology_hypotheses"):
            warnings.append(f"  ⚠️  Level C word has {len(data['etymology_hypotheses'])} etymology_hypotheses (consider [])")

    # ——— generated_at UTC ———
    gen_at = meta.get("generated_at", "")
    if gen_at and not gen_at.endswith("Z"):
        warnings.append(f"  ⚠️  meta.generated_at '{gen_at}' does not end with 'Z' (UTC)")

    passed = len(errors) == 0
    return passed, errors, warnings
def _check_hard_rules(word_json, root_map, errors, warnings):
    """Enforce §11 hard rules.

    Rules 1/2/5 require root files (root_map). Rules 3/4 do not.
    """
    local_chain = word_json.get("data", {}).get("local_chain", [])
    roots_ref = word_json.get("roots", [])

    if root_map is None:
        warnings.append("  ⚠️  roots not provided — §11 rules 1/2/5 (node_id dedup / attach_node / root existence) skipped")
    else:
        # Rule 1: local_chain node_id must not duplicate shared_upstream node_id
        for ref in roots_ref:
            rid = ref.get("root_id", "")
            rj = root_map.get(rid)
            if rj is None:
                continue  # rule 5 reports the missing root
            up_ids = _upstream_ids(rj)
            for step in local_chain:
                nid = step.get("node_id")
                if nid and nid in up_ids:
                    errors.append(f"  RULE1_NODE_ID_DUP: local_chain node_id \"{nid}\" duplicates shared_upstream of root \"{rid}\"")

        # Rule 2: attach_node must exist in referenced root's shared_upstream
        for ref in roots_ref:
            rid = ref.get("root_id", "")
            attach = ref.get("attach_node", "")
            rj = root_map.get(rid)
            if rj is None:
                continue
            up_ids = _upstream_ids(rj)
            if attach and attach not in up_ids:
                errors.append(f"  RULE2_ATTACH_NODE: roots[].attach_node \"{attach}\" not found in shared_upstream of root \"{rid}\"")

        # Rule 5: root_id must have a corresponding root file
        for ref in roots_ref:
            rid = ref.get("root_id", "")
            if rid and rid not in root_map:
                errors.append(f"  RULE5_ROOT_MISSING: roots[].root_id \"{rid}\" has no corresponding roots/{rid}.json")

    # Rule 3: local_chain first step derivation_type must not be ORIGIN
    if local_chain:
        first_dt = local_chain[0].get("derivation_type", "")
        if first_dt == "ORIGIN":
            warnings.append("  RULE3_FIRST_STEP: local_chain[0].derivation_type is ORIGIN — should be DERIVED/BORROWED (ORIGIN only in shared_upstream first step)")

    # Rule 4: node_id naming {lang_code}-{word_form}
    for i, step in enumerate(local_chain):
        nid = step.get("node_id", "")
        lc = step.get("lang_code", "")
        if nid and lc:
            prefix = f"{lc}-"
            if not nid.startswith(prefix):
                warnings.append(f"  RULE4_NODE_ID_FORMAT: local_chain[{i}].node_id \"{nid}\" does not start with lang_code \"{lc}-\"")
            elif len(nid) <= len(prefix):
                warnings.append(f"  RULE4_NODE_ID_FORMAT: local_chain[{i}].node_id \"{nid}\" has empty word_form part")

    # Bonus: internal duplicate node_ids within local_chain
    seen = {}
    for i, nid in enumerate(c.get("node_id") for c in local_chain):
        if not nid:
            continue
        if nid in seen:
            warnings.append(f"  ⚠️  local_chain node_id \"{nid}\" duplicated at index {seen[nid]} and {i}")
        else:
            seen[nid] = i


def validate_root(root_json):
    """Validate a VerbSphere v6.1 root file (roots/*.json).

    Returns (passed: bool, errors: list[str], warnings: list[str]).
    """
    errors = []
    warnings = []

    _check_fields(root_json, REQUIRED_ROOT_TOP, "", errors)
    _assert_english(root_json.get("root_gloss"), "root_gloss", errors)
    _assert_english(root_json.get("root_pie_gloss"), "root_pie_gloss", errors)

    sv = root_json.get("schema_version", "")
    if sv and sv != SCHEMA_VERSION:
        warnings.append(f"  ⚠️  schema_version is '{sv}', expected '{SCHEMA_VERSION}'")

    root_id = root_json.get("root_id", "?")
    upstream = root_json.get("shared_upstream", [])

    if not upstream:
        errors.append("  MISSING: shared_upstream cannot be empty")
    else:
        for i, u in enumerate(upstream):
            _check_fields(u, REQUIRED_UPSTREAM, f"shared_upstream[{i}]", errors)
            _assert_english(u.get("meaning"), f"shared_upstream[{i}].meaning", errors)
            dt = u.get("derivation_type", "")
            if dt and dt not in VALID_DERIVATION:
                warnings.append(f"  ⚠️  shared_upstream[{i}].derivation_type unknown value: '{dt}'")
        first_dt = upstream[0].get("derivation_type", "")
        if first_dt and first_dt != "ORIGIN":
            warnings.append(f"  ⚠️  shared_upstream[0].derivation_type is '{first_dt}', expected ORIGIN")
        last_nid = upstream[-1].get("node_id", "")
        if last_nid and root_id and last_nid != root_id:
            warnings.append(f"  ⚠️  shared_upstream last node_id '{last_nid}' should equal root_id '{root_id}' (anchor)")
        ids = [u.get("node_id") for u in upstream if u.get("node_id")]
        if len(ids) != len(set(ids)):
            warnings.append("  ⚠️  shared_upstream contains duplicate node_ids")

    # ——— root_pie ↔ shared_upstream[0] consistency (hard rules) ———
    root_pie = root_json.get("root_pie")
    notes = root_json.get("notes", "")
    if upstream:
        first = upstream[0]
        # Rule: if root_pie is non-empty, shared_upstream[0] IS the PIE ancestor and
        # its word_form must equal root_pie verbatim (the array reflects the injected scalar).
        if isinstance(root_pie, str) and root_pie.strip():
            wf = (first.get("word_form") or "").strip()
            if not wf:
                errors.append(f"  RULE_PIE_MISMATCH: root_pie \"{root_pie}\" but shared_upstream[0].word_form is missing")
            elif wf != root_pie:
                errors.append(f"  RULE_PIE_MISMATCH: root_pie \"{root_pie}\" != shared_upstream[0].word_form \"{wf}\"")
        # Rule: if root_pie is null (no PIE consensus), shared_upstream defaults to a single
        # root-body node; any intermediate reconstruction requires RECONSTRUCTED + notes citation.
        else:
            intermediates = upstream[:-1]  # everything before the root-body anchor
            if intermediates:
                for u in intermediates:
                    sc = (u.get("source_confidence") or "").strip()
                    if sc != "RECONSTRUCTED":
                        errors.append(f"  RULE_PIE_NULL_UPSTREAM: root_pie is null but intermediate node \"{u.get('node_id')}\" has source_confidence \"{sc}\" (must be RECONSTRUCTED)")
                if not isinstance(notes, str) or not notes.strip():
                    errors.append(f"  RULE_PIE_NULL_UPSTREAM: root_pie is null but shared_upstream has {len(intermediates)} intermediate node(s) — a notes citation is required")

    # optional shared_sound_changes
    ssc = root_json.get("shared_sound_changes")
    if ssc is not None:
        if not isinstance(ssc, list):
            warnings.append("  ⚠️  shared_sound_changes should be an array")
        else:
            upstream_ids = {u.get("node_id") for u in upstream if u.get("node_id")}
            for i, sc in enumerate(ssc):
                _check_fields(sc, REQUIRED_SOUND, f"shared_sound_changes[{i}]", errors)
                for ref_key in ("from_node", "to_node"):
                    nid = sc.get(ref_key)
                    if nid and upstream_ids and nid not in upstream_ids:
                        warnings.append(f"  ⚠️  shared_sound_changes[{i}].{ref_key} '{nid}' does not reference a shared_upstream node_id")

    passed = len(errors) == 0
    return passed, errors, warnings


def load_roots(roots_dir):
    """Load every roots/*.json into a {root_id: root_json} dict."""
    roots_dir = Path(roots_dir)
    result = {}
    if not roots_dir.is_dir():
        return result
    for fp in sorted(roots_dir.glob("*.json")):
        try:
            data = json.loads(fp.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError) as e:
            print(f"  ⚠️  failed to load {fp}: {e}")
            continue
        rid = data.get("root_id") if isinstance(data, dict) else None
        if rid:
            result[rid] = data
    return result


# ——— Backward-compatible alias ———
validate_v6 = validate


if __name__ == "__main__":
    import argparse

    ap = argparse.ArgumentParser(description="VerbSphere v6.1 schema validator")
    ap.add_argument("file", help="word entry JSON (words/*.json) or root file JSON (roots/*.json)")
    ap.add_argument("--roots-dir", help="path to roots/ directory (enables §11 rules 1/2/5)")
    args = ap.parse_args()

    data = json.loads(Path(args.file).read_text(encoding="utf-8"))

    if "shared_upstream" in data and "word" not in data:
        passed, errors, warnings = validate_root(data)
        label = f"root file {data.get('root_id', args.file)}"
    else:
        roots = _coerce_roots(args.roots_dir) if args.roots_dir else None
        passed, errors, warnings = validate(data, roots=roots)
        label = f"word entry {data.get('word_id', args.file)}"

    print(f"=== {label} ===")
    for e in errors:
        print(f"  ❌ {e.strip()}")
    for w in warnings:
        print(f"  ⚠️  {w.strip()}")
    if passed:
        print("✅ PASS")
    else:
        print(f"❌ FAIL — {len(errors)} error(s), {len(warnings)} warning(s)")
