"""Run full pinned datasets, with excluded warm-ups and per-item progress logs."""
import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import re
import uuid

from app.corpus_config import corpus_data_dir
from app.experiments.datasets import _dataset_for, _item_question
from app.experiments.execution import _client, execute_execution
from app.experiments.store import enqueue
from app.experiments.telemetry import ExperimentLangfuse
from app.identity import source_manifest
from app.pipelines.resolver import resolve
from app.storage import initialize


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pipeline", required=True)
    parser.add_argument("--dataset", action="append", required=True)
    parser.add_argument("--expected-source", required=True)
    parser.add_argument("--expected-total", type=int, required=True)
    args = parser.parse_args()
    output = Path(__file__).resolve().parent
    source = source_manifest(str(Path.cwd()))
    if source["source_fingerprint"] != args.expected_source:
        raise SystemExit("Pipeline source differs from the approved smoke-tested source.")
    resolved = resolve(args.pipeline)
    if resolved.status != "draft":
        raise SystemExit("Full validation requires the selected draft pipeline.")
    initialize()
    client = _client()
    snapshots = []
    for name in args.dataset:
        dataset, version = _dataset_for({"dataset_name": name}, client)
        snapshots.append({"dataset_name": dataset.name, "dataset_id": dataset.id,
                          "dataset_version": version.isoformat(),
                          "items": [{"id": item.id, "question": _item_question(item)} for item in dataset.items]})
    if sum(len(snapshot["items"]) for snapshot in snapshots) != args.expected_total:
        raise SystemExit("Dataset item count differs from the expected validation total.")
    (output / "snapshots.json").write_text(json.dumps({
        "pipeline": args.pipeline, "pipeline_id": resolved.pipeline_id,
        "pipeline_status": resolved.status, "source": source,
        "datasets": snapshots}, indent=2, ensure_ascii=False) + "\n")

    # Log completion around the SDK's existing item hook. Tasks, evaluators,
    # requests, concurrency, and results remain those of execute_execution.
    original = ExperimentLangfuse._process_experiment_item
    active = {}

    async def log_item(self, item, *positional, **keywords):
        result = await original(self, item, *positional, **keywords)
        active["completed"] += 1
        progress = {**active, "last_item_id": item.id,
                    "updated_at": datetime.now(timezone.utc).isoformat()}
        temporary = output / "progress.tmp"
        temporary.write_text(json.dumps(progress, indent=2) + "\n")
        temporary.replace(output / "progress.json")
        print("PROGRESS", active["dataset"], active["phase"],
              f"{active['completed']}/{active['total']}", item.id, flush=True)
        return result

    ExperimentLangfuse._process_experiment_item = log_item
    try:
        for snapshot in snapshots:
            slug = re.sub(r"[^a-z0-9]+", "-", snapshot["dataset_name"].casefold()).strip("-")
            for phase, items in (("warmup", snapshot["items"][:1]), ("full", snapshot["items"])):
                execution_id = str(uuid.uuid4())
                active.clear()
                active.update(dataset=snapshot["dataset_name"], phase=phase,
                              execution_id=execution_id, completed=0, total=len(items))
                payload = {"dataset_name": snapshot["dataset_name"],
                           "dataset_version": snapshot["dataset_version"],
                           "pipeline": args.pipeline,
                           "variant_label": args.pipeline + "-full-" + slug + "-" + phase,
                           "settings": {}, "item_ids": [item["id"] for item in items],
                           "cache_mode": "bypass"}
                enqueue(execution_id, payload, None)
                print("START", snapshot["dataset_name"], phase, execution_id, flush=True)
                result = execute_execution(execution_id)
                summary = {key: value for key, value in result.items()
                           if key not in {"item_results", "index_observability", "managed_evaluators"}}
                summary["dataset_name"] = snapshot["dataset_name"]
                summary["artifact_path"] = str(corpus_data_dir() / "executions" / execution_id)
                (output / (slug + "-" + phase + ".json")).write_text(json.dumps(summary, indent=2) + "\n")
                print("RESULT", json.dumps(summary), flush=True)
                if phase == "warmup" and result["status"] != "completed":
                    raise SystemExit("Warm-up failed; inspect the registered execution before proceeding.")
    finally:
        ExperimentLangfuse._process_experiment_item = original


if __name__ == "__main__":
    main()
