"""Stage 3 eval harness: v2.34 + teacher entity index, compared with the Stage 1 4b baseline."""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import re
import uuid

PRIMARY_MODEL = "qwen3:4b-instruct-2507-q4_K_M"
FALLBACK_MODEL = "qwen3:8b"
ALLOWED_MODELS = (PRIMARY_MODEL, FALLBACK_MODEL)
DATASETS = (
    ("QA.csv", "2026-12-09T20:35:17.048000+00:00"),
    ("Additional Questions", "2026-11-30T11:07:56.984000+00:00"),
    ("set3", "2026-11-30T14:14:59.843000+00:00"),
    ("right-set-3", "2026-11-30T14:23:35.216000+00:00"),
)
ROOT = Path(__file__).resolve().parents[4]
STAGE1_SUMMARY = Path(__file__).resolve().parents[1] / "stage1-4b-baseline-summary.json"
OUTPUT_DIR = Path(__file__).resolve().parent


def require_entity_index(value: str) -> str:
    artifact_id = str(value or "").strip()
    if not artifact_id.startswith("ec2_") or len(artifact_id) <= 4:
        raise ValueError("entity index must be an ec2_<build_id> artifact id")
    return artifact_id


def require_model(value: str | None) -> str:
    model = (value or PRIMARY_MODEL).strip()
    if model not in ALLOWED_MODELS:
        raise ValueError(f"model must be one of {', '.join(ALLOWED_MODELS)}")
    return model


def build_settings(entity_index: str, model: str | None = None) -> dict:
    return {
        "agent_model": require_model(model),
        "entity_index": require_entity_index(entity_index),
    }


def _mean(values: list[float]) -> float | None:
    return (sum(values) / len(values)) if values else None


def dataset_metrics(dataset: dict) -> dict:
    scores = dataset.get("scores") or {}
    items = dataset.get("items") or []
    correctness = (scores.get("answer_correctness_v2") or {}).get("mean")
    citation = (scores.get("citation_support_v1") or {}).get("mean")
    latency = dataset.get("mean_latency_seconds")
    if latency is None and items:
        latency = _mean([float(item["latency_seconds"]) for item in items if item.get("latency_seconds") is not None])
    return {
        "dataset_name": dataset.get("dataset_name"),
        "correctness": correctness,
        "citation_support": citation,
        "mean_latency_seconds": latency,
        "item_count": dataset.get("dataset_item_count") or len(items),
    }


def compare_to_baseline(stage3_summary: dict, baseline_summary: dict) -> dict:
    baseline_by_name = {row["dataset_name"]: dataset_metrics(row) for row in baseline_summary.get("datasets") or []}
    rows = []
    for dataset in stage3_summary.get("datasets") or []:
        current = dataset_metrics(dataset)
        baseline = baseline_by_name.get(current["dataset_name"])
        if baseline is None:
            raise ValueError(f"baseline is missing dataset {current['dataset_name']}")
        rows.append({
            "dataset_name": current["dataset_name"],
            "stage3": current,
            "baseline": baseline,
            "correctness_delta": None if current["correctness"] is None or baseline["correctness"] is None
            else current["correctness"] - baseline["correctness"],
            "citation_support_delta": None if current["citation_support"] is None or baseline["citation_support"] is None
            else current["citation_support"] - baseline["citation_support"],
            "latency_delta_seconds": None if current["mean_latency_seconds"] is None or baseline["mean_latency_seconds"] is None
            else current["mean_latency_seconds"] - baseline["mean_latency_seconds"],
        })
    stage3_agg = stage3_summary.get("aggregate") or {}
    baseline_agg = baseline_summary.get("aggregate") or {}
    return {
        "baseline_stage": baseline_summary.get("stage"),
        "datasets": rows,
        "aggregate": {
            "correctness_delta": None if stage3_agg.get("mean_correctness") is None or baseline_agg.get("mean_correctness") is None
            else stage3_agg["mean_correctness"] - baseline_agg["mean_correctness"],
            "citation_support_delta": None if stage3_agg.get("mean_citation_support") is None or baseline_agg.get("mean_citation_support") is None
            else stage3_agg["mean_citation_support"] - baseline_agg["mean_citation_support"],
            "latency_delta_seconds": None if stage3_agg.get("mean_latency_seconds") is None or baseline_agg.get("mean_latency_seconds") is None
            else stage3_agg["mean_latency_seconds"] - baseline_agg["mean_latency_seconds"],
        },
    }


