# Fine-Tuning (M10 / M10t)

**Data.** `310` dimension-scoring examples drafted from KB evidence, split by idea with zero overlap: `238` train (`88` abstentions), `72` hand-checked test (12 ideas × 6 dimensions). Target: strict JSON `ScoreOut` (`score` 0–5 or `null` to abstain, `confidence`, `evidence_ids` that must appear in the prompt, `claims`, `abstain_reason`). For v2, `rebalance.py` capped abstentions at 15% (`176` rows, every scored row kept).

**Settings.** `Qwen2.5-1.5B-Instruct`, 4-bit NF4 QLoRA, LoRA `r 16`, `alpha 32`, dropout `0.05` on attention and MLP, 3 epochs, batch `2 × 4`, lr `2e-4` cosine, seed 42. v1: Unsloth on a Colab T4, loss on the whole conversation. v2a / v2b: same recipe locally (transformers + peft + trl, ~3.7 min per run); v2b puts the loss on the JSON answer only. Merged and quantised to `Q4_K_M` GGUF with llama.cpp; release assets `model-v1/scorer-q4.gguf` and `model-v2/scorer-v2b-q4.gguf` (`986 MB`, SHA-256 checked by the model-import Job). Serving: base manifests use a llama.cpp CPU sidecar; the local cluster serves the same file from Ollama on the GPU.

**Comparison** (`jobs/finetune/evaluate.py`, 72 test examples; CPU rows = llama.cpp, 4 threads; all local runs cost `$0`):

| Model / runtime | Valid JSON | Real evidence ids | MAE | Within ±1 | Abstained | p50 / p95 ms | Cost / score |
|---|---:|---:|---:|---:|---:|---:|---:|
| base Qwen2.5-1.5B, 4-bit HF | 0.0% | 0.0% | — | 0.0% | 0 | 967 / 2169 | $0 |
| v1 adapter, 4-bit HF (Colab; the old report's row) | 100% | 100% | 2.708 | 16.7% | **72** | 900 / 1070 | $0 |
| v1 GGUF, llama.cpp CPU | 97.2% | 91.7% | 1.786 | 44.3% | 40 | 3879 / 4558 | $0 |
| v2a GGUF (whole-conversation loss), CPU | 59.7% | 55.6% | 2.333 | 26.2% | 37 | 3743 / 4564 | $0 |
| v2b GGUF (answer-only loss), CPU | 100% | 80.6% | **1.179** | **64.2%** | 15 | 4687 / 5770 | $0 |
| **v2b GGUF, Ollama GPU (deployed)** | 100% | 86.1% | 1.254 | 63.1% | 12 | **463** / 574 | $0 |
| hosted (stored 2026-12-05, not re-run: no key) | 100% | 88.9% | 0.365 | 93.7% | 1 | 6570 / 16910 | $0.000154 |

- The old report's fine-tuned row was the adapter in transformers, which **abstained on all 72 examples**; valid JSON and real-evidence are then trivially 100%. The deployed GGUF behaves differently; the cause of the runtime gap was not investigated.
- The base model wraps JSON in markdown fences or uses other keys: `0%` valid contract JSON.
- **v2b is the best fine-tuned model** and is deployed: MAE down by a third against v1, 15 abstentions instead of 40, no evidence id outside its prompt (its evidence-rule failures are abstentions that still list ids). On the GPU it scores in `463 ms` p50, ten times faster than on CPU, which took scorer failures in the evaluation from `222/240` to `0/240`.
- The hosted model is still far more accurate. The metric also favours it: examples where the human abstained but a model scored are left out of MAE; the hosted model scored all 9 of those, v2b 5.

**One case where fine-tuning did not help: `ft_07__risk`** (CI-failure triage tool). Human `4.0`, hosted `4.0`; v2b abstained, although its own reason says the idea "handles standard CI/CD data (builds, logs) without regulated PII or legal blockers", which is rubric level 4. With ~150 scored examples spread over six dimensions it falls back to abstaining on judgement questions. More scored examples per dimension is the next step, not more epochs: v2b's eval loss was flat from epoch 2 to 3 (`0.845 → 0.851`).
