"""Merge the selected adapter into a new directory and produce protected GGUF artifacts."""
import argparse
import json
import os
import shutil
import subprocess
from hashlib import sha256
from pathlib import Path

import torch
from peft import PeftModel
from transformers import AutoModelForCausalLM, AutoTokenizer

from scripts.distillation.runtime import check_resources, exclusive, save_json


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
    args.output.mkdir(parents=True)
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
        subprocess.run([str(quantizer), str(f16), str(target), kind, "8"], env=environment, check=True)
        with target.open("rb") as stream:
            checksum = sha256()
            for block in iter(lambda: stream.read(8 * 1024**2), b""):
                checksum.update(block)
        outputs[name] = {"file": target.name, "sha256": checksum.hexdigest(), "bytes": target.stat().st_size}
    save_json(args.output / "artifacts.json", {"training": str(args.training), "selected": best,
              "converter_sha256": sha256(args.converter.read_bytes()).hexdigest(), "gguf": outputs})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("base", "training", "output", "converter", "quantizer"):
        parser.add_argument("--" + name, type=Path, required=True)
    args = parser.parse_args()
    with exclusive(args.output.parent):
        export(args)


if __name__ == "__main__":
    main()
