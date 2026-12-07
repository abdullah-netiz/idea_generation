"""Train the scorer QLoRA adapter on a local CUDA GPU (alternative to train_unsloth.ipynb).

Same recipe as the notebook (Qwen2.5-1.5B-Instruct in 4-bit NF4, LoRA r=16 / alpha=32 /
dropout=0.05 on all attention and MLP projections, 3 epochs, batch 2 x 4, lr 2e-4 cosine,
warmup 10, weight decay 0.01, 8-bit AdamW, seed 42, greedy decoding with 220 new tokens),
written with plain transformers + peft + trl so it runs without Unsloth.

    pip install torch==2.6.0 --index-url https://download.pytorch.org/whl/cu124
    pip install transformers==4.51.3 peft==0.15.2 trl==0.17.0 bitsandbytes==0.45.5 \\
                accelerate==1.6.0 datasets==3.5.0
    python jobs/finetune/train_local.py --train data/train_v2.jsonl --out-dir runs/v2

Writes into --out-dir: base_preds.json and ft_preds.json (same format as the notebook, for
evaluate.py --base-preds/--ft-preds), train_log.json (settings and losses), adapter/ and
merged/ (fp16 model with the adapter merged in, input for export_gguf.sh). Weights are not
committed (see .gitignore); publish the GGUF as a release asset.
"""

from __future__ import annotations

import argparse
import json
import time
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
BASE_MODEL = "Qwen/Qwen2.5-1.5B-Instruct"
SETTINGS: dict[str, Any] = {
    "base_model": BASE_MODEL,
    "quantisation": "4-bit NF4 (bitsandbytes), bf16 compute",
    "lora": {
        "r": 16,
        "alpha": 32,
        "dropout": 0.05,
        "target_modules": [
            "q_proj",
            "k_proj",
            "v_proj",
            "o_proj",
            "gate_proj",
            "up_proj",
            "down_proj",
        ],
    },
    "epochs": 3,
    "per_device_batch": 2,
    "grad_accum": 4,
    "learning_rate": 2e-4,
    "scheduler": "cosine",
    "warmup_steps": 10,
    "weight_decay": 0.01,
    "optimizer": "paged_adamw_8bit",
    "max_seq_len": 2048,
    "seed": 42,
    "decoding": {"max_new_tokens": 220, "do_sample": False},
}


def read_jsonl(p: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in p.open(encoding="utf-8") if line.strip()]


