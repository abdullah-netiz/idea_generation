# Rubrics

One YAML file per scoring dimension. A rubric is versioned on its own (`version:`); its id is
`<dimension>@v<version>` (e.g. `demand_pain@v1`) and is stored in every
`DimensionScore.rubric_version`. The rubric **set** version lives in `VERSION` (`r1`) and is
recorded in every verdict (`Verdict.versions.rubrics`). Changing any rubric means bumping its
`version:` and the set version.

| File | Dimension | Owner |
|------|-----------|-------|
| `demand_pain.yaml` | demand / pain | Part A |
| `competition.yaml` | competition (more / stronger competitors = lower score) | Part A |
| `differentiation.yaml` | differentiation | Part A |
| `feasibility.yaml` | feasibility (emits `estimated_hours`) | Part B adds |
| `risk.yaml` | risk (emits `risk_blocker`) | Part B adds |
| `learning.yaml` | learning value | Part B adds |

Part B adds `feasibility.yaml`, `risk.yaml` and `learning.yaml` in the same format and bumps
`VERSION` to `r2`.

## Format

```yaml
dimension: demand_pain          # one of the six contract dimensions
version: 1
title: ...
question: ...                   # what the scorer must answer
scale: {min: 0, max: 5, step: 0.5, direction: higher_is_better}
anchors:                        # a description for EVERY level 0..5
  0: ...
  5: ...
examples:                       # at least one worked example per level
  - {level: 3, idea: ..., evidence: "[<evidence_id>] ...", score: 3, reason: ...}
features: [...]                 # names exactly as returned by M7 POST /features
feature_mapping: {...}          # deterministic features -> 0..5 (below)
alpha: 0.6                      # blend weight of the model score
abstain_when: ...               # when the scorer must abstain (score null)
output_schema: {...}            # JSON schema of the scorer's reply
```

All scores are 0–5 and **higher is always better for the student**. For competition this
means many strong or funded competitors give a *low* score.

## Feature mapping (deterministic)

Each rule compares one feature with `op` (`>=` or `<=`) against `thresholds`, a list of
`[value, score]` pairs checked in order; the first match gives the sub-score, otherwise `else`
(also used when the feature is missing):

```
feature_score = round(sum(weight_i * sub_score_i) / sum(weight_i), 2)
final_score   = alpha * model_score + (1 - alpha) * feature_score
```

If the model abstains (no valid evidence ids), the dimension abstains: the feature score alone
never produces a score without evidence.

## Feature names (from M7 `POST /features`)

`n_sources`, `n_platforms`, `complaint_count`, `trend_growth`, `n_direct_competitors`,
`n_funded_competitors`, `max_competitor_funding_usd`, `niche_saturation`, `gap_count`,
`unmet_feature_mentions`, `max_similarity_to_existing`.

## Gate outputs

Some scorers also emit verdict-gate inputs on their `DimensionScore`:
competition → `duplicate_of` (see `gate_outputs` in `competition.yaml`),
feasibility → `estimated_hours`, risk → `risk_blocker` (Part B).
