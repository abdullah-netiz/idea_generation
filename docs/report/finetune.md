# Fine-Tuning Report (M10 / M10t)

## 1. Dataset & Split

- **Source & Size:** `310` dimension-scoring examples drafted from KB evidence (`demand_pain`, `competition`, `differentiation`, `feasibility`, `risk`, `learning`), split strictly at the idea level with **zero overlap** into:
  - `jobs/finetune/data/train.jsonl`: `238` examples (`88` abstentions where evidence was insufficient)
  - `jobs/finetune/data/test.jsonl`: `72` hand-checked held-out examples (`12` ideas × `6` dimensions)
- **Target schema (`ScoreOut`):** Strict JSON with `score` (`0..5` or `null` when abstaining), `confidence` (`0..1`), `evidence_ids` (must exist in the prompt's `<evidence>` block), `claims`, `features`, and `abstain_reason`.

## 2. Training & Quantisation Settings

- **Base model:** `Qwen/Qwen2.5-1.5B-Instruct`, 4-bit NF4 QLoRA, LoRA `r=16`, `alpha=32`, `dropout=0.05` on all attention and MLP projections, 3 epochs, batch `2 × 4`, lr `2e-4` cosine, seed 42 (`jobs/finetune/README.md`).
- **v1 (`model-v1`, deployed until 2026-12-07):** Unsloth on Colab T4 (`train_unsloth.ipynb`), trained on `train.jsonl` with the loss on the whole conversation. Merged and quantised to `Q4_K_M` GGUF (`986,048,224` bytes, SHA-256 `da5884faf95816e58dd8b5f9927337dba1f2580730853de04be9dc3cf6def745`, the value in `config/models.yaml`; the previous report text had a typo), GitHub Release asset `model-v1/scorer-q4.gguf`, imported into the `models` PVC by `k8s/base/jobs/model-import-job.yaml`.
- **v2 (2026-12-07; v2b deployed as `model-v2`):** `rebalance.py` capped abstentions at 15% (`train_v2.jsonl`: 176 rows, 26 abstentions, every scored row kept, same idea split). `train_local.py` (same recipe with transformers + peft + trl, RTX 4000 Ada, about 3.7 min per run): **v2a** with whole-conversation loss, **v2b** with `--completion-only` (loss on the JSON answer only). Both were converted with llama.cpp (`convert_hf_to_gguf.py`, `llama-quantize Q4_K_M`). v2b is published as GitHub Release asset `model-v2/scorer-v2b-q4.gguf` (`986,048,160` bytes, SHA-256 `47ee5253daa153d8b596ac25bd37885a00b92dcfd02945c96a448f52808300c1`, in `config/models.yaml` `version: v2`); the model-import Job verified the hash and wrote it to the `models` PVC.
- **Serving (`deploy/scorer`):** in `k8s/base`, a `ghcr.io/ggml-org/llama.cpp:server` sidecar (`127.0.0.1:8081`, CPU) paired with the Python `scorer` container (`SCORER_MODE=local`, `SCORER_CACHE=1`). **In the local cluster (`k8s/overlays/local/scorer-gpu-ollama.yaml`) the same GGUF is served by Ollama on the laptop GPU** (model `scorer-lora:v2`, created from the release file with `temperature 0`, `num_ctx 4096`; Ollama applies the Qwen ChatML template stored in the GGUF), reached through the bridge described in Platform §5, with `LLAMA_MAX_INFLIGHT=3` in the scorer and `SCORER_MAX_INFLIGHT=3` in validators. The scorer's readiness check accepts Ollama's `/v1/models` when `/health` is missing.

## 3. Evaluation Comparison (`n = 72` hand-checked held-out examples)

All rows come from `jobs/finetune/evaluate.py` on `data/test_meta.jsonl` (`jobs/finetune/results/comparison.json` for the stored 2026-12-05 rows, `jobs/finetune/results/v2/` for the rest). "llama.cpp CPU" rows serve the Q4_K_M GGUF with `llama-server` on 4 CPU threads, which is how the cluster runs the scorer; "4-bit HF" rows run the adapter in transformers on a GPU, as the notebook did.

| Model / runtime | Valid JSON | Real evidence ids | MAE | Within ±1 | Abstained (of 72) | p50 / p95 latency (ms) | Cost / score |
|---|---:|---:|---:|---:|---:|---:|---:|
| base Qwen2.5-1.5B-Instruct, 4-bit HF, Colab T4 (stored 2026-12-05) | 0.0% | 0.0% | — | 0.0% | 0 | 1182 / 2699 | $0.000000 |
| base Qwen2.5-1.5B-Instruct, 4-bit HF, local RTX 4000 Ada | 0.0% | 0.0% | — | 0.0% | 0 | 967 / 2169 | $0.000000 |
| v1 adapter, 4-bit HF, Colab T4 (stored, the number in the old report) | 100.0% | 100.0% | 2.708 | 16.7% | 72 | 900 / 1070 | $0.000000 |
| v1 GGUF Q4_K_M (model-v1, deployed), llama.cpp CPU 4 threads | 97.2% | 91.7% | 1.786 | 44.3% | 40 | 3879 / 4558 | $0.000000 |
| v2a: rebalanced data, whole-conversation loss, 4-bit HF | 100.0% | 98.6% | 2.597 | 19.4% | 70 | 1301 / 1801 | $0.000000 |
| v2a GGUF Q4_K_M, llama.cpp CPU 4 threads | 59.7% | 55.6% | 2.333 | 26.2% | 37 | 3743 / 4564 | $0.000000 |
| v2b: rebalanced data, answer-only loss, 4-bit HF | 100.0% | 100.0% | 2.056 | 33.3% | 60 | 1281 / 2117 | $0.000000 |
| v2b GGUF Q4_K_M, llama.cpp CPU 4 threads | 100.0% | 80.6% | 1.179 | 64.2% | 15 | 4687 / 5770 | $0.000000 |
| **v2b GGUF Q4_K_M (model-v2, deployed), Ollama on RTX 4000 Ada GPU** | 100.0% | 86.1% | 1.254 | 63.1% | 12 | **463** / 574 | $0.000000 |
| hosted qwen/qwen3.8-27b with schema (stored 2026-12-05, not re-run: no API key) | 100.0% | 88.9% | 0.365 | 93.7% | 1 | 6570 / 16910 | $0.000154 |

- **The old report measured the adapter, not the deployed model.** Its fine-tuned row (`MAE 2.708`, `100%` valid JSON, `100%` real evidence) is the 4-bit HF run on Colab, in which v1 **abstained on all 72 examples**: valid JSON and "real evidence" are then trivially 100% (an abstention with no ids passes both), and the 16.7% within ±1 point is the 9 examples the human also abstained on plus 3 the human scored 0–1. The GGUF that is actually deployed behaves differently: `MAE 1.786`, 40 abstentions. The cause of the gap between the two runtimes was not investigated.
- **Base model:** wraps its JSON in markdown fences or uses other keys, so `0%` valid contract JSON in both base runs.
- **v2b is the best fine-tuned model on the deployed runtime:** `MAE 1.179` (v1 `1.786`), `64.2%` within ±1 (v1 `44.3%`), `100%` valid JSON, 15 abstentions (v1 40), with p50 latency `4.7 s` vs `3.9 s` (it now writes a score and a reason instead of abstaining). Its 14 evidence-rule failures are all abstentions that still list evidence ids; none cites an id that is not in its prompt (checked on the stored output text). It is **deployed** as `model-v2`. On the GPU (Ollama, same file) the quality is about the same (`MAE 1.254`, `63.1%` within ±1; the small difference comes from a different runtime and sampler, not a different model) and p50 latency drops **ten-fold to `463 ms`**. Effect on the system: the 40-idea evaluation took about 5 minutes instead of about 30, and scorer failures fell from `222/240` (old baseline) to `0/240` (Verdict §6).
- **Hosted model** is still far more accurate (`MAE 0.365`) at `$0.000154` per score and `6.6 s` p50, but it was not re-run (no API key on the machine used for v2). The metric also favours it: when the human abstained and a model gave a score, `evaluate.py` leaves that example out of the MAE. The hosted model scored all 9 such examples, v2b 5 and v1 2.

## 4. One Case Where Fine-Tuning Did Not Help

- **`ft_07__risk`** (CI-failure triage tool): the human gave `4.0`, the hosted model `4.0`. v2b abstained (`score: null`, error `4.0` points) although its own reason says the idea "handles standard CI/CD data (builds, logs) without regulated PII or legal blockers", which matches rubric level 4. The model has learned the JSON contract and when evidence is thin, but with 150 scored training examples spread over six dimensions it still falls back to abstaining on risk and feasibility questions that need judgement rather than counting evidence. More scored examples per dimension (the guide asks for all score levels in every dimension) is the next step, not more epochs: the v2b eval loss was flat from epoch 2 to 3 (`0.845 → 0.851`).
