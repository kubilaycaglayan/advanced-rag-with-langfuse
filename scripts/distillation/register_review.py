"""Publish saved validation reviews as explicitly retrospective dataset experiments."""
import argparse
import json
import math
import time
from copy import deepcopy
from datetime import UTC, datetime
from pathlib import Path
from uuid import NAMESPACE_URL, uuid5

from dotenv import dotenv_values
from langfuse import Langfuse

from scripts.distillation.runtime import digest, exclusive, save_json, verify_file
from app.ttft import mark_replay_result


def registered_items_match(items, rows):
    if len(items) != len(rows):
        return False
    seen = set()
    for item in items:
        output = json.loads(item.output) if isinstance(item.output, str) else item.output
        if not isinstance(output, dict) or "saved_review" not in output:
            return False
        case = output["saved_review"]["case"]
        if case not in rows or case in seen:
            raise ValueError("Unexpected or duplicate registered validation case")
        seen.add(case)
        original = rows[case]
        if (output["saved_review"]["trace"] != original["trace"]
                or output["answer"] != original["output"]["answer"]):
            raise ValueError("Registered output differs from the saved review")
        scores = {score["name"]: score["value"] for score in item.model_dump(mode="json")["scores"]}
        expected = {**original["scores"], "original_agent_wall_seconds": original["output"]["latency_seconds"]}
        if any(name not in scores or not math.isclose(scores[name], value, rel_tol=1e-12, abs_tol=1e-12)
               for name, value in expected.items()):
            return False
    return True


def saved_evaluations(*, output, **kwargs):
    record = output["saved_review"]
    values = deepcopy(record["evaluations"])
    for value in values:
        value.setdefault("metadata", {}).update(
            retrospective_registration=True, original_trace_id=record["trace"])
    values.extend([
        {"name": "original_agent_wall_seconds", "value": output["latency_seconds"],
         "comment": "Original measured inference time; registration span duration is not inference latency."},
        {"name": "pretool_prose_turns", "value": record["pretool_prose_turns"]},
        {"name": "multi_call_batches", "value": record["batches"]},
    ])
    return values


