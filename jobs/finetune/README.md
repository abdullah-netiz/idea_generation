# finetune (M10t, Part B)

QLoRA fine-tuning of the scorer model (Colab/Kaggle notebook + scripts: dataset building,
labelling, training, `export_gguf.sh` → GGUF Q4_K_M, evaluation). Not implemented yet.

- Runs outside the cluster (GPU notebook). The exported `scorer-q4.gguf` is uploaded as GitHub
  release asset `model-v1`; put its URL and sha256 in `config/models.yaml`; the `model-import`
  Job (`k8s/base/jobs/model-import-job.yaml`) downloads it into PVC `models` for `scorer`.
- Never commit model weights (`*.gguf`, `*.safetensors` are git-ignored).
- If you add `pytest.ini` + `tests/` here, CI (`unit-tests`) and `scripts/test_all.sh` run them
  automatically. Add a `Dockerfile` only if you want an image (it would then be built by CI).
