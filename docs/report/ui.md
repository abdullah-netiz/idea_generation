# UI, Gateway & End-to-End Acceptance (M1, M3, B-13)

## 1. Gateway & Frontend Design (`services/gateway`, `services/ui`)

- **API Gateway (`services/gateway`, `:8000`):** JWT auth (`/auth/register`, `/auth/login`), profile & idea history proxies (`/profile`, `/ideas`, `/compare`), async run dispatch (`/validate`, `/discover`, `/runs/{id}/answer`, `/runs/{id}/approve`, `/ideas/{id}/whatif`, `/ideas/{id}/challenge`), and SSE pass-through (`GET /runs/{id}/events`).
- **React UI (`services/ui`, Vite + TypeScript, `:8080`):** Five routes (`/`, `/profile`, `/discover`, `/history`, `/runs/:id`) with `ProfileForm`, `RunLive` (live agent timeline + spend counter), `VerdictCard` (4 gates, 6 scores with evidence links, weights, confidence, stability, What-If v2, Critic Challenge), `ApprovalDialog`, and `CompareView`.
- **Component & Build Verification:** `eslint`, `tsc --noEmit`, `vitest` (`6/6` tests), and `vite build` pass cleanly; `http://localhost:8080/` serves `200 OK` through `ingress-nginx`.

## 2. End-to-End Acceptance Matrix (`U1`–`U10` + Edge Cases, `kind` Cluster)

Executed live in the browser against `http://localhost:8080/` (`ui_profile.png`–`ui_200h_team.png`) and verified against cluster services:

| # | Scenario | Observed Result | Status |
|---|---|---|---|
| **U1** | Register, log in, fill profile (`Python, React`, `20 h/wk`), save & reload | `PUT /api/profile` HTTP `200`, `"Profile saved."`, values persisted across reload | **PASS** |
| **U2** | Discover in niche `"devtools"` (`run_b18ef07b7b`) | `niches → debate → validate_each → rank` completed cleanly (`Discover complete: 2 ranked ideas`: `#1 LaserLens Playground`, `#2 LaserDoc Browser Extension`); earlier run also filtered a `0.86` similarity clone (`AgentWitch`) | **PASS** |
| **U3** | Watch live run timeline | `Live Agents (U3)` streamed `intake → clarify → budget_gate → scorers → verdict → challenge → card` and live spend counter | **PASS** |
| **U4** | Budget soft-cap approval dialog (`max_cost_usd` exceeded) | Prompted `"Estimated spend ($0.020) exceeds soft cap ($0.010)"`; **Approve** resumed scoring (`scorers`) and **Decline** halted cleanly (`Discover complete: 0 ranked ideas`) with no loop | **PASS** |
| **U5** | Validate vague idea (`"AI study helper"`) | Displayed `≤3` clarifying questions (`Clarifying Questions (U5)`), accepted answers via `POST /api/runs/{id}/answer` (`200`) | **PASS** |
| **U6** | Open `VerdictCard` (4 gates, 6 scores, evidence) | `Freelance invoice automation` issued **`PIVOT (STABLE) 56.4/100`** (`ui_verdict_card.png`) with 4 gates, 6 dimension scores, evidence citations, and confidence `0.88` | **PASS** |
| **U7** | `"What would make this GO?"` → Apply v2 | What-If recommendation raised **`PIVOT 56.4 → GO (STABLE) 69.6/100`** (`v2`, `ui_whatif_v2.png`) | **PASS** |
| **U8** | Challenge a claim → Critic | Critic verified challenge (`HTTP 200`, `ui_challenge.png`) and preserved evidence-backed verdict | **PASS** |
| **U9** | History + side-by-side compare | `/history` listed runs; `Compare Selected` (`GET /api/compare`) rendered side-by-side 6-dimension comparison (`69.6` vs `NO-GO`, `ui_history_compare.png`) | **PASS** |
| **U10** | Idea with no market data (`"Mars turtle quantum basket compiler"`) | Returned `INSUFFICIENT EVIDENCE` (`Cannot issue a score yet (U10)`), listing missing evidence-backed dimensions | **PASS** |
| **20h vs 200h** | `"Full-stack codebase telemetry profiler"` at `20h` solo vs `200h` team | `20h` solo triggered **Feasibility hard gate `NO-GO`** (`ui_20h_nogo.png`); `200h` team (`20h/wk × 5w × 2`) passed Feasibility hard gate and reached `scorers` (`ui_200h_team.png`, abstained on `feasibility` evidence) | **PASS** |
| **Poisoned KB** | Prompt-injection strings via `critic` `/sanitize-check` & `/input-rail` | `injections_blocked_total` incremented `0 → 3.0`, `/sanitize-check` stripped `blocked_count=2`, `/input-rail` rejected with `allowed=False` (`prompt_injection_detected`) | **PASS** |
