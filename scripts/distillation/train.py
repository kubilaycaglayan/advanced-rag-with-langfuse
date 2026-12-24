"""Train assistant-only Qwen3 LoRA on a frozen, verified local dataset."""
import argparse
import json
import math
import random
import shutil
import subprocess
import time
from contextlib import nullcontext
from importlib.metadata import version
from pathlib import Path

import torch
from dotenv import dotenv_values
from langfuse import Langfuse
from peft import LoraConfig, get_peft_model
from torch.nn.attention import SDPBackend, sdpa_kernel
from transformers import AutoModelForCausalLM, AutoTokenizer

from scripts.distillation.runtime import (
    check_resources,
    exclusive,
    save_json,
    verify_file,
    verify_observation,
)
from scripts.distillation.tokens import encode


def loss(model, turn, *, causal_sdpa=False):
    device = next(model.parameters()).device
    positions = torch.arange(turn.start - 1, turn.labels.numel() - 1, device=device)
    options = {}
    if causal_sdpa:
        if getattr(model.config, "use_sliding_window", False):
            raise ValueError("The unpadded causal path requires full attention")
        # Each example is one unpadded sequence with no cache. Let SDPA apply
        # its causal mask internally so fused ROCm kernels remain available.
        options["attention_mask"] = {"full_attention": None}
    logits = model(input_ids=turn.input_ids[None].to(device), use_cache=False,
                   logits_to_keep=positions, **options).logits[0]
    return torch.nn.functional.cross_entropy(logits.float(), turn.labels[turn.start:].to(device))


def evaluate(model, turns, directory, *, flash=False, causal_sdpa=False):
    model.eval()
    total, tokens = 0.0, 0
    with torch.inference_mode(), sdpa_kernel(SDPBackend.FLASH_ATTENTION) if flash else nullcontext():
        for turn in turns:
            check_resources(directory)
            with torch.autocast("cuda", dtype=torch.bfloat16):
                value = loss(model, turn, causal_sdpa=causal_sdpa)
            total += value.item() * turn.targets
            tokens += turn.targets
    model.train()
    return total / tokens


def make_model(base):
    model = AutoModelForCausalLM.from_pretrained(
        base, local_files_only=True, dtype=torch.bfloat16,
        attn_implementation="sdpa", device_map={"": "cuda:0"})
    model.config.use_cache = False
    model = get_peft_model(model, LoraConfig(
        r=32, lora_alpha=64, lora_dropout=0.05, task_type="CAUSAL_LM",
        target_modules=["q_proj", "k_proj", "v_proj", "o_proj", "gate_proj", "up_proj", "down_proj"]))
    model.gradient_checkpointing_enable(gradient_checkpointing_kwargs={"use_reentrant": False})
    model.enable_input_require_grads()
    return model


