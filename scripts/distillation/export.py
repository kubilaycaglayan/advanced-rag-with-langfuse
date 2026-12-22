"""Merge the selected adapter into a new directory and produce protected GGUF artifacts."""
import argparse
import json
import os
import shutil
import subprocess
from hashlib import sha256
from pathlib import Path

import torch
from dotenv import dotenv_values
from langfuse import Langfuse
from peft import PeftModel
from transformers import AutoModelForCausalLM, AutoTokenizer

from scripts.distillation.runtime import (
    check_resources,
    digest,
    exclusive,
    save_json,
    verify_file,
    verify_observation,
)


def file_record(path):
    checksum = sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(8 * 1024**2), b""):
            checksum.update(block)
    return {"sha256": checksum.hexdigest(), "bytes": path.stat().st_size}


def export(args):
    if args.output.exists():
        raise FileExistsError(args.output)
    best = json.loads((args.training / "completed.json").read_text())
    checkpoint = args.training / best["checkpoint"]
    if checkpoint.parent != args.training or not checkpoint.is_dir():
        raise ValueError("Invalid selected checkpoint")
    check_resources(args.output.parent, min_ram=45, min_disk=100)
    configuration = json.loads((args.training / "configuration.json").read_text())
    if Path(configuration["base"]).resolve() != args.base.resolve():
        raise ValueError("Export base differs from training base")
    dataset = verify_file(Path(configuration["dataset"]))
    if digest(dataset) != configuration["dataset_sha256"]:
        raise ValueError("Training dataset changed")
    if best != json.loads((args.training / "best.json").read_text()):
        raise ValueError("Completed checkpoint differs from best checkpoint")
    progress = [json.loads(line) for line in (args.training / "progress.jsonl").read_text().splitlines()]
    selected = min((row for row in progress if "validation_loss" in row),
                   key=lambda row: row["validation_loss"])
    if (selected["step"], selected["validation_loss"]) != (best["step"], best["validation_loss"]):
        raise ValueError("Selected checkpoint is not the validation minimum")
    args.output.mkdir(parents=True)
    print(json.dumps({"stage": "merge", "checkpoint": str(checkpoint)}), flush=True)
    torch.set_num_threads(4)
    base = AutoModelForCausalLM.from_pretrained(args.base, local_files_only=True,
                                               dtype=torch.bfloat16, device_map={"": "cpu"})
    model = PeftModel.from_pretrained(base, checkpoint, local_files_only=True).merge_and_unload(safe_merge=True)
    merged = args.output / "merged"
    model.save_pretrained(merged, safe_serialization=True, max_shard_size="4GB")
    tokenizer = AutoTokenizer.from_pretrained(args.base, local_files_only=True)
    tokenizer.save_pretrained(merged)
    del model, base
    f16 = args.output / "model-f16.gguf"
    print(json.dumps({"stage": "convert_f16"}), flush=True)
    subprocess.run([os.sys.executable, str(args.converter), str(merged), "--outfile", str(f16),
                    "--outtype", "f16"], check=True)
    # The supplied tool bundle has read-only executable bits on this host.
    # Copy only the executable and point the loader at its original libraries.
    quantizer = args.output / "llama-quantize"
    shutil.copyfile(args.quantizer, quantizer)
    quantizer.chmod(0o700)
    environment = {**os.environ, "LD_LIBRARY_PATH": str(args.quantizer.parent)}
    outputs = {}
    for name, kind in (("q4km", "Q4_K_M"), ("q8", "Q8_0")):
        check_resources(args.output)
        target = args.output / f"model-{name}.gguf"
        print(json.dumps({"stage": "quantize", "kind": kind}), flush=True)
        subprocess.run([str(quantizer), str(f16), str(target), kind, "8"], env=environment, check=True)
        outputs[name] = {"file": target.name, **file_record(target)}
    outputs["f16"] = {"file": f16.name, **file_record(f16)}
    manifest = {"training": str(args.training), "selected": best,
                "training_configuration": configuration,
                "source_commit": subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip(),
                "source_status": subprocess.check_output(["git", "status", "--porcelain"], text=True),
                "command": os.sys.argv, "converter": {"path": str(args.converter), **file_record(args.converter)},
                "quantizer": {"path": str(args.quantizer), **file_record(args.quantizer)},
                "adapter": file_record(checkpoint / "adapter_model.safetensors"),
                "merged": {str(path.relative_to(merged)): file_record(path)
                           for path in sorted(merged.iterdir()) if path.is_file()}, "gguf": outputs}
    save_json(args.output / "artifacts.json", manifest)
    return manifest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("base", "training", "output", "converter", "quantizer"):
        parser.add_argument("--" + name, type=Path, required=True)
    args = parser.parse_args()
    with exclusive(args.output.parent):
        values = dotenv_values(".env")
        client = Langfuse(public_key=values["LANGFUSE_PUBLIC_KEY"],
                          secret_key=values["LANGFUSE_SECRET_KEY"], base_url="http://127.0.0.1:28420")
        with client.start_as_current_observation(name="v2.33 distillation export", as_type="span",
                                               input={key: str(value) for key, value in vars(args).items()}) as span:
            manifest = export(args)
            span.update(output=manifest)
            save_json(args.output / "export-trace.json", {"trace": span.trace_id, "observation": span.id})
        verify_observation(client, span.trace_id, span.id, "v2.33 distillation export")


if __name__ == "__main__":
    main()
