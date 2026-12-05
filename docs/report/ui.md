# UI, Gateway & End-to-End Acceptance (M1, M3, B-13)

## 1. Gateway & Frontend Design (`services/gateway`, `services/ui`)

- **API Gateway (`services/gateway`, `:8000`):** JWT auth (`/auth/register`, `/auth/login`), profile & idea history proxies (`/profile`, `/ideas`, `/compare`), async run dispatch (`/validate`, `/discover`, `/runs/{id}/answer`, `/runs/{id}/approve`, `/ideas/{id}/whatif`, `/ideas/{id}/challenge`), and SSE pass-through (`GET /runs/{id}/events`).
- **React UI (`services/ui`, Vite + TypeScript, `:8080`):** Five routes (`/`, `/profile`, `/discover`, `/history`, `/runs/:id`) with `ProfileForm`, `RunLive` (live agent timeline + spend counter), `VerdictCard` (4 gates, 6 scores with evidence links, weights, confidence, stability, What-If v2, Critic Challenge), `ApprovalDialog`, and `CompareView`.
- **Component & Build Verification:** `eslint`, `tsc --noEmit`, `vitest` (`6/6` tests), and `vite build` pass cleanly; `http://localhost:8080/` serves `200 OK` through `ingress-nginx`.

## 2. End-to-End Acceptance Matrix (`U1`–`U10`, `kind` Cluster)

Executed sequentially in a live browser against `http://localhost:8080/` (`user_id: u_a5e0ffc339e0`):

| # | Scenario | Observed Result | Status |
|---|---|---|---|
| **U1** | Register, log in, fill profile (`Python, React`, `20 h/wk`), save & reload | `PUT /api/profile` HTTP `200`, `"Profile saved."`, values persisted across reload | **PASS** |
| **U2** | Discover in niche `"devtools"` | `niches` → `debate` ran; `ideation` hit Groq `429 rate_limit_exceeded` (`200k` TPD exhausted on `qwen/qwen3.8-27b`) | **BLOCKED (external LLM quota)** |
| **U3** | Watch live run timeline | `Live Agents (U3)` streamed `intake → clarify → budget_gate → scorers → verdict → challenge → card` and spend counter | **PASS** |
| **U4** | Budget soft-cap approval dialog | Covered by `orchestrator` unit tests (`test_budget_pause_and_approve_or_decline`); live `max_cost_usd` trigger not re-run in UI | **UNIT-TESTED** |
| **U5** | Validate vague idea (`"AI study helper"`) | Displayed `≤3` clarifying questions (`Clarifying Questions (U5)`), accepted answers via `POST /api/runs/{id}/answer` (`200`) | **PASS** |
| **U6** | Open `VerdictCard` (4 gates, 6 scores, evidence) | `Freelance invoice automation` scored `demand_pain=1.44`, `competition=3.42` (`16` sources, `3` platforms, conf `0.88`), but abstained on remaining dims (`scorer-lora` abstention prior / Groq 429) | **PARTIAL (`INSUFFICIENT_EVIDENCE`)** |
| **U7** | `"What would make this GO?"` → Apply v2 | Blocked in UI because `U6` abstained (`INSUFFICIENT_EVIDENCE` has no what-if button); verified in `services/verdict` (`103` tests) | **UNIT-TESTED** |
| **U8** | Challenge a claim → Critic | Blocked in UI because `U6` abstained; `critic` service verified (`6` unit tests + live `/sanitize-check` `200 OK`) | **UNIT-TESTED** |
| **U9** | History + side-by-side compare | `/history` listed all runs; `Compare Selected` (`GET /api/compare`) rendered 6-dimension comparison (`demand_pain=1.44`, `competition=3.42` vs `—`) | **PASS** |
| **U10** | Idea with no market data (`"Mars turtle quantum basket compiler"`) | Returned `INSUFFICIENT EVIDENCE` (`Cannot issue a score yet (U10)`), listing missing evidence-backed dimensions | **PASS** |
