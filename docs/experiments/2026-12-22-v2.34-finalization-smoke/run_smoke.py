"""Run a pinned smoke selection with excluded warm-up and optional staged gates.

Execute from the repository root inside the app container; see README.md.
"""
import argparse
import json
from pathlib import Path
import uuid

from app.corpus_config import corpus_data_dir
from app.experiments.execution import execute_execution
from app.experiments.store import enqueue
from app.storage import initialize


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pipeline", required=True)
    parser.add_argument("--label", required=True)
    parser.add_argument("--selection", type=Path, default=Path(__file__).with_name("selection.json"))
    parser.add_argument("--staged", action="store_true")
    parser.add_argument("--reference-results", type=Path)
    args = parser.parse_args()
    selection = json.loads(args.selection.read_text())
    items = selection["items"]
    reference = {}
    if args.reference_results:
        reference = {row["item_id"]: row for row in json.loads(args.reference_results.read_text())["item_results"]}
    initialize()
    batches = [("warmup", items[:1])]
    batches += ([("stage1", items[:1]), ("stage2", items[1:2]),
                 ("stage5", items[2:5]), ("stage10", items[5:10])]
                if args.staged else [("smoke", items)])
    for phase, batch in batches:
        execution_id = str(uuid.uuid4())
        payload = {"dataset_name": selection["dataset_name"], "dataset_version": selection["dataset_version"],
                   "pipeline": args.pipeline, "variant_label": args.label + "-" + phase,
                   "settings": {}, "item_ids": [item["id"] for item in batch], "cache_mode": "bypass"}
        enqueue(execution_id, payload, None)
        print("START", phase, execution_id, flush=True)
        result = execute_execution(execution_id)
        summary = {k: v for k, v in result.items()
                   if k not in {"item_results", "index_observability", "managed_evaluators"}}
        args.selection.with_name(args.label + "-" + phase + ".json").write_text(json.dumps(summary, indent=2) + "\n")
        print(json.dumps(summary), flush=True)
        print("ARTIFACT", corpus_data_dir() / "executions" / execution_id / "results.json", flush=True)
        if result["status"] != "completed":
            raise SystemExit("Stop expansion: incomplete execution, evaluation, or telemetry.")
        if phase != "warmup" and reference:
            rows = result["item_results"]
            baseline_mean = sum(reference[row["item_id"]]["correctness_score"] for row in rows) / len(rows)
            candidate_mean = sum(row["correctness_score"] for row in rows) / len(rows)
            print("GATE", phase, "correctness", baseline_mean, "->", candidate_mean, flush=True)
            if candidate_mean < baseline_mean - 0.10 - 1e-9:
                raise SystemExit("Stop expansion: stage correctness dropped by more than 0.10; inspect answers.")


if __name__ == "__main__":
    main()
