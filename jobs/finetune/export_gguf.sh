#!/usr/bin/env bash
# Merge LoRA adapter into base HF model and quantize to GGUF Q4_K_M using llama.cpp.
# Usage: bash jobs/finetune/export_gguf.sh <merged_hf_dir> <out_gguf_path>
set -euo pipefail

MERGED_DIR="${1:-./merged_model}"
OUT_GGUF="${2:-./scorer-q4.gguf}"
LLAMA_CPP_DIR="${LLAMA_CPP_DIR:-./llama.cpp}"

if [ ! -d "$LLAMA_CPP_DIR" ]; then
  git clone --depth 1 https://github.com/ggml-org/llama.cpp "$LLAMA_CPP_DIR"
fi

cmake -B "$LLAMA_CPP_DIR/build" -S "$LLAMA_CPP_DIR" -DLLAMA_CURL=OFF
cmake --build "$LLAMA_CPP_DIR/build" --target llama-quantize -j4

F16_GGUF="/tmp/scorer-f16.gguf"
python "$LLAMA_CPP_DIR/convert_hf_to_gguf.py" "$MERGED_DIR" --outfile "$F16_GGUF" --outtype f16
"$LLAMA_CPP_DIR/build/bin/llama-quantize" "$F16_GGUF" "$OUT_GGUF" Q4_K_M
rm -f "$F16_GGUF"

sha256sum "$OUT_GGUF"
ls -lh "$OUT_GGUF"
