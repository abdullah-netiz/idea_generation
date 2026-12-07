# Contribution Table

Commit counts from `git shortlog -sne origin/dev` at `434bfec` (same tree as `main` at `e867b8e`), recounted on 2026-12-07. Pull-request rows are as recorded by the team (the GitHub API could not be queried to re-check them). The 2026-12-07 audit-fix PR was made with an AI assistant from Member A's git identity and is listed in the AI-usage log.

| Area | Member A (`Abdullah`, `i243164@isb.nu.edu.pk`) | Member B (`Muhammad Anas`, `i243088@isb.nu.edu.pk`) |
|------|------------------------------------------------|-----------------------------------------------------|
| **Part** | A (Foundation, Data, Verdict Engine & Platform) | B (Agents, Scoring Model, Experience & Release) |
| **Modules owned** | `libs/contracts`, `libs/common`, M2 (`profile`), M4 (`scouts`), M5 (`tools`), M6 (`kb`), M6i (`ingestion`), M7 (`analyst`), M11 (`verdict`), M13 (`agentops`, `evaluation`), M14 (`k8s/`, NetworkPolicy, GitHub Actions, Jenkinsfile) | M1 (`gateway`, `ui`), M3 (`orchestrator`), M8 (`ideation`), M9 (`validators`), M10/M10t (`scorer`, `finetune`), M12 (`critic`), `kind` full deployment, threshold tuning, release |
| **Shared work** | Rubrics (`demand_pain`, `competition`, `differentiation`); 10 retrieval queries (`qA01`–`qA10`) + gate; 40 labelled ideas (`label_A`); `ADR-001`, `ADR-002`; reviewed `part-b` & release PRs | Rubrics (`feasibility`, `risk`, `learning`); 10 retrieval queries (`qB01`–`qB10`); `label_B` + `label_final` (`κ=0.899`) + `w2` tuning (withdrawn, see ADR-005); 72 fine-tune test labels hand-checked; `ADR-003`, `ADR-004`; reviewed `PR #1` & `PR #2` |
| **Commits (`git shortlog`, incl. merges)** | 140 (`abdullah-netiz` 137 + `Abdullah` 3); 137 without merges | 30 (`Muhammad Anas`); 25 without merges |
| **Pull requests** | Authored `#1`, `#2` (merged); Reviewer on `#3` & `#4` | Authored `#3`, `#4` (`part-b → dev`); Reviewed `#1`, `#2` |
| **Approximate hours** | ______ | ______ |
| **Signature** | ____________________ | ____________________ |
