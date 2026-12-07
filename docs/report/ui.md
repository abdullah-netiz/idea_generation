# UI, Gateway & End-to-End Acceptance (M1, M3, B-13)

## 1. Gateway & Frontend Design (`services/gateway`, `services/ui`)

- **API Gateway (`services/gateway`, `:8000`):** JWT auth (`/auth/register`, `/auth/login`), profile & idea history proxies (`/profile`, `/ideas`, `/compare`), async run dispatch (`/validate`, `/discover`, `/runs/{id}/answer`, `/runs/{id}/approve`, `/ideas/{id}/whatif`, `/ideas/{id}/challenge`), and SSE pass-through (`GET /runs/{id}/events`).
- **React UI (`services/ui`, Vite + TypeScript, `:8080`):** Five routes (`/`, `/profile`, `/discover`, `/history`, `/runs/:id`) with `ProfileForm`, `RunLive` (live agent timeline + spend counter), `VerdictCard` (4 gates, 6 scores with evidence links, weights, confidence, stability, What-If v2, Critic Challenge), `ApprovalDialog`, and `CompareView`.
- **Component & Build Verification:** `eslint`, `tsc --noEmit`, `vitest` (`6/6` tests), and `vite build` pass cleanly; `http://localhost:8080/` serves `200 OK` through `ingress-nginx`.

## 2. End-to-End Acceptance Matrix (`U1`–`U10` + Edge Cases, `kind` Cluster)

Executed live in the browser against `http://localhost:8080/` (screenshots in the appendix) and verified against cluster services. These runs used the `w2` thresholds then deployed (`T_go = 64`, `T_no = 40`, `floor = 1.0`). With the restored `T_go = 70` (ADR-005), the U7 version 2 at `67.3` would be `PIVOT`, not `GO`; the U6 `58.3` stays `PIVOT`. U6–U9 need re-running before they are quoted with the current thresholds.


| # | Scenario | Observed Result | Status |
|---|---|---|---|
| **U1** | Register, log in, fill profile (`Python, React`, `20 h/wk`), save & reload | `PUT /api/profile` HTTP `200`, `"Profile saved."`, values persisted across reload | **PASS** |
| **U2** | Discover in niche `"devtools"` (`run_b18ef07b7b`) | `niches → debate → validate_each → rank` completed cleanly (`Discover complete: 2 ranked ideas`: `#1 LaserLens Playground`, `#2 LaserDoc Browser Extension`); both ideas were badged `INSUFFICIENT EVIDENCE`; earlier run also filtered a `0.86` similarity clone (`AgentWitch`) | **PASS** |
| **U3** | Watch live run timeline | `Live Agents (U3)` streamed `intake → clarify → budget_gate → scorers → verdict → challenge → card` and live spend counter | **PASS** |
| **U4** | Budget soft-cap approval dialog (`max_cost_usd` exceeded) | Prompted `"Estimated spend ($0.020) exceeds soft cap ($0.010)"`; **Approve** resumed scoring (`scorers`) and **Decline** halted cleanly (`Discover complete: 0 ranked ideas`) with no loop | **PASS** |
| **U5** | Validate vague idea (`"AI study helper"`) | Displayed `≤3` clarifying questions (`Clarifying Questions (U5)`), accepted answers via `POST /api/runs/{id}/answer` (`200`) | **PASS** |
| **U6** | Open `VerdictCard` (4 gates, 6 scores, evidence) | `Overdue invoice chaser for freelancers` issued **`PIVOT (STABLE) 58.3/100`** (`run_11e8b97820`, `ui_verdict_card.png`) with 4 gates, 6 scores and evidence ids. Verdicts vary between runs: a similar invoice idea gave `PIVOT 56.4`, then `INSUFFICIENT EVIDENCE` when `demand_pain` abstained | **PASS** (not repeatable) |
| **U7** | `"What would make this GO?"` → Apply v2 | Applying `raise demand_pain 1.78→4.78` produced `v2`: **`PIVOT 58.3 → GO (STABLE) 67.3/100`** (`run_b567246053`, `ui_whatif_v2.png`) | **PASS** |
| **U8** | Challenge a claim → Critic | Challenging the `competition` claim returned HTTP `200` and stored `v3` (`run_f34f704b8d`, `ui_challenge.png`); no objection was accepted, so the score stayed `67.3`. A challenge that lowers a score was not observed live | **PASS** (defend path only) |
| **U9** | History + side-by-side compare | `/history` listed runs; `Compare Selected` (`GET /api/compare`) rendered side-by-side 6-dimension comparison (`69.6` vs `NO-GO`, `ui_history_compare.png`) | **PASS** |
| **U10** | Idea with no market data (`"Mars turtle quantum basket compiler"`) | Returned `INSUFFICIENT EVIDENCE` (`Cannot issue a score yet (U10)`), listing missing evidence-backed dimensions | **PASS** |
| **20h vs 200h** | `Overdue invoice chaser for freelancers` at `20h` solo vs `200h` team | `20h` solo: **`NO-GO`**, feasibility gate (`needs 46 h, has 20 h`, `ui_20h_nogo.png`). `200h` team (`20h/wk × 5w × 2`): all gates passed and the verdict was **`PIVOT 58.3`** (`ui_verdict_card.png`), not the expected `GO`; `GO` was reached only with the what-if change | **PARTIAL** |
| **Poisoned KB** | Prompt-injection strings sent to `critic` `/sanitize-check` & `/input-rail` | `injections_blocked_total` `0 → 3.0`, `blocked_count=2`, `/input-rail` returned `allowed=False`. No poisoned page was inserted in the live KB; the unchanged score is covered by the recorded test `tests/behaviour/test_poisoned_page.py` | **PARTIAL** |