def register(root, client):
    projects = client.api.projects.get().data
    if len(projects) != 1:
        raise ValueError("Expected exactly one active Langfuse project")
    project_id = projects[0].id
    frozen = verify_file(root / "parity-cases.json")
    cases = frozen["cases"]
    if len(cases) != 5:
        raise ValueError("Expected the original five validation questions")
    dataset_name = "v2.33-distill-r1-validation-five"
    dataset_metadata = {"purpose": "validation diagnostic, not the held-out QA/90-question benchmark",
                        "cases_sha256": digest(frozen), "dataset_sha256": frozen["dataset_sha256"],
                        "original_strict_gate": "FAILED", "candidate_revised_gate": "FAILED",
                        "retrospective_registration": True}
    existing = {item.name: item for item in client.api.datasets.list(limit=100).data}
    if dataset_name in existing:
        dataset = client.get_dataset(dataset_name)
        if dataset.metadata != dataset_metadata:
            raise ValueError("Existing validation dataset metadata differs")
    else:
        client.create_dataset(name=dataset_name, metadata=dataset_metadata,
                              description="Saved Track 3 validation review. Original strict gate FAILED; "
                                          "both revised candidate gates FAILED. No inference/judge rerun. "
                                          "Use original_agent_wall_seconds, not registration span duration.")
    references = {}
    selected = {case["teacher_trace"] for case in cases}
    for path in (root / "teacher").glob("*/*.json"):
        record = json.loads(path.read_text())
        if record["summary"]["trace"] in selected:
            references[record["summary"]["trace"]] = record
    if set(references) != selected:
        raise ValueError("Missing original reference")
    dataset = client.get_dataset(dataset_name)
    items_by_id = {item.id: item for item in dataset.items}
    for case in cases:
        source = references[case["teacher_trace"]]["source"]
        item_id = str(uuid5(NAMESPACE_URL, dataset_name + ":" + digest(frozen) + ":" + case["case"]))
        input_value = {"question": source["question"]}
        expected = {"answer": " ".join(source["required_facts"]), "required_facts": source["required_facts"]}
        metadata = {"case": case["case"], "teacher_trace": case["teacher_trace"],
                    "selection": "frozen validation selection before training", "heldout_benchmark": False}
        if item_id in items_by_id:
            item = items_by_id[item_id]
            if (item.input, item.expected_output, item.metadata) != (input_value, expected, metadata):
                raise ValueError("Existing validation item differs")
        else:
            client.create_dataset_item(dataset_name=dataset_name, id=item_id, input=input_value,
                                       expected_output=expected, metadata=metadata,
                                       source_trace_id=case["teacher_trace"])
    dataset = client.get_dataset(dataset_name)
    if len(dataset.items) != 5:
        raise ValueError("Unexpected validation dataset size")
    registered = {}
    for arm in ("control", "q4km", "q8"):
        directory = root / ("behavior-r1-" + arm)
        summary = verify_file(directory / "summary.json")
        rows = {case["case"]: verify_file(directory / (case["case"] + ".json")) for case in cases}
        run_name = "v2.33-distill-r1-" + arm + "-saved-validation"
        cutoff = datetime(2026, 12, 22, tzinfo=UTC)
        found = client.api.experiments.list(from_start_time=cutoff, name=run_name, fields="core,metadata",
                                           dataset_id=dataset.id, limit=100).data
        if len(found) > 1:
            raise ValueError("Duplicate retrospective experiment names")
        if found:
            if (found[0].metadata or {}).get("source_summary_sha256") != digest(summary):
                raise ValueError("Existing retrospective experiment references different results")
            experiment_id = found[0].id
        else:
            def task(*, item, saved_rows=rows, **kwargs):
                row = saved_rows[item.metadata["case"]]
                output = {**deepcopy(row["output"]), "saved_review": {
                    "trace": row["trace"], "case": row["case"], "evaluations": row["evaluations"],
                    "pretool_prose_turns": row["pretool_prose_turns"], "batches": row["batches"]}}
                return mark_replay_result(output, source_trace_id=row["trace"])

            result = dataset.run_experiment(
                name="Track 3 saved validation review", run_name=run_name, task=task,
                evaluators=[saved_evaluations], max_concurrency=1,
                description="Retrospective registration of existing measurements. No inference or judge rerun. "
                            "Original strict gate FAILED; no candidate promoted. "
                            "Compare original_agent_wall_seconds for latency.",
                metadata={**dataset_metadata, "arm": arm, "model": summary["identity"]["model"],
                          "source_summary_sha256": digest(summary), "review_passed": summary["passed"],
                          "original_trace_ids": [row["trace"] for row in rows.values()]})
            if len(result.item_results) != 5:
                raise RuntimeError("Incomplete retrospective registration")
            experiment_id = result.experiment_id
        for attempt in range(20):
            page = client.api.experiments.list_items(from_start_time=cutoff, experiment_id=experiment_id,
                                                    fields="core,io,scores", limit=100)
            if registered_items_match(page.data, rows):
                break
            time.sleep(0.5)
        else:
            raise RuntimeError("Experiment outputs/scores not verified through the v4 Experiments API")
        registered[arm] = {"experiment_id": experiment_id, "run_name": run_name, "items": len(page.data),
                           "dataset_id": dataset.id,
                           "url": f"http://127.0.0.1:28420/project/{project_id}/datasets/{dataset.id}/runs/{experiment_id}"}
        print(json.dumps({"arm": arm, **registered[arm]}), flush=True)
        save_json(root / "langfuse-review-registration-r1.json", registered)
    return registered


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    args = parser.parse_args()
    values = dotenv_values(".env")
    client = Langfuse(public_key=values["LANGFUSE_PUBLIC_KEY"], secret_key=values["LANGFUSE_SECRET_KEY"],
                      base_url="http://127.0.0.1:28420")
    with exclusive(args.root):
        register(args.root, client)


if __name__ == "__main__":
    main()
