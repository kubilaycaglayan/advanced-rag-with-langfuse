"""Verify live dataset runs, complete provider exchanges and judge/index trace coverage."""
import argparse
import json
import math
from datetime import datetime
from hashlib import sha256
from pathlib import Path

from dotenv import dotenv_values
from langfuse import Langfuse

from scripts.distillation.runtime import digest, save_json, verify_file


def decoded(value):
    for _ in range(3):
        if not isinstance(value, str):
            break
        try:
            value = json.loads(value)
        except (ValueError, TypeError):
            break
    return value


def observations(client, trace_id):
    rows, cursor, seen = [], None, set()
    while True:
        page = client.api.observations.get_many(
            trace_id=trace_id, fields="basic,io,model,usage,metadata,trace_context,metrics",
            limit=1000, cursor=cursor)
        rows.extend(page.data)
        cursor = page.meta.cursor if page.meta else None
        if not cursor:
            return rows
        if cursor in seen:
            raise RuntimeError("Observation pagination repeated a cursor")
        seen.add(cursor)


def audit(client, manifest, result):
    if result["status"] != "completed" or result["completed_item_count"] != 5:
        raise ValueError("Live execution is not complete")
    for field in ("telemetry_failure_count", "evaluation_failure_count", "failed_item_count",
                  "missing_correctness_score_count"):
        if result[field]:
            raise ValueError(f"Live execution has {field}: {result[field]}")
    if (result["dataset_id"] != manifest["dataset_id"]
            or result["dataset_version"] != manifest["dataset_version"]):
        raise ValueError("Live execution dataset/version differs from the frozen cohort")
    cutoff = datetime.fromisoformat(manifest["created_at"])
    experiments = client.api.experiments.list(from_start_time=cutoff, id=result["experiment_id"],
                                              fields="core,metadata", limit=10).data
    if len(experiments) != 1 or experiments[0].item_count != 5:
        raise ValueError("Expected one live experiment containing five items")
    if "fulltrace" not in experiments[0].name:
        raise ValueError("Run is not labeled as a full-trace live comparison")
    items = client.api.experiments.list_items(from_start_time=cutoff, experiment_id=result["experiment_id"],
                                             fields="core,io,scores,metadata", limit=100).data
    local = {row["item_id"]: row for row in result["item_results"]}
    expected = {row["id"]: row for row in manifest["dataset_items"]}
    if set(local) != set(expected) or {item.experiment_item_id for item in items} != set(expected):
        raise ValueError("Live experiment item coverage differs from the frozen cohort")
    model = result["agent_usage"]["model"]
    checked = []
    for item in items:
        item_id = item.experiment_item_id
        row = local[item_id]
        if item.trace_id != row["trace_id"]:
            raise ValueError("Experiment item points to a different trace")
        output = decoded(item.output)
        if not isinstance(output, dict) or output["answer"] != row["output"]["answer"]:
            raise ValueError("Langfuse's complete final answer differs from the saved execution")
        if decoded(item.input) != expected[item_id]["input"]:
            raise ValueError("Langfuse input differs from the frozen question")
        scores = {score["name"]: score["value"] for score in item.model_dump(mode="json")["scores"]}
        original = {score["name"]: score["value"] for score in row["evaluations"]}
        if "answer_correctness_v2" not in original or not (
                "citation_support_v1" in original or original.get("citation_support_v1_status") == "not_applicable"):
            raise ValueError("Required judge results are missing")
        for name, value in original.items():
            equal = (math.isclose(scores[name], value, abs_tol=1e-12) if isinstance(value, (float, int))
                     else scores[name] == value) if name in scores else False
            if not equal:
                raise ValueError("Live experiment judge scores are missing or differ")
        spans = observations(client, row["trace_id"])
        by_id = {span.id: span for span in spans}
        names = {span.name for span in spans}
        required = {"experiment-item-run", "experiment-item-task", "agent run", "agent graph",
                    "answer_correctness_v2", "citation_support_v1", "index access batch",
                    "index access outcome batch"}
        if not required <= names:
            raise ValueError(f"Missing trace stages: {sorted(required - names)}")
        for name in ("answer_correctness_v2", "citation_support_v1"):
            judges = [span for span in spans if span.name == name and span.type == "EVALUATOR"]
            definition = result["managed_evaluators"][name]
            # The SDK's EVALUATOR span type does not expose a generation model
            # column. Its managed evaluator ID/version resolves that identity.
            if not judges or any(not span.input or not span.output for span in judges):
                raise ValueError("Judge prompt or raw result is missing")
            for judge in judges:
                metadata = judge.metadata or {}
                if (metadata.get("managed_evaluator_id") != definition["id"]
                        or metadata.get("evaluator_version") != definition["version"]):
                    raise ValueError("Judge managed ID/version differs from the execution manifest")
            evaluated = [score for score in row["evaluations"] if score["name"] == name]
            if evaluated and (evaluated[0].get("metadata") or {}).get("evaluator_model") not in (
                    definition["model_config"]["model"], "deterministic-citation-validator"):
                raise ValueError("Judge model differs from its managed definition")
        generations = [span for span in spans if span.name.startswith("query agent model:")]
        exchanges = [span for span in spans if span.name == "provider exchange (complete request and response)"]
        calls = row["output"]["agent_usage"]["calls"]
        if len(generations) != calls or len(exchanges) != calls:
            raise ValueError("Provider exchange/generation count differs from actual model calls")
        generation_ids = {span.id for span in generations}
        if {span.parent_observation_id for span in exchanges} != generation_ids:
            raise ValueError("Provider exchanges do not belong to the corresponding generation spans")
        task = by_id.get(item.id)
        if task is None or task.name != "experiment-item-task" or task.end_time is None:
            raise ValueError("Experiment item is not linked to its completed inference task")
        if any(span.start_time < task.start_time or span.end_time is None or span.end_time > task.end_time
               for span in generations):
            raise ValueError("Generation timing falls outside the actual inference task")
        completions, longest_response, tool_turns, prose, batches = 0, 0, 0, 0, 0
        for exchange in exchanges:
            request, reply = decoded(exchange.input), decoded(exchange.output)
            if (not isinstance(request, dict) or not isinstance(reply, dict)
                    or not isinstance(request.get("messages"), list) or "message" not in reply):
                raise ValueError("Incomplete provider request/response")
            if request["model"] != model or request.get("think") is not False:
                raise ValueError("Unexpected model/thinking setting in the actual request")
            if request.get("options", {}).get("num_ctx") != 16384:
                raise ValueError("Actual agent context differs from the planned 16K context")
            generation = by_id[exchange.parent_observation_id]
            payload = json.dumps(request, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
            if (generation.metadata or {}).get("request_sha256") != sha256(payload.encode()).hexdigest():
                raise ValueError("Captured provider request differs from its independent request-boundary hash")
            if generation.model != model:
                raise ValueError("Generation model label differs from the actual request")
            message = reply["message"]
            text = message.get("content") or ""
            longest_response = max(longest_response, len(text))
            completions += reply["eval_count"]
            calls_in_turn = message.get("tool_calls") or []
            tool_turns += bool(calls_in_turn)
            prose += bool(calls_in_turn and text.strip())
            batches += len(calls_in_turn) > 1
            usage = generation.usage_details or {}
            if (usage.get("output") != reply["eval_count"]
                    or usage.get("input") != reply["prompt_eval_count"]
                    or usage.get("total") != reply["eval_count"] + reply["prompt_eval_count"]):
                raise ValueError("Generation token accounting differs from the provider response")
        if completions != row["output"]["agent_usage"]["completion_tokens"]:
            raise ValueError("Aggregate completion tokens differ from complete captured exchanges")
        label = expected[item_id]["metadata"]["label"]
        roots = [span for span in spans if span.name == "experiment-item-run"]
        if (len(roots) != 1 or not roots[0].session_id
                or "question:" + label not in (roots[0].tags or [])):
            raise ValueError("Experiment question session/tag labels are missing")
        checked.append({"item_id": item_id, "label": label, "trace_id": item.trace_id,
                        "session_id": roots[0].session_id, "observations": len(spans),
                        "judge_attempts": {name: sum(span.name == name and span.type == "EVALUATOR" for span in spans)
                                           for name in ("answer_correctness_v2", "citation_support_v1")},
                        "error_observations": [{"name": span.name, "status": span.status_message}
                                               for span in spans if span.level == "ERROR"],
                        "model_calls": calls, "complete_provider_exchanges": len(exchanges),
                        "longest_response_characters": longest_response,
                        "scores": {name: scores[name] for name in original if name in scores},
                        "experiment_task_seconds": (task.end_time - task.start_time).total_seconds(),
                        "wall_seconds": row["output"]["latency_seconds"], "tool_turns": tool_turns,
                        "pretool_prose_turns": prose, "multi_call_batches": batches})
    return {"execution_id": result["execution_id"], "experiment_id": result["experiment_id"],
            "url": result["dataset_run_url"], "model": model, "dataset_snapshot_sha256": result["dataset_snapshot_sha256"],
            "items": checked, "passed": True, "purpose": "telemetry integrity, not model quality acceptance"}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--results", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    manifest = verify_file(args.manifest)
    result = json.loads(args.results.read_text())
    values = dotenv_values(".env")
    client = Langfuse(public_key=values["LANGFUSE_PUBLIC_KEY"], secret_key=values["LANGFUSE_SECRET_KEY"],
                      base_url="http://127.0.0.1:28420")
    report = audit(client, manifest, result)
    save_json(args.output, {"sha256": digest(report), "payload": report})
    print(json.dumps({key: report[key] for key in ("execution_id", "experiment_id", "model", "passed", "url")}), flush=True)


if __name__ == "__main__":
    main()
