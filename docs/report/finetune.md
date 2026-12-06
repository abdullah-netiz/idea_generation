# Fine-Tuning Report (M10 / M10t)

## 1. Dataset & Split

- **Source & Size:** `310` dimension-scoring examples drafted from KB evidence (`demand_pain`, `competition`, `differentiation`, `feasibility`, `risk`, `learning`), split strictly at the idea level with **zero overlap** into:
  - `jobs/finetune/data/train.jsonl`: `238` examples (`88` abstentions where evidence was insufficient)
  - `jobs/finetune/data/test.jsonl`: `72` hand-checked held-out examples (`12` ideas × `6` dimensions)
- **Target schema (`ScoreOut`):** Strict JSON with `score` (`0..5` or `null` when abstaining), `confidence` (`0..1`), `evidence_ids` (must exist in the prompt's `<evidence>` block), `claims`, `features`, and `abstain_reason`.

## 2. Training & Quantisation Settings

- **Base model:** `Qwen/Qwen2.5-1.5B-Instruct`
- **Method:** QLoRA (`Unsloth`, 4-bit NF4 base, LoRA rank/alpha tuned for structured JSON extraction on Google Colab T4)
- **Export & Distribution:** Merged and quantised to `Q4_K_M` GGUF (`986,048,224` bytes, SHA-256 `da5884faf95816c58dd8b5f9927337dba1f2580730853de04be9dc3cf6def745`), published as GitHub Release asset `model-v1/scorer-q4.gguf`, and imported into the cluster's `models` PVC via `k8s/base/jobs/model-import-job.yaml`.
- **Serving (`deploy/scorer`):** `ghcr.io/ggml-org/llama.cpp:server` sidecar (`127.0.0.1:8081`) paired with the Python `scorer` container (`SCORER_MODE=local`, `SCORER_CACHE=1`).

## 3. Evaluation Comparison (`n = 72` Held-Out Examples)

Measured by `jobs/finetune/evaluate.py` (`jobs/finetune/results/comparison.json`) with JSON schema & `json_mode` enabled on hosted calls (`in=$0.15/M`, `out=$0.45/M`):

| Model | Valid JSON Rate | Real Evidence ID Rate | MAE (pts) | Within ±1 pt | p50 Latency | p95 Latency | Cost / Score |
|-------|----------------:|----------------------:|----------:|-------------:|------------:|------------:|-------------:|
| **Base (`Qwen2.5-1.5B-Instruct`)** | `0.0%` | `0.0%` | `—` | `0.0%` | `1,181.7 ms` | `2,698.8 ms` | `$0.0000` |
| **Fine-tuned (`scorer-lora` Q4_K_M)** | **`100.0%`** | **`100.0%`** | `2.708` | `16.7%` | **`900.2 ms`** | **`1,070.4 ms`** | **`$0.0000`** |
| **Hosted (`qwen/qwen3.8-27b`, schema)** | `100.0%` | `88.9%` | **`0.365`** | **`93.7%`** | `6,569.8 ms` | `16,910.2 ms` | `$0.000154` |

- **Base vs Fine-tuned vs Hosted:** Under the compact local prompt, the un-tuned `Qwen2.5-1.5B-Instruct` base model wrapped JSON in markdown fences (` ```json ... ``` `) or emitted non-contract keys (`"reasoning"`, `"description"`, `"risk"`), scoring `0.0%` strict contract JSON and `0.0%` real evidence IDs. Fine-tuning eliminated schema drift (`100.0%` valid JSON, `100.0%` real evidence IDs) and achieved **`7.3×` lower p50 latency** (`900.2 ms` vs `6,569.8 ms`) and **`15.8×` lower p95 latency** (`1,070.4 ms` vs `16,910.2 ms`) at **`$0.0000` cost** vs the schema-enabled hosted model (`qwen/qwen3.8-27b`), which achieved higher scoring accuracy (`MAE = 0.365`, `93.7%` within ±1 pt) at `88.9%` real evidence ID compliance.

## 4. One Case Where Fine-Tuning Did Not Help

- **Over-abstention on borderline evidence (`ft_08__risk`, `MAE = 2.708`):** Because `88 / 238` (`37%`) of `train.jsonl` examples were abstentions (`score: null`), `scorer-lora` learned an overly conservative abstention prior (`within_1_pt_rate = 16.7%`, `MAE = 2.708`), abstaining on cases such as `ft_08__risk` (`human = 5.0`, `fine_tuned = null`, error `5.0`, whereas `hosted = 5.0`, error `0.0`). In `services/scorer`, `SCORER_FALLBACK_ON_ABSTAIN=1` mitigates this in production by falling back to the hosted model when `>= 2` evidence items are present. Rebalancing `train.jsonl` to cap abstentions at `~15%` is the top next-step improvement.
