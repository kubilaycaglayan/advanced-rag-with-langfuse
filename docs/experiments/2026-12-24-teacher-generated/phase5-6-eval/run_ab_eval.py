"""Phase 5/6 A/B evaluation harness: v2.34 + opt-in Teacher-Generated indexes vs Stage 1 4b baseline."""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import re
import sys
import uuid

ROOT = Path(__file__).resolve().parents[4]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

PRIMARY_MODEL = "qwen3:4b-instruct-2507-q4_K_M"
FALLBACK_MODEL = "qwen3:8b"
ALLOWED_MODELS = (
    PRIMARY_MODEL,
    FALLBACK_MODEL,
    "qwen4:35b-a3b",
    "qwen3:1.7b",
    "qwen3-4b-2507:cpt-expB-dpo-q4km",
    "qwen3-1.7b:cpt-expA-q4km",
)
DATASETS = (
    ("QA.csv", "2026-12-09T20:35:17.048000+00:00"),
    ("Additional Questions", "2026-11-30T11:07:56.984000+00:00"),
    ("set3", "2026-11-30T14:14:59.843000+00:00"),
    ("right-set-3", "2026-11-30T14:23:35.216000+00:00"),
)
STAGE1_SUMMARY = Path(__file__).resolve().parents[1] / "stage1-4b-baseline-summary.json"
DEFAULT_ENTITY_INDEX = "ec2_0b9d2d5df9c6c8d95651745c03dcc83a2ca200d21bbc7136f0bd0438b3268301"
DEFAULT_SCENE_COLLECTION = "millennium_books_59b17360dd15df4153a1_teacher_scenes_5359480156b5"
DEFAULT_EVENTS_PATH = "/workspace/data/millennium/teacher-indexes/timeline-events.json"
DEFAULT_HIERARCHY_PATH = "/workspace/data/millennium/teacher-indexes/hierarchy.json"


def _mean(values: list[float]) -> float | None:
    return (sum(values) / len(values)) if values else None


def build_settings(args) -> dict:
    settings: dict = {}
    if args.model:
        model = args.model.strip()
        if model not in ALLOWED_MODELS:
            raise ValueError(f"model must be one of {', '.join(ALLOWED_MODELS)}")
        settings["agent_model"] = model
    provider = getattr(args, "provider", None)
    if provider is not None:
        settings["agent_provider"] = provider
    reasoning_effort = getattr(args, "reasoning_effort", None)
    if reasoning_effort is not None:
        settings["agent_reasoning_effort"] = reasoning_effort
    if args.use_entity_cards:
        settings["entity_index"] = args.entity_index
        settings["teacher_entity_prefill"] = True
    if args.use_scenes:
        settings["scene_collection_override"] = args.scene_collection
    if args.use_events:
        settings["teacher_events_path"] = args.events_path
        settings["teacher_events_prefill"] = True
    if args.use_hierarchy:
        settings["teacher_hierarchy_path"] = args.hierarchy_path
        settings["teacher_hierarchy_prefill"] = True
    return settings


def filter_selected_items(selected: list[dict], item_ids: list[str] | None) -> list[dict]:
    if not item_ids:
        return selected
    wanted = {str(x).strip() for x in item_ids if str(x).strip()}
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
        raise ValueError(f"requested item_id(s) not found: {', '.join(missing)}")
    return filtered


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
    return {
        "dataset_name": snapshot["dataset_name"],
        "execution_id": result.get("execution_id"),
        "dataset_item_count": len(snapshot["items"]),
        "completed_item_count": result.get("completed_item_count"),
        "failed_item_count": result.get("failed_item_count"),
        "scores": result.get("scores") or {},
        "mean_latency_seconds": _mean([float(it["latency_seconds"]) for it in items if it.get("latency_seconds") is not None]),
        "items": items,
    }


