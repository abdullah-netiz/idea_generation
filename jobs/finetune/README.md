# finetune (M10t, Part B)

Offline QLoRA fine-tuning pipeline for the M10 rubric scorer (`1.5B`–`3B` open model).

## Workflow

1. **Build raw examples from M6 (`kb`)** (port-forward `svc/kb` to `localhost:8106` first):
   ```bash
   kubectl -n idea-validator port-forward svc/kb 8106:8000 &
   python jobs/finetune/build_dataset.py --kb-url http://localhost:8106 --per-dimension 60
   ```
2. **Draft labels with hosted LLM** (uses `HOSTED_LLM_*` from `.env`):
   ```bash
   python jobs/finetune/draft_labels.py
   ```
3. **Hand-check at least 60 examples** (these become the held-out test set):
   ```bash
   python jobs/finetune/review_cli.py --target 72
   ```
4. **Split 80/20 by `idea_id` and verify zero leakage**:
   ```bash
   python jobs/finetune/split.py --check
   ```
5. **Train QLoRA on Colab / Kaggle (free T4 GPU)**:
   - Upload `jobs/finetune/train_unsloth.ipynb`, `data/train.jsonl`, and `data/test.jsonl`.
   - Run all cells to train and export `scorer-q4.gguf` (`Q4_K_M`).
   - Upload `scorer-q4.gguf` as GitHub release asset `model-v1`, then set `scorer.gguf_url` and `scorer.sha256` in `config/models.yaml`.
6. **Evaluate base vs. fine-tuned vs. hosted** on the hand-checked test set:
   ```bash
   python jobs/finetune/evaluate.py --out jobs/finetune/results/comparison.json
   ```

## Training Settings

| Parameter | Value |
|-----------|-------|
| Base model | `Qwen/Qwen2.5-1.5B-Instruct` |
| Quantisation (train) | 4-bit NF4 (QLoRA via Unsloth) |
| LoRA rank / alpha / dropout | `r=16`, `alpha=32`, `dropout=0.05` |
| Learning rate / scheduler | `2e-4`, cosine |
| Epochs / effective batch / seq | `3` epochs, batch `8` (`2 x 4`), `max_seq_len=2048` |
| Export quantisation | `GGUF Q4_K_M` (`scorer-q4.gguf`) |
