"""Measure memory and forward/backward cost without saving or training an adapter."""
import argparse
import json
import time
from contextlib import nullcontext
from pathlib import Path

import torch
from dotenv import dotenv_values
from langfuse import Langfuse
from torch.nn.attention import SDPBackend, sdpa_kernel
from transformers import AutoTokenizer

from scripts.distillation.runtime import check_resources, save_json, verify_observation
from scripts.distillation.tokens import encode
from scripts.distillation.train import loss, make_model


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--base", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--flash", action="store_true")
    parser.add_argument("--causal-sdpa", action="store_true")
    args = parser.parse_args()
    if args.output.exists():
        raise FileExistsError(args.output)
    torch.set_num_threads(4)
    torch.manual_seed(233)
    fraction = 0.60
    required = torch.cuda.get_device_properties(0).total_memory / 2**30 * fraction + 4
    check_resources(args.root, min_gtt=required)
    torch.cuda.set_per_process_memory_fraction(fraction)
    tokenizer = AutoTokenizer.from_pretrained(args.base, local_files_only=True)
    turns = []
    for path in sorted((args.root / "teacher").glob("*/*.json")):
        row = json.loads(path.read_text())
        if row["summary"]["rejection"]:
            continue
        example = {**row["example"], "teacher_trace": row["summary"]["trace"]}
        turns.extend(encode(tokenizer, example))
    turns.sort(key=lambda t: t.input_ids.numel())
    if not turns:
        raise ValueError("No verified teacher examples")
    chosen = [turns[i] for i in sorted({0, len(turns) // 2, len(turns) - 1})]
    values = dotenv_values(".env")
    client = Langfuse(public_key=values["LANGFUSE_PUBLIC_KEY"],
                      secret_key=values["LANGFUSE_SECRET_KEY"], base_url="http://127.0.0.1:28420")
    with client.start_as_current_observation(name="v2.33 ROCm backward probe", as_type="span",
                                             input={"base": str(args.base), "fraction": fraction,
                                                    "flash": args.flash,
                                                    "causal_sdpa": args.causal_sdpa}) as span:
        model = make_model(args.base)
        model.train()
        results = []
        for turn in chosen:
            stats = check_resources(args.root)
            model.zero_grad(set_to_none=True)
            torch.cuda.reset_peak_memory_stats()
            torch.cuda.synchronize()
            start = time.monotonic()
            with sdpa_kernel(SDPBackend.FLASH_ATTENTION) if args.flash else nullcontext():
                with torch.autocast("cuda", dtype=torch.bfloat16):
                    value = loss(model, turn, causal_sdpa=args.causal_sdpa)
                if not torch.isfinite(value):
                    raise RuntimeError("Non-finite probe loss")
                value.backward()
            torch.cuda.synchronize()
            result = {"tokens": turn.input_ids.numel(), "targets": turn.targets,
                      "seconds": time.monotonic() - start, "loss": value.detach().item(),
                      "gpu_peak_gib": torch.cuda.max_memory_allocated() / 2**30,
                      "resources": stats}
            results.append(result)
            span.update(output=results)
            print(json.dumps(result), flush=True)
        save_json(args.output, {"trace": span.trace_id, "observation": span.id, "results": results})
    verify_observation(client, span.trace_id, span.id, "v2.33 ROCm backward probe")


if __name__ == "__main__":
    main()
