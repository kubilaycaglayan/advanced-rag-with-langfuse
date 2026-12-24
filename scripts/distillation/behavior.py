"""Separate, explicitly revised behavioral review; original strict reports stay immutable."""
import argparse
import json
import os
from contextlib import contextmanager
from copy import deepcopy
from pathlib import Path
from unittest.mock import patch

import requests
from langfuse import get_client

from app.models import agent
from app.observability import use_client
from app.pipelines.resolver import resolve
from app.prompt_assets import load_managed_evaluators
from scripts.distillation.benchmark import warm_pipeline
from scripts.distillation.local import measured
from scripts.distillation.runtime import (
    check_resources,
    digest,
    exclusive,
    save_json,
    verify_file,
)
from scripts.distillation.teacher import answer, evaluate


@contextmanager
def capture(model):
    turns = []
    request, usage = agent.record_request, agent._record_agent_usage

    def record(payload, messages, settings, endpoint):
        if endpoint != "ollama" or payload["model"] != model or payload["think"]:
            raise ValueError("Unexpected behavioral-review model")
        turns.append({"request": deepcopy(payload)})
        request(payload, messages, settings, endpoint)

    def response(state, reply, purpose):
        turns[-1].update(response=deepcopy(reply), purpose=purpose)
        detail = usage(state, reply, purpose)
        detail["prompt_eval_cached_count"] = reply.get("prompt_eval_cached_count")
        return detail

    with patch.object(agent, "record_request", record), patch.object(agent, "_record_agent_usage", response):
        yield turns


def run(args):
    settings = json.loads(args.settings.read_text())
    pipeline = resolve("v2.33", settings)
    model = pipeline.agent_settings.model
    if getattr(pipeline.agent_settings, "live_final_answer_streaming", False):
        raise ValueError("Streaming must remain disabled")
    frozen = verify_file(args.root / "parity-cases.json")
    dataset = verify_file(args.root / "verified.json")
    if frozen["dataset_sha256"] != digest(dataset):
        raise ValueError("Frozen cases do not match the dataset")
    selected = {case["teacher_trace"] for case in frozen["cases"]}
    validation = {row["teacher_trace"]: row for row in dataset["validation"]}
    if len(selected) != 5 or not selected <= validation.keys():
        raise ValueError("Expected all five distinct frozen validation questions")
    records = {}
    for path in (args.root / "teacher").glob("*/*.json"):
        record = json.loads(path.read_text())
        if record["summary"]["trace"] in selected:
            records[record["summary"]["trace"]] = record
    if set(records) != selected or any(record["summary"]["rejection"] for record in records.values()):
        raise ValueError("Missing verified teacher reference")
    response = requests.get(os.environ["OLLAMA_URL"] + "/api/tags", timeout=10)
    response.raise_for_status()
    model_digest = next(row["digest"] for row in response.json()["models"] if row["name"] == model)
    identity = {"model": model, "model_digest": model_digest, "settings": settings,
                "cases_sha256": digest(frozen), "dataset_sha256": digest(dataset),
                "rubric": "revised-behavior-v1; original strict gate remains failed; five original questions; "
                          "correctness>=0.9 and citation support=1 per question; no pretool prose, "
                          "no tool or telemetry errors; at least one genuine parallel batch"}
    signature = digest(identity)
    args.output.mkdir(parents=True, exist_ok=True)
    manifest_path = args.output / "manifest.json"
    if manifest_path.exists():
        if json.loads(manifest_path.read_text()) != identity:
            raise ValueError("Behavioral-review resume identity mismatch")
    else:
        save_json(manifest_path, identity)
    client = get_client()
    evaluators = load_managed_evaluators()
    warm_pipeline(pipeline)
    rows = []
    for case in frozen["cases"]:
        path = args.output / (case["case"] + ".json")
        if path.exists():
            row = verify_file(path)
            if row["input_signature"] != signature:
                raise ValueError("Changed behavioral-review inputs")
        else:
            resources = check_resources(args.root)
            reference = records[case["teacher_trace"]]
            source = reference["source"]
            with (measured(client, "v233-revised-behavior-" + args.output.name, "behavioral review",
                           {**identity, "case": case["case"], "teacher_trace": case["teacher_trace"]}) as span,
                  use_client(client), capture(model) as turns):
                output = answer(pipeline, source, "v233-revised-behavior-" + args.output.name)
                if len(turns) != output["agent_usage"].get("calls", 0):
                    raise RuntimeError("Incomplete behavioral-review request log")
                evaluations = evaluate(client, span.trace_id, source, output, evaluators)
                scores = {item["name"]: item["value"] for item in evaluations}
                messages = [turn["response"]["message"] for turn in turns]
                tool_turns = [message for message in messages if message.get("tool_calls")]
                errors = [step["error"] for step in output["agent_trace"] if step.get("error")]
                prose = sum(bool(message.get("content", "").strip()) for message in tool_turns)
                batches = sum(len(message["tool_calls"]) >= 2 for message in tool_turns)
                passed = (scores.get("answer_correctness_v2", -1) >= 0.9
                          and scores.get("citation_support_v1") == 1 and not errors and not prose)
                row = {"input_signature": signature, "case": case["case"], "trace": span.trace_id,
                       "output": output, "turns": turns, "evaluations": evaluations, "scores": scores,
                       "tool_turns": len(tool_turns), "pretool_prose_turns": prose, "batches": batches,
                       "tool_errors": errors, "passed": passed, "resources": resources}
                span.update(output={key: row[key] for key in ("case", "scores", "passed", "batches", "tool_errors")})
            save_json(path, {"sha256": digest(row), "payload": row})
        rows.append(row)
        print(json.dumps({key: row[key] for key in ("case", "trace", "scores", "passed", "batches")}), flush=True)
    summary = {"identity": identity, "questions": len(rows), "passed_questions": sum(row["passed"] for row in rows),
               "batches": sum(row["batches"] for row in rows),
               "pretool_prose_turns": sum(row["pretool_prose_turns"] for row in rows),
               "mean_wall_seconds": sum(row["output"]["latency_seconds"] for row in rows) / len(rows),
               "passed": all(row["passed"] for row in rows) and any(row["batches"] for row in rows)}
    save_json(args.output / "summary.json", {"sha256": digest(summary), "payload": summary})
    print(json.dumps(summary), flush=True)
    if not summary["passed"]:
        raise RuntimeError("Revised behavioral review failed; benchmark expansion remains gated")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path("/distill"))
    parser.add_argument("--settings", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    with exclusive(args.root):
        run(args)


if __name__ == "__main__":
    main()
