#!/usr/bin/env python3
"""config.py — tier table for the eval layer (evidence type → strength).

═══════════════════════════════════════════════════════════════════
  The weights themselves are a judgement, not a measurement.
═══════════════════════════════════════════════════════════════════

Why this sentence has to be nailed into the config
--------------------------------------------------
Etymology is an **argumentative discipline**, not a measuring one (2026-09-18
notes). Record `dict_named` as 3 and `typology` as 1, then let code compute a
"稳/较稳": that 3 and that 1 are **not measured out of the data**, they are a
human judgement of "which kind of evidence is harder".

So:
- do not dress it up as an "objective measurement result" in any page/JSON;
- do not emit decimal scores (0.73 is false precision);
- when someone challenges a tier, the answer must be "go back to the evidence
  list + go back to this table", never "the model said so".

Changing this table = changing the judgement. Write it into notes before you
change it; silent edits are not allowed.
"""

# ── four tiers (order = strength, 0 = no evidence)──────────────
# tier labels are kept as they are published in old reports
# (unknown / weak / fair / solid)
TIERS = ["未知", "弱", "较稳", "稳"]
LEVEL = {name: i for i, name in enumerate(TIERS)}      # unknown 0, weak 1, fair 2, solid 3

# ── evidence type → strength (0–3, mapping onto the four tiers above)──
#
# Reasoning for the ordering below (also a judgement; written out to be challenged):
#   dict_named  3  a named dictionary/source: a secondhand conclusion someone
#                  else already argued for
#   attested    3  the form is directly recorded in a text/corpus: first-hand material
#   comparative 2  form correspondence with sister words of the family: hard
#                  evidence, but "these words really are cognate" is still a judgement
#   sound_law   2  the sound law itself can be written down, but "this form really
#                  changed by this law" is still a judgement
#                  (the 09-18 open problem sits on this layer, not yet machine-checkable)
#   typology    1  a parallel change elsewhere = analogy, not evidence for this word
#   dict_vague  1  only "it is generally held", no name, no traceback
#   none        0  nothing to show
SOURCE_STRENGTH = {
    "dict_named": 3,
    "attested": 3,
    "comparative": 2,
    "sound_law": 2,
    "typology": 1,
    "dict_vague": 1,
    "none": 0,
}

# Allowed verdicts. The LLM may only pick one of these three; never a score.
VERDICTS = ["supports", "contradicts", "silent"]

# ── aggregation rules (also a judgement)───────────────────────
# 1. Base tier of a single claim = the strongest kind among the evidence that
#    supports it (max, no averaging).
#    Why no averaging: one named dictionary plus three vague statements should
#    not get "diluted" down to 较稳.
# 2. Corroboration lifts one tier: at least 2 distinct strong types (>=2)
#    supporting at the same time → +1, capped at 3.
#    Why: independent sources backing each other are harder than a single
#    source, but the lift is only one tier, no inflation.
# 3. Contradiction drops one tier: any contradicts → -1.
# 4. Chain/word overall: tier by the weakest link (min); any contradiction
#    drops one more tier.
#    Why: a chain can never be more credible than its thinnest link.
CORROBORATION_MIN_TYPES = 2
CORROBORATION_MIN_STRENGTH = 2
CORROBORATION_BONUS = 1
CONTRADICTION_PENALTY = 1

# ── notes that must be carried verbatim in the output ────────
# these two notes are carried verbatim into saved reports (human-facing text,
# never sent to a model)
WEIGHT_NOTE = (
    "Tiers are folded by code from a fixed table of evidence-type weights; the model's own "
    "self-rating is not used. The weights themselves are a judgement, not a measurement - "
    "a human call about which kind of evidence is harder, arguable and traceable, but not an "
    "objective quantity."
)

OPEN_PROBLEM_NOTE = (
    "Whether a sound change is regular, and whether the comparative method holds, is still "
    "judged by a human or a model: no automatically checkable procedure has been found for it "
    "(open problem, 2026-09-18). This layer only records its conclusion as evidence types plus "
    "quotations, and does not pretend to have solved it."
)