def _run_phase(output: Path, snapshot: dict, phase: str, item_ids: list[str],
               pipeline: str, label: str, settings: dict, slug: str) -> dict:
    from app.corpus_config import corpus_data_dir
    from app.experiments.execution import execute_execution
    from app.experiments.store import enqueue

    execution_id = str(uuid.uuid4())
    payload = {
        "dataset_name": snapshot["dataset_name"],
        "dataset_version": snapshot["dataset_version"],
        "pipeline": pipeline,
        "variant_label": f"{pipeline}-{label}-{slug}-{phase}",
        "settings": settings,
        "item_ids": item_ids,
        "cache_mode": "bypass",
    }
    enqueue(execution_id, payload, None)
    print("START", label, snapshot["dataset_name"], phase, execution_id, flush=True)
    result = execute_execution(execution_id)
    summary = {k: v for k, v in result.items() if k not in {"item_results", "index_observability", "managed_evaluators"}}
    summary["dataset_name"] = snapshot["dataset_name"]
    summary["artifact_path"] = str(corpus_data_dir() / "executions" / execution_id)
    (output / f"{slug}-{phase}.json").write_text(json.dumps(summary, indent=2) + "\n")
    print("RESULT", json.dumps({
        "label": label,
        "dataset": snapshot["dataset_name"],
        "phase": phase,
        "status": result.get("status"),
        "completed": result.get("completed_item_count"),
        "failed": result.get("failed_item_count"),
        "scores": result.get("scores"),
    }), flush=True)
    result = dict(result)
    result["execution_id"] = execution_id
    return result