def summarize_executions(dataset_results: list[dict], settings: dict) -> dict:
    datasets = []
    all_items = []
    for result in dataset_results:
        items = result.get("items") or []
        all_items.extend(items)
        datasets.append(result)
    correctness = [float(item["correctness"]) for item in all_items if item.get("correctness") is not None]
    citation = [float(item["citation_support"]) for item in all_items if item.get("citation_support") is not None]
    latency = [float(item["latency_seconds"]) for item in all_items if item.get("latency_seconds") is not None]
    return {
        "stage": "3-entity-eval",
        "pipeline_version": "v2.34",
        "agent_model": settings["agent_model"],
        "entity_index": settings["entity_index"],
        "settings_override": settings,
        "cache_mode": "bypass",
        "warmup": "one excluded item per dataset",
        "datasets": datasets,
        "aggregate": {
            "count": len(all_items),
            "mean_correctness": _mean(correctness),
            "mean_citation_support": _mean(citation),
            "mean_latency_seconds": _mean(latency),
        },
    }


def filter_selected_items(selected: list[dict], item_ids: list[str] | None) -> list[dict]:
    if not item_ids:
        return selected
    wanted = {str(item_id).strip() for item_id in item_ids if str(item_id).strip()}
    if not wanted:
        return selected
    filtered = []
    found: set[str] = set()
    for snapshot in selected:
        matched = [item for item in snapshot.get("items") or [] if item["id"] in wanted]
        if matched:
            found.update(item["id"] for item in matched)
            filtered.append({
                **snapshot,
                "warmup_item_id": snapshot["items"][0]["id"],
                "items": matched,
            })
    missing = sorted(wanted - found)
    if missing:
        raise ValueError(f"requested item_id(s) not found in selected datasets: {', '.join(missing)}")
    return filtered


