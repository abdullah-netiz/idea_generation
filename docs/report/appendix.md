# Appendix: Screenshots


### mainprotection.png

![Protected `main`/`dev` branch rules and required PR checks.](screenshots/mainprotection.png)

*Protected `main`/`dev` branch rules and required PR checks.*


### pr1.png

![Part A pull request (`#1`) merged into `dev` with 17 green checks.](screenshots/pr1.png)

*Part A pull request (`#1`) merged into `dev` with 17 green checks.*


### merge_conflict_pr3.jpg

![Merge-conflict exercise (`PR #3`: `chore/tune-tgo-b` vs `PR #2` on `config/verdict.yaml`) resolved cleanly.](screenshots/merge_conflict_pr3.jpg)

*Merge-conflict exercise (`PR #3`: `chore/tune-tgo-b` vs `PR #2` on `config/verdict.yaml`) resolved cleanly.*


### jenkins_stage_view.png

![Jenkins stage view, job `idea-validator`: build #4 green (Build, Push, Migrate, Deploy, Smoke); #3 failed in Deploy and rolled back; #1–#2 failed in Push (GHCR `denied`).](screenshots/jenkins_stage_view.png)

*Jenkins stage view, job `idea-validator`: build #4 green (Build, Push, Migrate, Deploy, Smoke); #3 failed in Deploy and rolled back; #1–#2 failed in Push (GHCR `denied`).*


### jenkins_green_console.png

![Jenkins build #4 console: `SMOKE PASSED (0 failure(s))`, `Deployed 729f066 to namespace idea-validator`.](screenshots/jenkins_green_console.png)

*Jenkins build #4 console: `SMOKE PASSED (0 failure(s))`, `Deployed 729f066 to namespace idea-validator`.*


### jenkins_failing_stage_view.png

![Jenkins deliberate failing run (`idea-validator-failing-demo` #1): Deploy fails (verdict `CrashLoopBackOff`), later stages skipped.](screenshots/jenkins_failing_stage_view.png)

*Jenkins deliberate failing run (`idea-validator-failing-demo` #1): Deploy fails (verdict `CrashLoopBackOff`), later stages skipped.*


### jenkins_failing_rollback_console.png

![Failing run console: `rollback.sh` undid all 14 deployments, `rollback finished`, `Pipeline failed, nothing promoted`.](screenshots/jenkins_failing_rollback_console.png)

*Failing run console: `rollback.sh` undid all 14 deployments, `rollback finished`, `Pipeline failed, nothing promoted`.*


### green_run.png

![Green GitHub Actions `pr-checks` workflow run (GitHub Actions, not Jenkins).](screenshots/green_run.png)

*Green GitHub Actions `pr-checks` workflow run.*


### failed_run.png

![Failing GitHub Actions run demonstrating CI gate enforcement.](screenshots/failed_run.png)

*Failing GitHub Actions run demonstrating CI gate enforcement.*


### result&card_count.png

![KB ingestion card counts (`3,835` cards) and retrieval evaluation output.](screenshots/result&card_count.png)

*KB ingestion card counts (`3,835` cards) and retrieval evaluation output (10 `qA` queries, 2026-12-04).*


### retrieval_20q.png

![Retrieval evaluation on all 20 hand-written queries (fixture), 2026-12-07; this is the CI gate baseline.](screenshots/retrieval_20q.png)

*Retrieval evaluation on all 20 hand-written queries (fixture), 2026-12-07; this is the CI gate baseline.*


### all_pods_running.png

![Full system running in Kubernetes (`kind` cluster `idea-validator`, all 17 deployments/StatefulSets healthy).](screenshots/all_pods_running.png)

*Full system running in Kubernetes (`kind` cluster `idea-validator`, all 17 deployments/StatefulSets healthy).*


### netpol_test.png

![NetworkPolicy live enforcement test (`verdict -> internet` blocked, `tools -> internet` allowed, `verdict -> tools` allowed).](screenshots/netpol_test.png)

*NetworkPolicy live enforcement test (`verdict -> internet` blocked, `tools -> internet` allowed, `verdict -> tools` allowed).*


### rollout_rollback.png

![Kubernetes rollout failure recovery and `kubectl rollout undo` verification.](screenshots/rollout_rollback.png)

*Kubernetes rollout failure recovery and `kubectl rollout undo` verification.*


### finetune_comparison.png

![Earlier fine-tuning comparison (2026-12-05, `n = 72`; v1 measured as a 4-bit HF adapter, superseded by the table below) and `w1` vs `w2` tuning summary.](screenshots/finetune_comparison.png)

*Earlier fine-tuning comparison (2026-12-05, `n = 72`; v1 measured as a 4-bit HF adapter, superseded by the table below) and `w1` vs `w2` tuning summary.*


### finetune_comparison_v2.png

![Fine-tuning comparison, 2026-12-07: base, v1, v2a, v2b (4-bit HF and deployed llama.cpp GGUF) and the stored hosted run, on the 72 hand-checked examples.](screenshots/finetune_comparison_v2.png)

*Fine-tuning comparison, 2026-12-07: base, v1, v2a, v2b (4-bit HF and deployed llama.cpp GGUF) and the stored hosted run, on the 72 hand-checked examples.*


### confusion_matrices.png

![`w1` vs `w2` 4x4 confusion matrices across 40 labelled ideas: identical, because 222/240 scores in that run were scorer failures (Verdict §6).](screenshots/confusion_matrices.png)

*`w1` vs `w2` 4x4 confusion matrices across 40 labelled ideas: identical, because 222/240 scores in that run were scorer failures (Verdict §6).*


### ui_profile.png

![UI `U1`: Student Profile saved (`Python, React`, `20 h/wk`).](screenshots/ui_profile.png)

*UI `U1`: Student Profile saved (`Python, React`, `20 h/wk`).*


### ui_discover.png

![UI `U2`: Discover Projects completed (`2 ranked ideas`).](screenshots/ui_discover.png)

*UI `U2`: Discover Projects completed (`2 ranked ideas`).*


### ui_approval_dialog.png

![UI `U4`: Soft-cap ApprovalDialog (`$0.020 > $0.010`) pausing run for user confirmation.](screenshots/ui_approval_dialog.png)

*UI `U4`: Soft-cap ApprovalDialog (`$0.020 > $0.010`) pausing run for user confirmation.*


### ui_approval_declined.png

![UI `U4`: Declining budget approval halts cleanly without looping.](screenshots/ui_approval_declined.png)

*UI `U4`: Declining budget approval halts cleanly without looping.*


### ui_clarify.png

![UI `U5`: Clarifying questions (`<=3`) paused mid-run before scoring.](screenshots/ui_clarify.png)

*UI `U5`: Clarifying questions (`<=3`) paused mid-run before scoring.*


### ui_run_live.png

![UI `U3`: Live agent state machine timeline and spend tracker.](screenshots/ui_run_live.png)

*UI `U3`: Live agent state machine timeline and spend tracker.*


### ui_verdict_card.png

![UI `U6`: VerdictCard (`PIVOT (STABLE) 58.3/100`) for the `200h` team profile, with 4 gates and 6 scores.](screenshots/ui_verdict_card.png)

*UI `U6`: VerdictCard (`PIVOT (STABLE) 58.3/100`) for the `200h` team profile, with 4 gates and 6 scores.*


### ui_whatif_v2.png

![UI `U7`: What-If applied, version 2 becomes `GO (STABLE) 67.3/100`.](screenshots/ui_whatif_v2.png)

*UI `U7`: What-If applied, version 2 becomes `GO (STABLE) 67.3/100`.*


### ui_challenge.png

![UI `U8`: version 3 after challenging the competition claim; no objection accepted, score unchanged.](screenshots/ui_challenge.png)

*UI `U8`: version 3 after challenging the competition claim; no objection accepted, score unchanged.*


### ui_history_compare.png

![UI `U9`: History and side-by-side 6-dimension idea comparison.](screenshots/ui_history_compare.png)

*UI `U9`: History and side-by-side 6-dimension idea comparison.*


### ui_insufficient_evidence.png

![UI `U10`: `INSUFFICIENT EVIDENCE` card listing missing evidence-backed dimensions.](screenshots/ui_insufficient_evidence.png)

*UI `U10`: `INSUFFICIENT EVIDENCE` card listing missing evidence-backed dimensions.*


### ui_20h_nogo.png

![Same idea, `20h` solo: feasibility gate returns `NO-GO` (`needs 46 h, has 20 h`).](screenshots/ui_20h_nogo.png)

*Same idea, `20h` solo: feasibility gate returns `NO-GO` (`needs 46 h, has 20 h`).*


### ui_w4_u6_verdict_card.png

![UI `U6` (2026-12-07, `w4`): `PIVOT (BORDERLINE) 73.9/100` for the textbook-marketplace idea, with gates, sensitivity flips and the what-if list.](screenshots/ui_w4_u6_verdict_card.png)

*UI `U6` (2026-12-07, `w4`): `PIVOT (BORDERLINE) 73.9/100` for the textbook-marketplace idea, with gates, sensitivity flips and the what-if list.*


### ui_w4_u7_whatif_v2.png

![UI `U7` (`w4`): Apply `raise demand_pain 2.84→4.34` stored version 2, `GO (STABLE) 81.4/100`.](screenshots/ui_w4_u7_whatif_v2.png)

*UI `U7` (`w4`): Apply `raise demand_pain 2.84→4.34` stored version 2, `GO (STABLE) 81.4/100`.*


### ui_w4_u8_challenge.png

![UI `U8` (`w4`): version 3 after challenging the `demand_pain` claim; no objection accepted, score unchanged.](screenshots/ui_w4_u8_challenge.png)

*UI `U8` (`w4`): version 3 after challenging the `demand_pain` claim; no objection accepted, score unchanged.*


### ui_w4_u9_compare.png

![UI `U9` (`w4`): side-by-side comparison of the two invoice-chaser runs.](screenshots/ui_w4_u9_compare.png)

*UI `U9` (`w4`): side-by-side comparison of the two invoice-chaser runs.*


### ui_w4_20h_nogo.png

![`w4`: invoice chaser at `20h` solo, feasibility gate fails, `NO-GO` without a score.](screenshots/ui_w4_20h_nogo.png)

*`w4`: invoice chaser at `20h` solo, feasibility gate fails, `NO-GO` without a score.*


### ui_w4_200h_verdict.png

![`w4`: same idea at `200h` (`20 h/wk × 5 wk × 2`), all gates pass, `NO-GO (BORDERLINE) 53.2/100`.](screenshots/ui_w4_200h_verdict.png)

*`w4`: same idea at `200h` (`20 h/wk × 5 wk × 2`), all gates pass, `NO-GO (BORDERLINE) 53.2/100`.*


### agentops_dashboard.png

![AgenticOps `/dashboard`: 85 runs, 3,240 steps, cost/latency charts.](screenshots/agentops_dashboard.png)

*AgenticOps `/dashboard`: 85 runs, 3,240 steps, cost/latency charts.*


### agentops_drift.png

![AgenticOps `/drift/latest`: `3,994` cards, `100%` 30-day freshness, per-niche counts.](screenshots/agentops_drift.png)

*AgenticOps `/drift/latest`: `3,994` cards, `100%` 30-day freshness, per-niche counts.*


### agentops_trace.png

![AgenticOps `/runs/run_704a90ea11/trace`: structured per-step trace with tokens, cost, and latency.](screenshots/agentops_trace.png)

*AgenticOps `/runs/run_704a90ea11/trace`: structured per-step trace with tokens, cost, and latency.*
