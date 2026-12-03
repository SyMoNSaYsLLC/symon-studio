"""Train and independently reload a supervised LoRA adapter on the pinned native Qwen base."""
import argparse
import json
from pathlib import Path
import random
import re
import sys
import time

from scripts.training.base import ADAPTER_ALIAS, BASE_ID, DEFAULT_BASE, REVISION, ROOT, sha256, verify_base
from runtime.config import checked_model_path

FIXTURE = Path(__file__).with_name("routing-fixture.json")


def read_dataset(path):
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or not isinstance(data.get("system"), str) or not data["system"].strip():
        raise ValueError("Supply a system instruction.")
    seen = set()
    for split in ("train", "evaluation"):
        rows = data.get(split)
        if not isinstance(rows, list) or not rows:
            raise ValueError(f"Empty or invalid {split} split.")
        for row in rows:
            if not isinstance(row, list) or len(row) != 2 or not all(isinstance(x, str) and x.strip() for x in row):
                raise ValueError("Each example must contain a prompt and an answer.")
            key = " ".join(row[0].casefold().split())
            if key in seen:
                raise ValueError("Repeated prompt within or across splits.")
            seen.add(key)
    return data


def train(args):
    import peft
    import torch
    import transformers
    from peft import LoraConfig, PeftModel, get_peft_model
    from transformers import AutoModelForCausalLM, AutoTokenizer, GenerationConfig

    if args.device == "cuda" and not torch.cuda.is_available():
        raise ValueError("CUDA training was requested but this PyTorch build cannot use CUDA.")
    if args.device == "cuda" and not torch.cuda.is_bf16_supported():
        raise ValueError("This CUDA training profile requires BF16 support.")
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,60}", args.run):
        raise ValueError("Use a new lowercase run name with letters, digits or hyphens.")
    if not 1 <= args.steps <= 10000 or not 1 <= args.threads <= 64:
        raise ValueError("Choose 1–10000 steps and 1–64 CPU threads.")
    verify_base(args.base)
    dataset = read_dataset(args.data)
    dest = checked_model_path(ROOT / "models", f"adapters/lora/{args.run}/adapter_model.safetensors").parent
    dest.mkdir(parents=True, exist_ok=False)
    torch.manual_seed(42)
    torch.set_num_threads(args.threads)
    dtype = torch.float32 if args.device == "cpu" else torch.bfloat16
    tokenizer = AutoTokenizer.from_pretrained(args.base, local_files_only=True, trust_remote_code=False)
    generation = GenerationConfig(do_sample=False, max_new_tokens=32, eos_token_id=tokenizer.eos_token_id,
                                  pad_token_id=tokenizer.pad_token_id)

    def load_model():
        return AutoModelForCausalLM.from_pretrained(args.base, local_files_only=True, trust_remote_code=False,
                                                    use_safetensors=True, dtype=dtype).to(args.device)

    def encode(row):
        prompt, answer = row
        prefix = tokenizer.apply_chat_template([{"role": "system", "content": dataset["system"]},
                                                {"role": "user", "content": prompt}],
                                               tokenize=True, add_generation_prompt=True)
        suffix = tokenizer.encode(answer, add_special_tokens=False) + [tokenizer.eos_token_id]
        if len(prefix) + len(suffix) > 512 or len(suffix) > generation.max_new_tokens:
            raise ValueError("Example exceeds the 512-token sequence or 32-token answer budget.")
        return torch.tensor([prefix + suffix], device=args.device), len(prefix), answer

    def loss_on(model, sample):
        ids, length, _ = sample
        labels = ids.clone()
        labels[:, :length] = -100
        return model(input_ids=ids, labels=labels, use_cache=False).loss

    def evaluate(model, samples):
        model.eval()
        loss_sum = 0.0
        correct = []
        with torch.inference_mode():
            for sample in samples:
                ids, length, answer = sample
                loss_sum += loss_on(model, sample).item()
                tokens = model.generate(input_ids=ids[:, :length], generation_config=generation)
                prediction = tokenizer.decode(tokens[0, length:], skip_special_tokens=True).strip()
                correct.append(prediction == answer)
        return {"mean_example_loss": loss_sum / len(samples), "exact_match": sum(correct), "examples": len(samples)}

    learning = [encode(row) for row in dataset["train"]]
    held_out = [encode(row) for row in dataset["evaluation"]]
    model = load_model()
    baseline = evaluate(model, held_out)
    config = LoraConfig(r=8, lora_alpha=16, target_modules=["q_proj", "v_proj"], bias="none",
                        lora_dropout=0.0, task_type="CAUSAL_LM")
    model = get_peft_model(model, config)
    trainable = [p for name, p in model.named_parameters() if p.requires_grad]
    if any("lora_" not in name for name, p in model.named_parameters() if p.requires_grad):
        raise RuntimeError("Found an unfrozen base parameter.")
    optimizer = torch.optim.AdamW(trainable, lr=0.001, weight_decay=0)
    randomizer = random.Random(42)
    indices = list(range(len(learning)))
    start = time.monotonic()
    model.train()
    for step in range(args.steps):
        if step % len(learning) == 0:
            randomizer.shuffle(indices)
        optimizer.zero_grad(set_to_none=True)
        loss = loss_on(model, learning[indices[step % len(learning)]])
        loss.backward()
        torch.nn.utils.clip_grad_norm_(trainable, 1.0)
        optimizer.step()
    seconds = round(time.monotonic() - start, 3)
    adapted = evaluate(model, held_out)
    model.peft_config["default"].base_model_name_or_path = BASE_ID
    model.peft_config["default"].revision = REVISION
    model.save_pretrained(dest, safe_serialization=True, save_embedding_layers=False)
    parameter_count = sum(p.numel() for p in trainable)
    del model, trainable, optimizer, loss
    reloaded = PeftModel.from_pretrained(load_model(), dest, is_trainable=False, local_files_only=True)
    reloaded_scores = evaluate(reloaded, held_out)
    verify_base(args.base)
    qualified = (adapted["mean_example_loss"] < baseline["mean_example_loss"]
                 and adapted["exact_match"] > baseline["exact_match"]
                 and adapted["exact_match"] == reloaded_scores["exact_match"]
                 and abs(adapted["mean_example_loss"] - reloaded_scores["mean_example_loss"]) < 1e-4)
    result = {"alias": ADAPTER_ALIAS, "base": BASE_ID, "revision": REVISION, "dataset_sha256": sha256(args.data),
              "adapter_sha256": sha256(dest / "adapter_model.safetensors"),
              "adapter_config_sha256": sha256(dest / "adapter_config.json"), "device": args.device,
              "dtype": str(dtype), "threads": args.threads, "seed": 42, "steps": args.steps,
              "train_examples": len(learning), "trainable_parameters": parameter_count,
              "torch": torch.__version__, "transformers": transformers.__version__, "peft": peft.__version__,
              "training_seconds": seconds, "baseline": baseline, "trained": adapted, "reloaded": reloaded_scores,
              "qualified": qualified}
    (dest / "qualification.json").write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(result, indent=2), flush=True)
    return 0 if qualified else 1


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--base", type=Path, default=DEFAULT_BASE)
    cli.add_argument("--data", type=Path, default=FIXTURE)
    cli.add_argument("--run", required=True, help="Fresh directory name under models/adapters/lora.")
    cli.add_argument("--device", choices=["cpu", "cuda"], default="cpu")
    cli.add_argument("--threads", type=int, default=4)
    cli.add_argument("--steps", type=int, default=48)
    try:
        sys.exit(train(cli.parse_args()))
    except (OSError, ValueError) as error:
        cli.exit(1, str(error) + "\n")
