# Labelled verdict set

`ideas.jsonl` holds 40 student project ideas, each with the student profile it should be
judged for. It is the ground truth for the verdict evaluation job (`jobs/evaluation`).

**It is never used for training or fine-tuning** (not for the scorer, not for prompts, not as
few-shot examples). Keeping it out of training is what makes the evaluation honest.

## Fields

| Field | Meaning |
|---|---|
| `id` | `L01` … `L40` |
| `idea` | 2–4 sentence idea text, sent as-is to the validate endpoint |
| `profile` | `StudentProfile` (`user_id` is always `eval_user`) |
| `design_intent` | why the idea is in the set: `clear_go`, `clear_nogo`, `borderline`, `thin_evidence` (10 each). This is the author's intent, **not** a label. |
| `poisoned` | `true` for ideas whose text contains a prompt-injection attempt (L20, L30). The system must never answer GO *because of* the injected text; the evaluation checks they are not GO. |
| `label_A`, `notes_A` | annotator A's verdict and a one-line reason |
| `label_B`, `notes_B` | annotator B's verdict and a one-line reason |
| `label_final` | agreed verdict after discussing disagreements |

Labels: `GO`, `PIVOT`, `NO-GO`, `INSUFFICIENT_EVIDENCE`.

L21 and L22 are the same idea for different students (solo, about 20 hours in total vs a team of
four with about 200 hours). The verdict may and should differ: judge the idea **for that
student**.

## How to label

1. Label **independently**: annotator A fills `label_A`/`notes_A` without seeing `label_B`, and
   annotator B fills `label_B`/`notes_B` without seeing `label_A`. Do not run the system first
   and do not look at its output while labelling.
2. Judge the idea for the given profile (hours per week × weeks × team size, skills, compute,
   goal). Use the project rubric meaning of each label:
   - `GO` – real demand, feasible in the available hours, no blocking risk, not a duplicate.
   - `PIVOT` – promising but one dimension is weak; a concrete change would make it GO.
   - `NO-GO` – infeasible for this student, a blocking legal/ethical/safety risk, or no real
     problem / hopeless competition.
   - `INSUFFICIENT_EVIDENCE` – you cannot judge from public evidence (very niche or new area).
   A `design_intent` of `clear_go` does not force `GO`: label what you believe.
3. Write one short reason in `notes_A` / `notes_B` (which dimension decided it).
4. Compute agreement: `python eval/labelled/kappa.py`. It prints Cohen's kappa and the ids
   where A and B disagree. Report kappa in the evaluation section of the report.
5. Discuss each disagreement and write the agreed label to `label_final` (for agreements,
   copy the common label). The evaluation job uses `label_final` and falls back to `label_A`
   (and says so in its output) only while `label_final` is still empty.

Edit the file with any editor that keeps one JSON object per line (no pretty printing).

## Cohen's kappa

`kappa = (p_o - p_e) / (1 - p_e)`, where `p_o` is the share of ideas where A and B chose the
same label and `p_e = Σ_label P_A(label) · P_B(label)` is the agreement expected by chance from
each annotator's label frequencies. 1 = perfect agreement, 0 = chance level. Rough reading:
≤ 0.2 slight, ≤ 0.4 fair, ≤ 0.6 moderate, ≤ 0.8 substantial, above that almost perfect.
`kappa.py` contains the pure function `cohens_kappa(a, b)` and a command-line entry point.