def train(args):
    if args.output.exists():
        raise FileExistsError(args.output)
    data = verify_file(args.dataset)
    if len(data["train"]) + len(data["validation"]) < 400 or not data["validation"]:
        raise ValueError("A verified dataset with validation is required")
    if not torch.cuda.is_available() or not torch.version.hip:
        raise RuntimeError("Expected the existing ROCm PyTorch installation")
    required_gtt = torch.cuda.get_device_properties(0).total_memory / 2**30 * args.gpu_memory_fraction + 4
    check_resources(args.output.parent, min_gtt=required_gtt)
    torch.set_num_threads(4)
    torch.cuda.set_per_process_memory_fraction(args.gpu_memory_fraction)
    random.seed(args.seed)
    torch.manual_seed(args.seed)
    tokenizer = AutoTokenizer.from_pretrained(args.base, local_files_only=True)
    folds = {key: [turn for row in data[key] for turn in encode(tokenizer, row)]
             for key in ("train", "validation")}
    args.output.mkdir(parents=True)
    configuration = {"base": str(args.base), "dataset": str(args.dataset),
                     "dataset_sha256": json.loads(args.dataset.read_text())["sha256"],
                     "epochs": args.epochs, "accumulation": args.accumulation, "seed": args.seed,
                     "rank": 32, "alpha": 64, "dropout": 0.05, "learning_rate": 8e-5,
                     "gpu_memory_fraction": args.gpu_memory_fraction,
                     "flash": args.flash, "causal_sdpa": args.causal_sdpa,
                     "context": 16384, "precision": "bfloat16",
                     "source_commit": subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip(),
                     "source_status": subprocess.check_output(["git", "status", "--porcelain"], text=True),
                     "software": {"torch": torch.__version__, "hip": torch.version.hip,
                                  "transformers": version("transformers"), "peft": version("peft")},
                     "gpu": torch.cuda.get_device_name(0),
                     "turns": {k: len(v) for k, v in folds.items()}}
    save_json(args.output / "configuration.json", configuration)
    values = dotenv_values(".env")
    client = Langfuse(public_key=values["LANGFUSE_PUBLIC_KEY"],
                      secret_key=values["LANGFUSE_SECRET_KEY"], base_url="http://127.0.0.1:28420")
    model = make_model(args.base)
    parameters = [p for p in model.parameters() if p.requires_grad]
    configuration["trainable_parameters"] = sum(p.numel() for p in parameters)
    configuration["total_parameters"] = sum(p.numel() for p in model.parameters())
    save_json(args.output / "configuration.json", configuration)
    optimizer = torch.optim.AdamW(parameters, lr=8e-5)
    per_epoch = math.ceil(len(folds["train"]) / args.accumulation)
    steps = per_epoch * args.epochs
    warmup = max(1, math.ceil(steps * 0.05))
    best = float("inf")
    step = 0
    start = time.monotonic()
    with client.start_as_current_observation(name="v2.33 LoRA training", as_type="span",
                                             input=configuration) as span:
        evaluation_options = {"flash": args.flash, "causal_sdpa": args.causal_sdpa}
        initial = evaluate(model, folds["validation"], args.output, **evaluation_options)
        print(json.dumps({"initial_validation_loss": initial, "trace": span.trace_id}), flush=True)
        for epoch in range(args.epochs):
            turns = list(folds["train"])
            random.Random(args.seed + epoch).shuffle(turns)
            for offset in range(0, len(turns), args.accumulation):
                stats = check_resources(args.output)
                batch = turns[offset:offset + args.accumulation]
                optimizer.zero_grad(set_to_none=True)
                train_loss = 0.0
                for turn in batch:
                    with sdpa_kernel(SDPBackend.FLASH_ATTENTION) if args.flash else nullcontext():
                        with torch.autocast("cuda", dtype=torch.bfloat16):
                            value = loss(model, turn, causal_sdpa=args.causal_sdpa)
                        if not torch.isfinite(value):
                            raise RuntimeError("Non-finite training loss")
                        train_loss += value.detach().item()
                        (value / len(batch)).backward()
                gradient_norm = torch.nn.utils.clip_grad_norm_(parameters, 1.0, error_if_nonfinite=True)
                factor = ((step + 1) / warmup if step < warmup else
                          (1 + math.cos(math.pi * (step - warmup) / max(1, steps - warmup))) / 2)
                for group in optimizer.param_groups:
                    group["lr"] = 8e-5 * factor
                optimizer.step()
                step += 1
                record = {"epoch": epoch + (offset + len(batch)) / len(turns), "step": step,
                          "loss": train_loss / len(batch), "learning_rate": 8e-5 * factor,
                          "elapsed": time.monotonic() - start, "resources": stats,
                          "gradient_norm": gradient_norm.item(),
                          "gpu_peak_gib": torch.cuda.max_memory_allocated() / 2**30}
                if offset // args.accumulation + 1 in {math.ceil(per_epoch / 2), per_epoch}:
                    validation = evaluate(model, folds["validation"], args.output, **evaluation_options)
                    record["validation_loss"] = validation
                    target = args.output / f"checkpoint-{step}"
                    model.save_pretrained(target, safe_serialization=True)
                    tokenizer.save_pretrained(target)
                    temporary = target / "trainer-state.tmp"
                    torch.save({"optimizer": optimizer.state_dict(), "step": step, "epoch": epoch,
                                "next_offset": offset + len(batch), "best": min(best, validation),
                                "cpu_rng": torch.get_rng_state(), "cuda_rng": torch.cuda.get_rng_state_all(),
                                "dataset_sha256": configuration["dataset_sha256"]}, temporary)
                    temporary.replace(target / "trainer-state.pt")
                    save_json(args.output / "latest.json", {"checkpoint": target.name, "step": step})
                    if validation < best:
                        best = validation
                        save_json(args.output / "best.json", {"checkpoint": target.name,
                                  "validation_loss": best, "step": step})
                    client.create_score(trace_id=span.trace_id, name="validation_loss",
                                        value=validation, data_type="NUMERIC", metadata={"step": step})
                with (args.output / "progress.jsonl").open("a") as log:
                    log.write(json.dumps(record) + "\n")
                print(json.dumps(record), flush=True)
                client.create_score(trace_id=span.trace_id, name="train_loss", value=record["loss"],
                                    data_type="NUMERIC", metadata={k: v for k, v in record.items() if k != "loss"})
                span.update(output=record)
                client.flush()
        span.update(output={"best_validation_loss": best, "initial_validation_loss": initial,
                            "steps": step, "elapsed": time.monotonic() - start})
    verify_observation(client, span.trace_id, span.id, "v2.33 LoRA training")
    shutil.copyfile(args.output / "best.json", args.output / "completed.json")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", type=Path, required=True)
    parser.add_argument("--dataset", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--epochs", type=int, default=2)
    parser.add_argument("--accumulation", type=int, default=8)
    parser.add_argument("--seed", type=int, default=233)
    parser.add_argument("--gpu-memory-fraction", type=float, default=0.60)
    parser.add_argument("--flash", action="store_true")
    parser.add_argument("--causal-sdpa", action="store_true")
    args = parser.parse_args()
    if args.epochs < 1 or args.accumulation < 1:
        parser.error("Expected positive training dimensions")
    if not 0 < args.gpu_memory_fraction <= 0.76:
        parser.error("GPU allocator fraction must be positive and at most 0.76")
    with exclusive(args.output.parent):
        train(args)


if __name__ == "__main__":
    main()