def parse_args(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pipeline", default="v2.34")
    parser.add_argument("--entity-index", required=True, help="Teacher artifact id ec2_<build_id>")
    parser.add_argument("--model", default=PRIMARY_MODEL, help="Answering model; qwen3:8b is the optional fallback")
    parser.add_argument("--dataset", action="append")
    parser.add_argument("--item-id", action="append", help="Optional dataset item ID(s) for targeted subset eval")
    parser.add_argument("--expected-total", type=int, default=90)
    parser.add_argument("--warmup-item-id", help="Run one excluded warm-up item and stop")
    parser.add_argument("--baseline", type=Path, default=STAGE1_SUMMARY)
    parser.add_argument("--output-dir", type=Path, default=OUTPUT_DIR)
    parser.add_argument("--confirm-eval", action="store_true")
    return parser.parse_args(argv)


def main(argv=None) -> int:
    args = parse_args(argv)
    if not args.confirm_eval:
        raise SystemExit("live Stage 3 evaluation requires --confirm-eval")
    settings = build_settings(args.entity_index, args.model)

    from app.corpus_config import corpus_data_dir
    from app.experiments.datasets import _dataset_for, _item_question
    from app.experiments.execution import _client, execute_execution
    from app.experiments.store import enqueue
    from app.experiments.telemetry import ExperimentLangfuse
    from app.identity import source_manifest
    from app.pipelines.resolver import resolve
    from app.storage import initialize

    output = Path(args.output_dir)
    output.mkdir(parents=True, exist_ok=True)
    source = source_manifest(str(Path.cwd()))
    resolved = resolve(args.pipeline, settings)
    if resolved.agent_settings is None or resolved.agent_settings.model != settings["agent_model"]:
        raise SystemExit("Resolved answering model does not match the Stage 3 override.")
    if resolved.config.entity_index != settings["entity_index"]:
        raise SystemExit("Resolved entity_index does not match --entity-index.")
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
    is_subset = bool(args.item_id)
    if is_subset:
        try:
            selected = filter_selected_items(selected, args.item_id)
        except ValueError as exc:
            raise SystemExit(str(exc)) from exc
    total = sum(len(snapshot["items"]) for snapshot in selected)
    if wanted is None and not is_subset and total != args.expected_total:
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
    dataset_results = []
    try:
        if args.warmup_item_id:
            snapshot = selected[0]
            if args.warmup_item_id not in {item["id"] for item in snapshot["items"]}:
                raise SystemExit("warmup item is not in the first selected dataset.")
            active.clear()
            active.update(dataset=snapshot["dataset_name"], phase="warmup", completed=0, total=1)
            _run_phase(output, snapshot, "warmup", [args.warmup_item_id], args.pipeline, settings)
            return 0
        if is_subset:
            first = selected[0]
            first_slug = re.sub(r"[^a-z0-9]+", "-", first["dataset_name"].casefold()).strip("-")
            warmup_id = first.get("warmup_item_id") or first["items"][0]["id"]
            active.clear()
            active.update(dataset=first["dataset_name"], phase="warmup", completed=0, total=1)
            warmup_result = _run_phase(output, first, "warmup", [warmup_id], args.pipeline, settings, first_slug)
            if warmup_result["status"] != "completed":
                raise SystemExit("Warm-up failed; inspect the registered execution before proceeding.")
            for snapshot in selected:
                slug = re.sub(r"[^a-z0-9]+", "-", snapshot["dataset_name"].casefold()).strip("-")
                item_ids = [item["id"] for item in snapshot["items"]]
                active.clear()
                active.update(dataset=snapshot["dataset_name"], phase="subset", completed=0, total=len(item_ids))
                result = _run_phase(output, snapshot, "subset", item_ids, args.pipeline, settings, slug)
                if result["status"] != "completed":
                    raise SystemExit(f"{snapshot['dataset_name']} subset run failed.")
                dataset_results.append(_dataset_summary(snapshot, result))
        else:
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
                    if phase == "full":
                        dataset_results.append(_dataset_summary(snapshot, result))
    finally:
        ExperimentLangfuse._process_experiment_item = original

    summary = summarize_executions(dataset_results, settings)
    summary_name = "stage3-subset-summary.json" if is_subset else "stage3-eval-summary.json"
    compare_name = "stage3-subset-vs-stage1.json" if is_subset else "stage3-vs-stage1.json"
    (output / summary_name).write_text(json.dumps(summary, indent=2) + "\n")
    if args.baseline.exists():
        comparison = compare_to_baseline(summary, json.loads(args.baseline.read_text()))
        (output / compare_name).write_text(json.dumps(comparison, indent=2) + "\n")
        print("COMPARISON", json.dumps(comparison["aggregate"]), flush=True)
    return 0


def _dataset_summary(snapshot: dict, result: dict) -> dict:
    items = []
    for row in result.get("item_results") or []:
        evaluations = {item.get("name"): item for item in row.get("evaluations") or []}
        output = row.get("output") or {}
        items.append({
            "item_id": row.get("item_id"),
            "correctness": row.get("correctness_score"),
            "citation_support": (evaluations.get("citation_support_v1") or {}).get("value"),
            "latency_seconds": output.get("latency_seconds") or (output.get("timings") or {}).get("agent_seconds"),
            "failed": row.get("failed"),
        })
    scores = result.get("scores") or {}
    return {
        "dataset_name": snapshot["dataset_name"],
        "execution_id": result.get("execution_id"),
        "dataset_item_count": snapshot and len(snapshot["items"]),
        "completed_item_count": result.get("completed_item_count"),
        "failed_item_count": result.get("failed_item_count"),
        "scores": scores,
        "mean_latency_seconds": _mean([item["latency_seconds"] for item in items if item.get("latency_seconds") is not None]),
        "items": items,
    }


def _run_phase(output: Path, snapshot: dict, phase: str, item_ids: list[str],
               pipeline: str, settings: dict, slug: str | None = None) -> dict:
    from app.corpus_config import corpus_data_dir
    from app.experiments.execution import execute_execution
    from app.experiments.store import enqueue

    slug = slug or re.sub(r"[^a-z0-9]+", "-", snapshot["dataset_name"].casefold()).strip("-")
    execution_id = str(uuid.uuid4())
    payload = {
        "dataset_name": snapshot["dataset_name"],
        "dataset_version": snapshot["dataset_version"],
        "pipeline": pipeline,
        "variant_label": f"v2.34-stage3-{slug}-{phase}",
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
    result = dict(result)
    result["execution_id"] = execution_id
    return result


if __name__ == "__main__":
    raise SystemExit(main())
