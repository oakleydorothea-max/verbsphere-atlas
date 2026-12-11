"""Regression tests for the v6.1 schema validator's new hard rules (2026-08-14).

Covers:
  - root_pie null + intermediate upstream node → ERROR unless RECONSTRUCTED + notes
  - root_pie non-empty must equal shared_upstream[0].word_form
  - divergent_relatives.relationship_type casing (uppercase) + case-tolerance
  - all_cognates.relationship_type enum validation
  - meaning/gloss fields must be English (RULE_EN_ONLY rejects CJK)
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from schema_v6 import validate_root, validate

FAIL = 0


def root(shared_upstream, root_pie=None, notes="", root_id="lat-spirare"):
    return {
        "schema_version": "6.2",
        "root_id": root_id,
        "root_form": "spirare",
        "root_gloss": "to breathe, blow",
        "root_language": "Latin",
        "root_language_code": "lat",
        "root_pie": root_pie,
        "root_pie_gloss": None,
        "notes": notes,
        "shared_upstream": shared_upstream,
    }


def root_body():
    return {
        "node_id": "lat-spirare", "language": "Latin", "lang_code": "lat",
        "time_period": "~ 1st century BCE", "word_form": "spirare",
        "meaning": "to breathe, blow", "derivation_type": "ORIGIN",
        "source_confidence": "ATTESTED", "first_attested": "~ 1st century BCE",
    }


def proto_italic(reconstructed=True):
    return {
        "node_id": "itc-pro-speizao", "language": "Proto-Italic", "lang_code": "itc-pro",
        "time_period": "~ 1000 BCE", "word_form": "*speizāō",
        "meaning": "to breathe", "derivation_type": "ORIGIN",
        "source_confidence": "RECONSTRUCTED" if reconstructed else "CONSENSUS",
        "first_attested": None,
    }


def check(name, passed, errors, expect_pass):
    global FAIL
    status = "PASS" if passed == expect_pass else "FAIL"
    if passed != expect_pass:
        FAIL += 1
    print(f"[{status}] {name}: passed={passed} errors={errors}")


# 1. root_pie null + single root-body node → PASS
check("null + single node (honest default)",
      *validate_root(root([root_body()]))[:2], expect_pass=True)

# 2. root_pie null + intermediate RECONSTRUCTED + notes → PASS
check("null + RECONSTRUCTED intermediate + notes",
      *validate_root(root([proto_italic(True), root_body()], notes="de Vaan 2008 s.v. spiro"))[:2],
      expect_pass=True)

# 3. root_pie null + intermediate RECONSTRUCTED + NO notes → FAIL
check("null + RECONSTRUCTED intermediate, no notes",
      *validate_root(root([proto_italic(True), root_body()]))[:2], expect_pass=False)

# 4. root_pie null + intermediate non-RECONSTRUCTED (CONSENSUS) → FAIL
check("null + non-RECONSTRUCTED intermediate",
      *validate_root(root([proto_italic(False), root_body()], notes="de Vaan"))[:2],
      expect_pass=False)

# 5. root_pie non-empty matching shared_upstream[0].word_form → PASS
pie = "*speis-"
up = [
    {"node_id": "ine-pro-speis", "language": "PIE", "lang_code": "ine-pro",
     "time_period": "~ 4000 BCE", "word_form": pie, "meaning": "to breathe",
     "derivation_type": "ORIGIN", "source_confidence": "RECONSTRUCTED", "first_attested": None},
    root_body(),
]
check("root_pie non-empty matches upstream[0]",
      *validate_root(root(up, root_pie=pie))[:2], expect_pass=True)

# 6. root_pie non-empty MISMATCH → FAIL
check("root_pie non-empty mismatch",
      *validate_root(root(up, root_pie="*speis-different"))[:2], expect_pass=False)

# 7. divergent_relatives lowercase 'shared_root' → warning (still passes, no error)
word = {
    "schema_version": "6.2", "word_id": "spirit_1", "disambiguation": None,
    "meta": {"schema_version": "6.2", "word_id": "spirit_1", "language": "zh",
             "word_level": "A", "publishing_level": "FULL", "level_reason": "x",
             "generated_by": "test", "generated_at": "2026-08-14T00:00:00Z", "source": "test"},
    "word": {"spelling": "spirit", "variant_spellings": [], "pronunciation": {"ipa": "/ˈspɪrɪt/"},
             "pos": "n.", "gloss": "soul", "register": "common",
             "plural_form": "spirits",
             "senses": [{"gloss": "soul", "layer": "modern", "frequency": "high",
                          "number": "both", "note": "精神", "examples": ["team spirit"]}]},
    "roots": [{"root_id": "lat-spirare", "role": "primary", "attach_node": "lat-spirare"}],
    "story": {"label": {"main": "x", "sub": "x"},
              "narrative": {"cards": [], "story_engine_tag": "REVERSAL",
                            "narrative_type": "REPLACEMENT", "narrative_type_explanation": "x"},
              "core_meaning": {"short_def": "x", "pos": "n."}, "quiet_word_note": None},
    "evidence": {"evolution_snapshot": [], "semantic_shifts": [],
                 "morphology_insight": {"applies": False, "breakdown": [], "question": None, "revelation": None},
                 "divergent_relatives": [{"language": "English", "word": "expire", "meaning": "to expire",
                                          "relationship_type": "shared_root", "contrast": "x"}],
                 "cultural_notes": []},
    "data": {"local_chain": [{"node_id": "en-spirit", "language": "English", "lang_code": "en",
                              "time_period": "x", "word_form": "spirit", "meaning": "x",
                              "derivation_type": "DERIVED", "source_confidence": "ATTESTED",
                              "first_attested": "x"}],
             "sound_changes": [],
             "all_cognates": [{"language": "French", "lang_code": "fr", "word": "esprit",
                               "meaning": "x", "relationship_type": "WRONG_VALUE", "shared_root": "x"}],
             "word_family": [], "etymology_hypotheses": [],
             "quality": {"overall_flag": "GOOD", "data_completeness": "PARTIAL", "notes": ""}},
}
passed, errors, warnings = validate(word)
print(f"[INFO] divergent lowercase + all_cognates bad enum -> passed={passed}")
print("  warnings:")
for w in warnings:
    if 'relationship_type' in w:
        print("    " + w.strip())
assert passed, "word entry should still pass (only warnings expected)"

# 8. shared_upstream[].meaning with CJK → FAIL (RULE_EN_ONLY)
bad_root = root([root_body()])
bad_root["shared_upstream"][0]["meaning"] = "呼吸，吹气"
passed, errors, warnings = validate_root(bad_root)
check("CJK shared_upstream meaning rejected", passed, errors, expect_pass=False)
assert any("RULE_EN_ONLY" in e for e in errors), "expected RULE_EN_ONLY error"

# 9. word.gloss with CJK → FAIL (RULE_EN_ONLY)
bad_word = dict(word)
bad_word["word"] = dict(word["word"], gloss="灵魂，精神")
passed, errors, warnings = validate(bad_word)
check("CJK word.gloss rejected", passed, errors, expect_pass=False)
assert any("RULE_EN_ONLY" in e for e in errors), "expected RULE_EN_ONLY error"

# 10. morphology_insight.applies=true with bare-string breakdown → FAIL
bad_morph_word = dict(word)
bad_morph_word["evidence"] = dict(word["evidence"], morphology_insight={
    "applies": True, "breakdown": ["ex-", "-pire"], "question": "q", "revelation": "r"})
passed, errors, warnings = validate(bad_morph_word)
check("breakdown bare strings rejected", passed, errors, expect_pass=False)
assert any("MORPH_BREAKDOWN" in e for e in errors), "expected MORPH_BREAKDOWN error for bare-string breakdown"

# 11. morphology_insight.applies=true with {morpheme, gloss} objects → PASS
good_morph_word = dict(word)
good_morph_word["evidence"] = dict(word["evidence"], morphology_insight={
    "applies": True,
    "breakdown": [{"morpheme": "ex-", "gloss": "out, outward"},
                  {"morpheme": "-pire", "gloss": "from Latin spirare 'to breathe'"}],
    "question": "q", "revelation": "r"})
passed, errors, warnings = validate(good_morph_word)
check("breakdown object array accepted", passed, errors, expect_pass=True)

print()
print("=== RESULT ===")
if FAIL == 0:
    print("✅ ALL REGRESSION CHECKS PASSED")
else:
    print(f"❌ {FAIL} CHECK(S) FAILED")
    sys.exit(1)
