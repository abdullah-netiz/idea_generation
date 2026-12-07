# UI, Gateway & End-to-End Acceptance (M1, M3, B-13)

## 1. Gateway & Frontend Design (`services/gateway`, `services/ui`)

- **API Gateway (`services/gateway`, `:8000`):** JWT auth (`/auth/register`, `/auth/login`), profile & idea history proxies (`/profile`, `/ideas`, `/compare`), async run dispatch (`/validate`, `/discover`, `/runs/{id}/answer`, `/runs/{id}/approve`, `/ideas/{id}/whatif`, `/ideas/{id}/challenge`), and SSE pass-through (`GET /runs/{id}/events`).
- **React UI (`services/ui`, Vite + TypeScript, `:8080`):** Five routes (`/`, `/profile`, `/discover`, `/history`, `/runs/:id`) with `ProfileForm`, `RunLive` (live agent timeline + spend counter), `VerdictCard` (4 gates, 6 scores with evidence links, weights, confidence, stability, What-If v2, Critic Challenge), `ApprovalDialog`, and `CompareView`.
- **Component & Build Verification:** `eslint`, `tsc --noEmit`, `vitest` (`6/6` tests), and `vite build` pass cleanly; `http://localhost:8080/` serves `200 OK` through `ingress-nginx`.

## 2. End-to-End Acceptance Matrix (`U1`–`U10` + Edge Cases, `kind` Cluster)

Executed live in the browser against `http://localhost:8080/` (screenshots in the appendix) and verified against cluster services. U1–U5 and U10 below were run on 2026-12-05/06 under the `w2` thresholds. **U6–U9 and the 20h/200h row were re-run on 2026-12-07 under the current `w4` thresholds (`T_go 75`, `T_no 55`, `floor 1.5`)**, with the v2b scorer on the GPU and the 7B local Ollama model as the hosted LLM, by a Playwright script driving headless Chrome (logs: `eval/results/runs/2026-12-07/ui_checks*_log.json`). The earlier `w2` results for those rows are kept in §3 for comparison.


| # | Scenario | Observed Result | Status |
|---|---|---|---|
| **U1** | Register, log in, fill profile (`Python, React`, `20 h/wk`), save & reload | `PUT /api/profile` HTTP `200`, `"Profile saved."`, values persisted across reload | **PASS** |
| **U2** | Discover in niche `"devtools"` (`run_b18ef07b7b`) | `niches → debate → validate_each → rank` completed cleanly (`Discover complete: 2 ranked ideas`: `#1 LaserLens Playground`, `#2 LaserDoc Browser Extension`); both ideas were badged `INSUFFICIENT EVIDENCE`; earlier run also filtered a `0.86` similarity clone (`AgentWitch`) | **PASS** |
| **U3** | Watch live run timeline | `Live Agents (U3)` streamed `intake → clarify → budget_gate → scorers → verdict → challenge → card` and live spend counter | **PASS** |
| **U4** | Budget soft-cap approval dialog (`max_cost_usd` exceeded) | Prompted `"Estimated spend ($0.020) exceeds soft cap ($0.010)"`; **Approve** resumed scoring (`scorers`) and **Decline** halted cleanly (`Discover complete: 0 ranked ideas`) with no loop | **PASS** |
| **U5** | Validate vague idea (`"AI study helper"`) | Displayed `≤3` clarifying questions (`Clarifying Questions (U5)`), accepted answers via `POST /api/runs/{id}/answer` (`200`) | **PASS** |
| **U6** | Open `VerdictCard` (4 gates, 6 scores, evidence) | Eval idea `L25` (*campus second-hand textbook marketplace*, startup goal, 8 h/wk × 12 wk) issued **`PIVOT (BORDERLINE) 73.9/100`** with 4 gates, 6 weighted scores, a reason and evidence ids per dimension, confidence `0.89`, `18` sources on `5` platforms, and 2 sensitivity flips listed (`ui_w4_u6_verdict_card.png`) | **PASS** |
| **U7** | `"What would make this GO?"` → Apply v2 | The card offered three single changes (`raise demand_pain 2.84→4.34 → 81.4`, `raise differentiation 2.98→4.98 → 81.9`, `raise competition 4.32→4.82 → 75.9`). **Apply** on the first stored **v2: `PIVOT 73.9 → GO (STABLE) 81.4/100`** (`ui_w4_u7_whatif_v2.png`) | **PASS** |
| **U8** | Challenge a claim → Critic | **Challenge** on the `demand_pain` claim went through ideation `/challenge-objections` and verdict `/challenge-apply` (both `200`) and stored **v3**; no objection was accepted, so the score stayed `81.4` (`ui_w4_u8_challenge.png`). As on 2026-12-06, a challenge that lowers a score was not observed live; it is covered by unit tests in `services/verdict` | **PASS** (defend path only) |
| **U9** | History + side-by-side compare | `/history` listed the runs; `Compare Selected` rendered the 6-dimension comparison of the two invoice-chaser runs (`NO-GO 53.2` vs `NO-GO` on the feasibility gate; feasibility `3.98` vs `3.08`, `ui_w4_u9_compare.png`) | **PASS** |
| **U10** | Idea with no market data (`"Mars turtle quantum basket compiler"`) | Returned `INSUFFICIENT EVIDENCE` (`Cannot issue a score yet (U10)`), listing missing evidence-backed dimensions | **PASS** |
| **20h vs 200h** | `Overdue invoice chaser for freelancers` at `20h` solo vs `200h` team | `20h` solo (`20 h/wk × 1 wk × 1`): **`NO-GO`**, feasibility gate failed, no score (`ui_w4_20h_nogo.png`). `200h` team (`20 h/wk × 5 wk × 2`): all four gates pass and the verdict is **`NO-GO (BORDERLINE) 53.2/100`** (`ui_w4_200h_verdict.png`): the scorer rates competition `1.2` and differentiation `0.8` (funded competitors such as Alder). More hours remove the hard-gate failure but do not make this idea a GO; no single what-if change reaches `T_go = 75`, so the card shows no what-if list | **PARTIAL** (the gate flips as expected; the idea itself scores low) |
| **Poisoned KB** | Prompt-injection strings sent to `critic` `/sanitize-check` & `/input-rail` | `injections_blocked_total` `0 → 3.0`, `blocked_count=2`, `/input-rail` returned `allowed=False`. No poisoned page was inserted in the live KB; the unchanged score is covered by the recorded test `tests/behaviour/test_poisoned_page.py` | **PARTIAL** |

## 3. Earlier `w2` Results for U6–U9 (2026-12-06, for comparison)

Under `w2` (`T_go 64`, `T_no 40`, `floor 1.0`, v1 scorer on CPU): U6 `Overdue invoice chaser for freelancers` gave `PIVOT (STABLE) 58.3` (`ui_verdict_card.png`); U7 applying `raise demand_pain 1.78→4.78` gave `GO (STABLE) 67.3` (`ui_whatif_v2.png`), which would be `PIVOT` under `w4`; U8 stored `v3` with no objection accepted (`ui_challenge.png`); U9 compared `69.6` vs `NO-GO` (`ui_history_compare.png`); the 200h team run was `PIVOT 58.3`.
