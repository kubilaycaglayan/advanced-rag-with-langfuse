"""Verify native HF and Ollama prompts on every accepted pilot conversation prefix."""
import argparse
import json
from pathlib import Path

import requests
from dotenv import dotenv_values
from langfuse import Langfuse
from transformers import AutoTokenizer

from scripts.distillation.runtime import digest, save_json, verify_observation
from scripts.distillation.tokens import TOOL, render


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--base", type=Path, required=True)
    parser.add_argument("--model", required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.output.exists():
        raise FileExistsError(args.output)
    tokenizer = AutoTokenizer.from_pretrained(args.base, local_files_only=True)
    values = dotenv_values(".env")
    client = Langfuse(public_key=values["LANGFUSE_PUBLIC_KEY"],
                      secret_key=values["LANGFUSE_SECRET_KEY"], base_url="http://127.0.0.1:28420")
    results = []
    with client.start_as_current_observation(name="v2.33 native renderer parity", as_type="span",
                                             input={"base": str(args.base), "model": args.model}) as span:
        for path in sorted((args.root / "teacher").glob("*/*.json")):
            record = json.loads(path.read_text())
            if record["summary"]["rejection"]:
                continue
            example = record["example"]
            for index, message in enumerate(example["messages"]):
                if message["role"] != "assistant":
                    continue
                messages = example["messages"][:index]
                payload = {"model": args.model, "think": False, "stream": False,
                           "_debug_render_only": True, "messages": messages, "tools": example["tools"]}
                response = requests.post("http://127.0.0.1:11439/api/chat", json=payload, timeout=60)
                response.raise_for_status()
                actual = response.json()["_debug_info"]["rendered_template"]
                expected = render(tokenizer, messages, example["tools"], prompt=True)
                check = {"teacher_trace": record["summary"]["trace"], "index": index,
                         "full_equal": actual == expected,
                         "tool_tags_equal": TOOL.findall(actual) == TOOL.findall(expected),
                         "tool_tags": len(TOOL.findall(actual)), "sha256": digest(actual)}
                if actual != expected:
                    check.update(actual=actual, expected=expected)
                results.append(check)
        summary = {"cases": len(results), "full_equal": sum(r["full_equal"] for r in results),
                   "tool_tags_equal": sum(r["tool_tags_equal"] for r in results)}
        span.update(output=summary)
        save_json(args.output, {"trace": span.trace_id, "summary": summary, "results": results})
    verify_observation(client, span.trace_id, span.id, "v2.33 native renderer parity")
    print(json.dumps({"trace": span.trace_id, **summary}), flush=True)
    if not results or not all(row["full_equal"] for row in results):
        raise RuntimeError("Native prompt parity failed")


if __name__ == "__main__":
    main()
