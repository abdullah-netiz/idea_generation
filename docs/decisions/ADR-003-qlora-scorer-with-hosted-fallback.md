# ADR-003: Fine-tuned QLoRA local scorer with hosted fallback

| Field | Content |
|-------|---------|
| **Status** | Accepted |
| **Author** | Member B |
| **Date** | 2026-12-06 |
| **Context** | Scoring 6 dimensions per idea across Evaluate (40 ideas × 6 = 240 calls) and Discover (up to 5 candidates × 6 = 30 calls) with a hosted LLM costs tokens, suffers from schema drift under compact prompts, and risks rate limits. At the same time, our target deployment runs on a CPU-only 16 GB laptop without a local GPU. |
| **Options** | (1) Hosted LLM only (`openai/gpt-oss-120b` / OpenRouter), (2) Unfine-tuned small local model (`Qwen2.5-1.5B-Instruct` Q4_K_M), (3) QLoRA fine-tuned `Qwen2.5-1.5B-Instruct` exported to Q4_K_M GGUF (`986 MB`) served via `llama.cpp` sidecar (`SCORER_MODE=local`) with automatic hosted fallback on schema/HTTP failure (`SCORER_MODE=auto`). |
| **Decision** | (3) Fine-tuned `scorer-lora` (`v1`, Q4_K_M GGUF, SHA-256 `da5884fa...`) stored in GitHub Release `model-v1` and downloaded by `job/model-import` into the `models` PVC. `deploy/scorer` runs `ghcr.io/ggml-org/llama.cpp:server` as a localhost sidecar (`127.0.0.1:8081`) with `SCORER_CACHE=1` and `hosted` fallback enabled in `auto` mode. |
| **Why** | On the 72-example held-out test set (`jobs/finetune/results/comparison.json`), `base` (`0%` valid JSON, `1,181.7 ms` p50) and `hosted` (`0%` valid JSON under the compact training prompt, `1,687.5 ms` p50, `$0.000063`/call) failed strict `ScoreOut` JSON + evidence-ID validation, whereas `fine_tuned` achieved `100%` valid JSON, `100%` real evidence IDs, `900.2 ms` p50 (`1,070.4 ms` p95), and `$0` marginal cost. |
| **Cost** | The `models` PVC holds a `986 MB` GGUF binary, `deploy/scorer` needs `2Gi` RAM (`1.5Gi` request) for `llama.cpp`, and over-representation of abstentions in training data (`88/238`) caused conservative `null`-score abstentions (`MAE = 2.708`, `within_1_pt_rate = 0.167`) requiring future data rebalancing. |
| **AI use** | Training/eval scripts (`jobs/finetune/`) and ADR drafted with an AI assistant; dataset split (`238/72`), 72 hand-checked test labels, Colab T4 run, GGUF SHA-256, and `comparison.json` metrics verified by us. |
