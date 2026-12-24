"""Run the frozen three tool turns and two cited final turns through one backend."""
import argparse
import json
import re
import time
from pathlib import Path

import jsonschema
import requests
import torch
from dotenv import dotenv_values
from langfuse import Langfuse
from transformers import AutoModelForCausalLM, AutoTokenizer

from scripts.distillation.runtime import (
    check_resources,
    digest,
    save_json,
    verify_file,
    verify_observation,
)
from scripts.distillation.tokens import TOOL, render, tool_objects

HEX = re.compile(r"\[([0-9a-fA-F]{8})\]")


def parse_torch(text):
    functions = tool_objects(text)
    return {"role": "assistant", "content": TOOL.sub("", text).strip(),
            "tool_calls": [{"function": function} for function in functions]}


def functions(message):
    calls = message.get("tool_calls") or []
    if not isinstance(calls, list):
        return None
    # Ollama adds transport metadata (such as an index) to each function.
    # Compare the generated function and arguments, not backend bookkeeping.
    result = []
    for call in calls:
        function = call.get("function") if isinstance(call, dict) else None
        result.append({"name": function.get("name"), "arguments": function.get("arguments")}
                      if isinstance(function, dict) else None)
    return result


def protocol(case, message):
    content = message.get("content")
    if not isinstance(content, str) or message.get("thinking"):
        return "invalid_content_or_thinking"
    if re.search(r"</?(?:think|tool_call|tool_response)>|<\|im_", content):
        return "protocol_leak"
    calls = message.get("tool_calls") or []
    if not isinstance(calls, list):
        return "invalid_call_list"
    if case["expected"].get("tool_calls"):
        if content != "" or not calls:
            return "missing_calls_or_pretool_prose"
        if case.get("case") == "parallel_tools" and len(calls) < 2:
            return "missing_parallel_calls"
        schemas = {tool["function"]["name"]: tool["function"]["parameters"] for tool in case["tools"]}
        for call in calls:
            if not isinstance(call, dict) or not isinstance(call.get("function"), dict):
                return "invalid_function"
            function = call.get("function") or {}
            if function.get("name") not in schemas:
                return "unknown_tool"
            try:
                jsonschema.validate(function.get("arguments"), schemas[function["name"]])
            except jsonschema.ValidationError:
                return "invalid_arguments"
        return None
    if calls or not content.strip() or re.search(r"\[E\d+\]", content):
        return "invalid_final_answer"
    cited = {value.lower() for value in HEX.findall(content)}
    observed = "\n".join(message.get("content", "") for message in case["messages"]
                         if message["role"] in ("user", "tool")).lower()
    if not cited or any(value not in observed for value in cited):
        return "missing_or_unknown_citation"
    return None


