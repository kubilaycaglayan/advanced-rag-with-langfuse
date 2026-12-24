"""Run the Stage 1 qwen3:4b v2.34 RAG baseline with excluded warm-ups."""
from __future__ import annotations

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


DATASETS = (
    ("QA.csv", "2026-12-09T20:35:17.048000+00:00"),
    ("Additional Questions", "2026-11-30T11:07:56.984000+00:00"),
    ("set3", "2026-11-30T14:14:59.843000+00:00"),
    ("right-set-3", "2026-11-30T14:23:35.216000+00:00"),
)
SETTINGS_PATH = Path(__file__).resolve().parent / "settings.json"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pipeline", default="v2.34")
    parser.add_argument("--dataset", action="append")
    parser.add_argument("--expected-total", type=int, default=90)
    parser.add_argument("--smoke-item-id", help="Run one excluded warm-up item and stop")
    args = parser.parse_args()

    output = Path(__file__).resolve().parent
    settings = json.loads(SETTINGS_PATH.read_text())
    source = source_manifest(str(Path.cwd()))
    resolved = resolve(args.pipeline, settings)
    if resolved.agent_settings is None or resolved.agent_settings.model != settings["agent_model"]:
        raise SystemExit("Resolved answering model does not match settings.json.")
    initialize()
    client = _client()

    selected = []
    wanted = set(args.dataset) if args.dataset else None
    for name, version in DATASETS:
        if wanted is not None and name not in wanted:
            continue
        dataset, pinned = _dataset_for({"dataset_name": name, "dataset_version": version}, client)
        selected.append({
            "dataset_name": dataset.name,
            "dataset_id": dataset.id,
            "dataset_version": pinned.isoformat(),
            "items": [{"id": item.id, "question": _item_question(item)} for item in dataset.items],
        })
    if not selected:
        raise SystemExit("No datasets selected.")
    total = sum(len(snapshot["items"]) for snapshot in selected)
    if wanted is None and total != args.expected_total:
        raise SystemExit(f"Dataset item count {total} differs from expected {args.expected_total}.")

    snapshots = {
        "pipeline": args.pipeline,
        "pipeline_id": resolved.pipeline_id,
        "pipeline_status": resolved.status,
        "settings": settings,
        "source": source,
        "datasets": selected,
    }
    (output / "snapshots.json").write_text(json.dumps(snapshots, indent=2, ensure_ascii=False) + "\n")

    original = ExperimentLangfuse._process_experiment_item
    active: dict = {}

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
        if args.smoke_item_id:
            snapshot = selected[0]
            if args.smoke_item_id not in {item["id"] for item in snapshot["items"]}:
                raise SystemExit("smoke item is not in the first selected dataset.")
            active.clear()
            active.update(dataset=snapshot["dataset_name"], phase="smoke", completed=0, total=1)
            _run_phase(output, snapshot, "smoke", [args.smoke_item_id], args.pipeline, settings)
            return
        for snapshot in selected:
            slug = re.sub(r"[^a-z0-9]+", "-", snapshot["dataset_name"].casefold()).strip("-")
            warmup_id = snapshot["items"][0]["id"]
            for phase, item_ids in (("warmup", [warmup_id]), ("full", [item["id"] for item in snapshot["items"]])):
                active.clear()
                active.update(dataset=snapshot["dataset_name"], phase=phase, completed=0, total=len(item_ids))
                result = _run_phase(output, snapshot, phase, item_ids, args.pipeline, settings, slug)
                if phase == "warmup" and result["status"] != "completed":
                    raise SystemExit("Warm-up failed; inspect the registered execution before proceeding.")
                if phase == "full" and result["status"] != "completed":
                    raise SystemExit(f"{snapshot['dataset_name']} full run failed.")
    finally:
        ExperimentLangfuse._process_experiment_item = original


def _run_phase(output: Path, snapshot: dict, phase: str, item_ids: list[str],
               pipeline: str, settings: dict, slug: str | None = None) -> dict:
    slug = slug or re.sub(r"[^a-z0-9]+", "-", snapshot["dataset_name"].casefold()).strip("-")
    execution_id = str(uuid.uuid4())
    payload = {
        "dataset_name": snapshot["dataset_name"],
        "dataset_version": snapshot["dataset_version"],
        "pipeline": pipeline,
        "variant_label": f"v2.34-4b-{slug}-{phase}",
        "settings": settings,
        "item_ids": item_ids,
        "cache_mode": "bypass",
    }
    enqueue(execution_id, payload, None)
    print("START", snapshot["dataset_name"], phase, execution_id, flush=True)
    result = execute_execution(execution_id)
    summary = {key: value for key, value in result.items()
               if key not in {"item_results", "index_observability", "managed_evaluators"}}
    summary["dataset_name"] = snapshot["dataset_name"]
    summary["artifact_path"] = str(corpus_data_dir() / "executions" / execution_id)
    (output / f"{slug}-{phase}.json").write_text(json.dumps(summary, indent=2) + "\n")
    print("RESULT", json.dumps({
        "dataset": snapshot["dataset_name"],
        "phase": phase,
        "status": result.get("status"),
        "execution_id": execution_id,
        "completed_item_count": result.get("completed_item_count"),
        "failed_item_count": result.get("failed_item_count"),
        "scores": result.get("scores"),
    }), flush=True)
    return result


if __name__ == "__main__":
    main()
