# Scorer v2 experiments (2026-12-07)

All rows use the same 72 hand-checked test examples (`data/test_meta.jsonl`) and `evaluate.py`
scoring. "llama.cpp CPU" rows are measured the way the cluster serves the scorer: a Q4_K_M GGUF in
`llama-server` (build b13041, CPU, 4 threads, ctx 4096, temperature 0). "4-bit HF" rows are the
adapter on the 4-bit NF4 base in transformers (greedy, 220 new tokens), as in the notebook.
`summary.json` holds the same numbers.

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
| hosted qwen/qwen3.8-27b with schema (stored 2026-12-05, not re-run: no API key) | 100.0% | 88.9% | 0.365 | 93.7% | 1 | 6570 / 16910 | $0.000154 |

## What was done

1. `rebalance.py`: `train.jsonl` (238 rows, 88 = 37% abstentions) → `train_v2.jsonl` (176 rows,
   26 = 14.8% abstentions, every scored row kept, seed 42).
2. **v2a** (`train_local.py`, notebook recipe, loss on the whole conversation): still abstains on
   70/72 in HF; as a GGUF 29/72 outputs are not valid JSON. Not usable.
3. **v2b** (same data and settings, `--completion-only`: loss on the JSON answer only): best
   fine-tuned result on the deployed runtime (MAE 1.179, 64.2% within ±1 point, 100% valid JSON,
   15 abstentions vs 40 for v1). Its 14 evidence-rule failures are all abstentions that still list
   evidence ids; none of them cites an id missing from its prompt (checked on the stored 300 characters).
   The hosted model is still clearly more accurate.

Training logs: `v2a_train_log.json`, `v2b_train_log.json` (RTX 4000 Ada, ~3.7 min each). The two
eval losses are not comparable (v2a over the whole sequence, v2b over the answer only).

## Not done here

- v2b is **not deployed**: `config/models.yaml` still points at release `model-v1`. To ship it,
  upload `scorer-v2b-q4.gguf` (986,048,160 bytes, SHA-256
  `47ee5253daa153d8b596ac25bd37885a00b92dcfd02945c96a448f52808300c1`) as release asset
  `model-v2`, set `scorer.gguf_url` / `scorer.sha256`, re-run the model-import Job and the
  40-idea evaluation.
- The hosted row was not re-run (no API key on the machine used).
- The same adapter scores very differently in 4-bit HF and as a merged Q4_K_M GGUF (e.g. v1: 72 vs
  40 abstentions). The cause was not investigated; the GGUF rows are the ones that match production.