def run(args):
    if args.output.exists():
        raise FileExistsError(args.output)
    source = verify_file(args.cases)
    cases = source["cases"]
    if len(cases) != 5 or sum(bool(c["expected"].get("tool_calls")) for c in cases) != 3:
        raise ValueError("Expected the frozen three tool and two final cases")
    check_resources(args.output.parent)
    tokenizer = AutoTokenizer.from_pretrained(args.tokenizer, local_files_only=True)
    model = None
    if args.backend == "torch":
        torch.set_num_threads(4)
        torch.cuda.set_per_process_memory_fraction(0.60)
        check_resources(args.output.parent, min_gtt=33)
        model = AutoModelForCausalLM.from_pretrained(args.weights, local_files_only=True,
                                                    dtype=torch.bfloat16, device_map={"": "cuda:0"},
                                                    attn_implementation="sdpa").eval()
        if args.adapter:
            from peft import PeftModel
            model = PeftModel.from_pretrained(model, args.adapter, local_files_only=True).eval()
    else:
        response = requests.post("http://127.0.0.1:11439/api/chat", json={
            "model": args.model, "think": False, "stream": False, "keep_alive": "30m",
            "messages": [{"role": "user", "content": "hi"}],
            "options": {"num_ctx": 16384, "num_predict": 1, "temperature": 0}}, timeout=180)
        response.raise_for_status()
        status = requests.get("http://127.0.0.1:11439/api/ps", timeout=10)
        status.raise_for_status()
        loaded = next(row for row in status.json()["models"] if row["name"] == args.model)
        if loaded["context_length"] != 16384 or loaded["size_vram"] < loaded["size"]:
            raise RuntimeError("Unexpected context or GPU placement during parity warm-up")
    values = dotenv_values(".env")
    client = Langfuse(public_key=values["LANGFUSE_PUBLIC_KEY"],
                      secret_key=values["LANGFUSE_SECRET_KEY"], base_url="http://127.0.0.1:28420")
    results = []
    with client.start_as_current_observation(name="v2.33 generation parity", as_type="span",
                                             input={"backend": args.backend, "model": args.model,
                                                    "cases_sha256": digest(source)}) as span:
        for case in cases:
            check_resources(args.output.parent)
            prompt = render(tokenizer, case["messages"], case["tools"], prompt=True)
            result = {"case": case["case"], "error": None}
            start = time.monotonic()
            try:
                if model is not None:
                    inputs = tokenizer(prompt, add_special_tokens=False, return_tensors="pt").to("cuda")
                    with torch.inference_mode():
                        output = model.generate(**inputs, do_sample=False, max_new_tokens=512,
                                                use_cache=True, pad_token_id=tokenizer.eos_token_id)
                    generated = output[0, inputs.input_ids.shape[1]:].tolist()
                    stopped = generated[-1] == tokenizer.eos_token_id
                    text = tokenizer.decode(generated[:-1] if stopped else generated,
                                            skip_special_tokens=False)
                    result.update(raw_text=text, message=parse_torch(text), tokens=len(generated))
                    if not stopped:
                        result["error"] = "truncated_output"
                else:
                    payload = {"model": args.model, "think": False, "stream": False,
                               "messages": case["messages"], "tools": case["tools"],
                               "options": {"temperature": 0, "seed": 233, "num_ctx": 16384,
                                           "num_predict": 512}}
                    response = requests.post("http://127.0.0.1:11439/api/chat",
                                             json={**payload, "_debug_render_only": True}, timeout=180)
                    response.raise_for_status()
                    if response.json()["_debug_info"]["rendered_template"] != prompt:
                        raise ValueError("Native prompt mismatch")
                    response = requests.post("http://127.0.0.1:11439/api/chat", json=payload, timeout=180)
                    result["http_status"] = response.status_code
                    response.raise_for_status()
                    raw = response.json()
                    evaluated = raw["prompt_eval_count"] - (raw.get("prompt_eval_cached_count") or 0)
                    result.update(raw=raw, message=raw["message"], tokens=raw["eval_count"],
                                  decode_tokens_per_second=raw["eval_count"] * 1e9 / raw["eval_duration"],
                                  prefill_ms_per_token=raw["prompt_eval_duration"] / 1e6 / evaluated
                                  if evaluated else None)
                    if raw.get("done_reason") == "length":
                        result["error"] = "truncated_output"
                result["error"] = result["error"] or protocol(case, result["message"])
            except (ValueError, KeyError, requests.RequestException) as error:
                result["error"] = str(error)
            result["seconds"] = time.monotonic() - start
            results.append(result)
            client.create_score(trace_id=span.trace_id, name="generation_protocol_pass",
                                value=int(result["error"] is None), data_type="NUMERIC",
                                metadata={"case": case["case"], "backend": args.backend})
            print(json.dumps({k: result[k] for k in ("case", "error", "seconds")}), flush=True)
        summary = {"passed": sum(row["error"] is None for row in results), "cases": 5}
        span.update(output=summary)
        payload = {"trace": span.trace_id, "backend": args.backend, "model": args.model,
                   "weights": str(args.weights) if args.weights else None,
                   "adapter": str(args.adapter) if args.adapter else None,
                   "cases_sha256": digest(source), "results": results, "summary": summary}
        if args.reference:
            reference = verify_file(args.reference)
            if reference["cases_sha256"] != digest(source) or reference["summary"]["passed"] != 5:
                raise ValueError("Reference must pass the same five frozen cases")
            comparisons = []
            for actual, original in zip(results, reference["results"], strict=True):
                if actual["case"] != original["case"]:
                    raise ValueError("Reference case order mismatch")
                left, right = actual.get("message", {}), original.get("message", {})
                comparisons.append({"case": actual["case"],
                                    "tool_functions_equal": functions(left) == functions(right),
                                    "content_equal": left.get("content") == right.get("content"),
                                    "citations_equal": set(HEX.findall(left.get("content") or ""))
                                    == set(HEX.findall(right.get("content") or ""))})
            payload["reference_comparisons"] = comparisons
        span.update(output=payload)
        save_json(args.output, {"sha256": digest(payload), "payload": payload})
    verify_observation(client, span.trace_id, span.id, "v2.33 generation parity")
    if summary["passed"] != 5:
        raise RuntimeError("Generation protocol gate failed")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--backend", choices=("torch", "ollama"), required=True)
    parser.add_argument("--cases", type=Path, required=True)
    parser.add_argument("--tokenizer", type=Path, required=True)
    parser.add_argument("--weights", type=Path)
    parser.add_argument("--adapter", type=Path, help="Diagnose the selected unmerged adapter on the same frozen cases")
    parser.add_argument("--model", required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--reference", type=Path, help="Compare with a completed backend run on the same cases")
    args = parser.parse_args()
    if args.backend == "torch" and args.weights is None:
        parser.error("Torch generation requires a base or merged weights directory")
    if args.adapter and args.backend != "torch":
        parser.error("Unmerged adapters require the torch backend")
    run(args)


if __name__ == "__main__":
    main()