def compare_items_to_baseline(summary: dict, baseline: dict) -> dict:
    base_by_id: dict[str, dict] = {}
    for ds in baseline.get("datasets") or []:
        for it in ds.get("items") or []:
            base_by_id[str(it["item_id"])] = it

    item_diffs = []
    cur_corrs, base_corrs = [], []
    cur_cites, base_cites = [], []
    cur_lats, base_lats = [], []

    for ds in summary.get("datasets") or []:
        for it in ds.get("items") or []:
            iid = str(it["item_id"])
            b = base_by_id.get(iid) or {}
            cc = it.get("correctness")
            bc = b.get("correctness")
            cs = it.get("citation_support")
            bs = b.get("citation_support")
            cl = it.get("latency_seconds")
            bl = b.get("latency_seconds")
            if cc is not None and bc is not None:
                cur_corrs.append(float(cc))
                base_corrs.append(float(bc))
            if cs is not None and bs is not None:
                cur_cites.append(float(cs))
                base_cites.append(float(bs))
            if cl is not None and bl is not None:
                cur_lats.append(float(cl))
                base_lats.append(float(bl))
            item_diffs.append({
                "dataset": ds["dataset_name"],
                "item_id": iid,
                "question": b.get("question") or "",
                "baseline_correctness": bc,
                "current_correctness": cc,
                "correctness_delta": None if cc is None or bc is None else round(float(cc) - float(bc), 4),
                "baseline_citation": bs,
                "current_citation": cs,
                "baseline_latency": bl,
                "current_latency": cl,
            })
    return {
        "matched_items": len(cur_corrs),
        "baseline_mean_correctness": _mean(base_corrs),
        "current_mean_correctness": _mean(cur_corrs),
        "correctness_delta": None if not cur_corrs else round(_mean(cur_corrs) - _mean(base_corrs), 4),
        "baseline_mean_citation": _mean(base_cites),
        "current_mean_citation": _mean(cur_cites),
        "citation_delta": None if not cur_cites else round(_mean(cur_cites) - _mean(base_cites), 4),
        "baseline_mean_latency": _mean(base_lats),
        "current_mean_latency": _mean(cur_lats),
        "latency_delta": None if not cur_lats else round(_mean(cur_lats) - _mean(base_lats), 4),
        "items": item_diffs,
    }


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--label", required=True, help="Short experiment variant label")
    parser.add_argument("--pipeline", default="v2.34")
    parser.add_argument("--model", default=None, help="Optional agent_model override (omit to use pipeline draft's own model; OpenAI auto-resolves gpt-6-luna)")
    parser.add_argument("--provider", choices=("ollama", "openai"), default=None)
    parser.add_argument("--reasoning-effort", choices=("none", "low", "medium", "high", "xhigh", "max"), default=None)
    parser.add_argument("--use-entity-cards", action="store_true")
    parser.add_argument("--entity-index", default=DEFAULT_ENTITY_INDEX)
    parser.add_argument("--use-scenes", action="store_true")
    parser.add_argument("--scene-collection", default=DEFAULT_SCENE_COLLECTION)
    parser.add_argument("--use-events", action="store_true")
    parser.add_argument("--events-path", default=DEFAULT_EVENTS_PATH)
    parser.add_argument("--use-hierarchy", action="store_true")
    parser.add_argument("--hierarchy-path", default=DEFAULT_HIERARCHY_PATH)
    parser.add_argument("--dataset", action="append")
    parser.add_argument("--item-id", "--item-ids", dest="item_id", action="append")
    parser.add_argument("--baseline", type=Path, default=STAGE1_SUMMARY)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--confirm-eval", action="store_true")
    args = parser.parse_args(argv)
    if not args.confirm_eval:
        raise SystemExit("live evaluation requires --confirm-eval")

    settings = build_settings(args)
    from app.experiments.datasets import _dataset_for, _item_question
    from app.experiments.execution import _client
    from app.experiments.telemetry import ExperimentLangfuse
    from app.identity import source_manifest
    from app.pipelines.resolver import resolve
    from app.storage import initialize

    output = Path(args.output_dir)
    output.mkdir(parents=True, exist_ok=True)
    resolved = resolve(args.pipeline, settings)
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
    is_subset = bool(args.item_id)
    if is_subset:
        selected = filter_selected_items(selected, args.item_id)

    (output / "config.json").write_text(json.dumps({
        "label": args.label,
        "pipeline": args.pipeline,
        "pipeline_id": resolved.pipeline_id,
        "settings": settings,
        "source": source_manifest(str(Path.cwd())),
        "is_subset": is_subset,
        "item_count": sum(len(s["items"]) for s in selected),
    }, indent=2) + "\n")

    original = ExperimentLangfuse._process_experiment_item
    active: dict = {}

    async def log_item(self, item, *positional, **keywords):
        result = await original(self, item, *positional, **keywords)
        active["completed"] += 1
        print("PROGRESS", args.label, active["dataset"], active["phase"],
              f"{active['completed']}/{active['total']}", item.id, flush=True)
        return result

    ExperimentLangfuse._process_experiment_item = log_item
    dataset_results = []
    try:
        if is_subset:
            first = selected[0]
            first_slug = re.sub(r"[^a-z0-9]+", "-", first["dataset_name"].casefold()).strip("-")
            warmup_id = first.get("warmup_item_id") or first["items"][0]["id"]
            active.update(dataset=first["dataset_name"], phase="warmup", completed=0, total=1)
            w = _run_phase(output, first, "warmup", [warmup_id], args.pipeline, args.label, settings, first_slug)
            if w["status"] not in ("completed", "partial") or (w.get("failed_item_count") or 0) > 0:
                raise SystemExit("Warm-up failed")
            for snapshot in selected:
                slug = re.sub(r"[^a-z0-9]+", "-", snapshot["dataset_name"].casefold()).strip("-")
                item_ids = [item["id"] for item in snapshot["items"]]
                active.update(dataset=snapshot["dataset_name"], phase="subset", completed=0, total=len(item_ids))
                r = _run_phase(output, snapshot, "subset", item_ids, args.pipeline, args.label, settings, slug)
                if r["status"] not in ("completed", "partial") or (r.get("failed_item_count") or 0) > 0:
                    raise SystemExit(f"{snapshot['dataset_name']} subset failed")
                dataset_results.append(_dataset_summary(snapshot, r))
        else:
            for snapshot in selected:
                slug = re.sub(r"[^a-z0-9]+", "-", snapshot["dataset_name"].casefold()).strip("-")
                warmup_id = snapshot["items"][0]["id"]
                for phase, item_ids in (("warmup", [warmup_id]), ("full", [item["id"] for item in snapshot["items"]])):
                    active.update(dataset=snapshot["dataset_name"], phase=phase, completed=0, total=len(item_ids))
                    r = _run_phase(output, snapshot, phase, item_ids, args.pipeline, args.label, settings, slug)
                    if r["status"] not in ("completed", "partial") or (r.get("failed_item_count") or 0) > 0:
                        raise SystemExit(f"{snapshot['dataset_name']} {phase} failed")
                    if phase == "full":
                        dataset_results.append(_dataset_summary(snapshot, r))
    finally:
        ExperimentLangfuse._process_experiment_item = original

    all_items = [it for ds in dataset_results for it in ds["items"]]
    summary = {
        "label": args.label,
        "pipeline_version": args.pipeline,
        "pipeline_id": resolved.pipeline_id,
        "settings": settings,
        "datasets": dataset_results,
        "aggregate": {
            "count": len(all_items),
            "mean_correctness": _mean([float(it["correctness"]) for it in all_items if it.get("correctness") is not None]),
            "mean_citation_support": _mean([float(it["citation_support"]) for it in all_items if it.get("citation_support") is not None]),
            "mean_latency_seconds": _mean([float(it["latency_seconds"]) for it in all_items if it.get("latency_seconds") is not None]),
        },
    }
    (output / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")
    if args.baseline.exists():
        comp = compare_items_to_baseline(summary, json.loads(args.baseline.read_text()))
        (output / "vs-stage1.json").write_text(json.dumps(comp, indent=2) + "\n")
        print("VS_STAGE1", json.dumps({k: v for k, v in comp.items() if k != "items"}), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
