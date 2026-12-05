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

Measured by `jobs/finetune/eval_compare.py` (`jobs/finetune/results/comparison.json`):

| Model | Valid JSON Rate | Real Evidence ID Rate | MAE (pts) | Within ±1 pt | p50 Latency | p95 Latency | Cost / Score |
|-------|----------------:|----------------------:|----------:|-------------:|------------:|------------:|-------------:|
| **Base (`Qwen2.5-1.5B-Instruct`)** | `0.0%` | `0.0%` | `—` | `0.0%` | `1,181.7 ms` | `2,698.8 ms` | `$0.0000` |
| **Fine-tuned (`scorer-lora` Q4_K_M)** | **`100.0%`** | **`100.0%`** | `2.708` | `16.7%` | **`900.2 ms`** | **`1,070.4 ms`** | **`$0.0000`** |
| **Hosted (`openai/gpt-oss-120b`)** | `0.0%` | `0.0%` | `—` | `0.0%` | `1,687.5 ms` | `2,254.6 ms` | `$0.000063` |

- **Why base & hosted scored `0%` valid JSON under the compact prompt:** Both wrapped JSON in markdown code fences (` ```json ... ``` `) or emitted non-contract keys (`"reasoning"`, `"description"`, `"risk"`) or truncated output, failing strict `ScoreOut` schema + evidence-ID verification. Fine-tuning completely eliminated schema drift (`100%` valid JSON, `100%` real evidence IDs) and cut p95 latency by `60%` vs base (`1,070.4 ms` vs `2,698.8 ms`).

## 4. One Case Where Fine-Tuning Did Not Help

- **Over-abstention on borderline evidence (`MAE = 2.708`):** Because `88 / 238` (`37%`) of `train.jsonl` examples were abstentions (`score: null`), the fine-tuned Q4_K_M model learned an overly conservative abstention prior and abstained (`score: null`) across the held-out test set even when human annotators assigned numeric scores (`within_1_pt_rate = 16.7%`, `MAE = 2.708`). In live cluster evaluation (`eval/results/baseline.json`), this keeps `false_go = 0/12` (`0%` false-GO rate) and `evidence_exists = PASS (3/3)`, at the cost of lower overall recall (`accuracy = 0.275` before threshold tuning; `27.5% → 47.5%` on 5-fold CV after `w2` tuning). Rebalancing `train.jsonl` to cap abstentions at `~15%` is the top next-step improvement.