def predict(model: Any, tok: Any, rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    import torch

    model.eval()
    preds = []
    for row in rows:
        prompt = tok.apply_chat_template(
            row["messages"][:2], tokenize=False, add_generation_prompt=True
        )
        inputs = tok([prompt], return_tensors="pt").to(model.device)
        torch.cuda.synchronize()
        t0 = time.perf_counter()
        with torch.no_grad():
            out = model.generate(
                **inputs, max_new_tokens=220, do_sample=False, pad_token_id=tok.eos_token_id
            )
        torch.cuda.synchronize()
        lat = (time.perf_counter() - t0) * 1000.0
        gen = tok.decode(out[0][inputs["input_ids"].shape[1] :], skip_special_tokens=True)
        preds.append({"raw_text": gen, "latency_ms": round(lat, 1)})
    return preds


def main() -> int:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    ap.add_argument("--train", type=Path, default=HERE / "data" / "train_v2.jsonl")
    ap.add_argument("--test", type=Path, default=HERE / "data" / "test.jsonl")
    ap.add_argument("--out-dir", type=Path, default=HERE / "runs" / "v2")
    ap.add_argument("--skip-base", action="store_true", help="do not predict with the base model")
    ap.add_argument(
        "--completion-only",
        action="store_true",
        help="compute the loss on the assistant answer only (the notebook trains on the whole "
        "conversation, where the long prompt dominates the loss)",
    )
    ap.add_argument("--epochs", type=int, default=SETTINGS["epochs"])
    args = ap.parse_args()
    SETTINGS["epochs"] = args.epochs
    SETTINGS["loss_on"] = "assistant answer only" if args.completion_only else "whole conversation"

    import torch
    from datasets import Dataset
    from peft import LoraConfig, PeftModel, get_peft_model, prepare_model_for_kbit_training
    from transformers import AutoModelForCausalLM, AutoTokenizer, BitsAndBytesConfig, set_seed
    from trl import DataCollatorForCompletionOnlyLM, SFTConfig, SFTTrainer

    set_seed(SETTINGS["seed"])
    out_dir: Path = args.out_dir
    out_dir.mkdir(parents=True, exist_ok=True)
    train_rows = read_jsonl(args.train)
    test_rows = read_jsonl(args.test)

    tok = AutoTokenizer.from_pretrained(BASE_MODEL)
    bnb = BitsAndBytesConfig(
        load_in_4bit=True,
        bnb_4bit_quant_type="nf4",
        bnb_4bit_compute_dtype=torch.bfloat16,
        bnb_4bit_use_double_quant=True,
    )
    model = AutoModelForCausalLM.from_pretrained(
        BASE_MODEL, quantization_config=bnb, device_map={"": 0}, torch_dtype=torch.bfloat16
    )

    if not args.skip_base:
        base_preds = predict(model, tok, test_rows)
        (out_dir / "base_preds.json").write_text(json.dumps(base_preds, indent=2))

    model = prepare_model_for_kbit_training(model, use_gradient_checkpointing=True)
    lora = SETTINGS["lora"]
    model = get_peft_model(
        model,
        LoraConfig(
            r=lora["r"],
            lora_alpha=lora["alpha"],
            lora_dropout=lora["dropout"],
            bias="none",
            target_modules=lora["target_modules"],
            task_type="CAUSAL_LM",
        ),
    )

    def as_text(rows: list[dict[str, Any]]) -> Dataset:
        return Dataset.from_list(
            [
                {
                    "text": tok.apply_chat_template(
                        r["messages"], tokenize=False, add_generation_prompt=False
                    )
                }
                for r in rows
            ]
        )

    cfg = SFTConfig(
        output_dir=str(out_dir / "checkpoints"),
        dataset_text_field="text",
        max_seq_length=SETTINGS["max_seq_len"],
        per_device_train_batch_size=SETTINGS["per_device_batch"],
        gradient_accumulation_steps=SETTINGS["grad_accum"],
        warmup_steps=SETTINGS["warmup_steps"],
        num_train_epochs=SETTINGS["epochs"],
        learning_rate=SETTINGS["learning_rate"],
        lr_scheduler_type=SETTINGS["scheduler"],
        weight_decay=SETTINGS["weight_decay"],
        optim=SETTINGS["optimizer"],
        bf16=True,
        logging_steps=5,
        eval_strategy="epoch",
        save_strategy="no",
        seed=SETTINGS["seed"],
        report_to="none",
        gradient_checkpointing=True,
    )
    # Qwen2.5 chat template: the answer starts after this marker
    collator = (
        DataCollatorForCompletionOnlyLM("<|im_start|>assistant\n", tokenizer=tok)
        if args.completion_only
        else None
    )
    trainer = SFTTrainer(
        model=model,
        args=cfg,
        train_dataset=as_text(train_rows),
        eval_dataset=as_text(test_rows),
        processing_class=tok,
        data_collator=collator,
    )
    t0 = time.time()
    result = trainer.train()
    train_s = time.time() - t0

    ft_preds = predict(trainer.model, tok, test_rows)
    (out_dir / "ft_preds.json").write_text(json.dumps(ft_preds, indent=2))
    trainer.model.save_pretrained(out_dir / "adapter")
    tok.save_pretrained(out_dir / "adapter")

    log = {
        "settings": SETTINGS,
        "train_file": str(args.train),
        "n_train": len(train_rows),
        "n_test": len(test_rows),
        "train_seconds": round(train_s, 1),
        "train_loss": result.training_loss,
        "log_history": trainer.state.log_history,
        "gpu": torch.cuda.get_device_name(0),
    }
    (out_dir / "train_log.json").write_text(json.dumps(log, indent=2))

    # merge the adapter into a bf16 copy of the base model for GGUF export
    del trainer, model
    torch.cuda.empty_cache()
    base = AutoModelForCausalLM.from_pretrained(BASE_MODEL, torch_dtype=torch.bfloat16)
    merged = PeftModel.from_pretrained(base, out_dir / "adapter").merge_and_unload()
    merged.save_pretrained(out_dir / "merged", safe_serialization=True)
    tok.save_pretrained(out_dir / "merged")
    print(json.dumps({k: log[k] for k in ("n_train", "train_seconds", "train_loss")}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
