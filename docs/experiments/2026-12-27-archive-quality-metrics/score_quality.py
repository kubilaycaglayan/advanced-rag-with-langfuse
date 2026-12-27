"""Score recorded archive executions with remapped qrels and optional answer-quality judges."""
from __future__ import annotations

import argparse
import json
import statistics
from pathlib import Path

from app.evaluation.metrics import score_trace


ROOT = Path(__file__).resolve().parents[3]
RUNS = [
    {
        "pipeline": "v2.51",
        "dataset": "QA.csv",
        "execution_id": "8e6953e4-2ad9-4c57-9858-18327998acdb",
        "qrels": "corpora/millennium/retrieval-qrels.v5-59b17360dd15df4153a1.json",
        "answer_quality": False,
    },
    {
        "pipeline": "v2.51",
        "dataset": "Additional Questions",
        "execution_id": "e2c37aee-4a1e-4361-a30b-64658ce19068",
        "qrels": "corpora/millennium/retrieval-qrels.v5-59b17360dd15df4153a1.json",
        "answer_quality": False,
    },
    {
        "pipeline": "v2.51",
        "dataset": "set3",
        "execution_id": "de3e9bde-458d-407c-9ede-aef5ba316cc0",
        "qrels": "corpora/millennium/retrieval-qrels.v5-59b17360dd15df4153a1.json",
        "answer_quality": False,
    },
    {
        "pipeline": "v2.51",
        "dataset": "right-set-3",
        "execution_id": "65a15231-f07d-41a6-805d-cc2a0cb099b5",
        "qrels": "corpora/millennium/retrieval-qrels.v5-59b17360dd15df4153a1.json",
        "answer_quality": False,
    },
    {
        "pipeline": "v2.33",
        "dataset": "QA.csv",
        "execution_id": "08c638b7-cd1e-43f1-9266-4e29768ab1e2",
        "qrels": "corpora/millennium/retrieval-qrels.v5-6ceed065d4141e932cac.json",
        "answer_quality": True,
    },
    {
        "pipeline": "v2.33",
        "dataset": "right-set-3",
        "execution_id": "ea436f77-bf3f-434a-9f5a-ff397f539b35",
        "qrels": "corpora/millennium/retrieval-qrels.v5-6ceed065d4141e932cac.json",
        "answer_quality": True,
    },
]


def summarize(items: dict[str, dict]) -> dict[str, dict[str, float | int | None]]:
    names = sorted({name for item in items.values() for name in item.get("metrics", {})})
    summary = {}
    for name in names:
        values = [item["metrics"][name] for item in items.values()
                  if isinstance(item.get("metrics", {}).get(name), (int, float))]
        summary[name] = {
            "mean": statistics.mean(values) if values else None,
            "valid_count": len(values),
        }
    return summary


def score_run(run: dict, *, write: bool, retrieval_only: bool, limit: int | None,
              item_id: str | None, judge_model: str) -> Path:
    folder = Path(__file__).resolve().parent
    execution_dir = ROOT / "data/millennium/executions" / run["execution_id"]
    result = json.loads((execution_dir / "results.json").read_text())
    if result["status"] not in {"completed", "partial"}:
        raise SystemExit(f"Experiment status: {result['status']}")
    qrels_path = ROOT / run["qrels"]
    qrels = json.loads(qrels_path.read_text())["datasets"].get(run["dataset"], {})
    include_answer_quality = run["answer_quality"] and not retrieval_only
    suffix = "retrieval" if not include_answer_quality else "full"
    output_path = folder / f"{run['pipeline']}-{run['dataset'].replace(' ', '-').lower()}-{suffix}.json"
    output = json.loads(output_path.read_text()) if output_path.exists() else {
        "pipeline": run["pipeline"],
        "dataset": run["dataset"],
        "execution_id": run["execution_id"],
        "qrels": run["qrels"],
        "judge_model": judge_model if include_answer_quality else None,
        "include_answer_quality": include_answer_quality,
        "items": {},
    }
    if output["execution_id"] != run["execution_id"]:
        raise SystemExit("Existing quality results belong to another execution")

    scored = 0
    for item in result["item_results"]:
        current_id = item["item_id"]
        if item_id and current_id != item_id:
            continue
        if current_id in output["items"] and not item_id:
            continue
        if current_id not in qrels:
            output["items"][current_id] = {
                "trace_id": item["trace_id"],
                "metrics": {},
                "errors": [],
                "method": "skipped; no retrieval qrels",
            }
        else:
            try:
                score = score_trace(
                    item["trace_id"], qrels_path, run["dataset"], current_id, (5, 10),
                    judge_model, write=write, include_answer_quality=include_answer_quality,
                )
                output["items"][current_id] = {
                    "trace_id": item["trace_id"],
                    "metrics": score["metrics"],
                    "errors": score["errors"],
                    "search_calls": len(score.get("search_calls") or []),
                    "union_passage_count": score.get("union_passage_count"),
                    "direct_gold_count": score.get("direct_gold_count"),
                    "direct_gold_found": score.get("direct_gold_found"),
                    "faithfulness_reason": (score.get("faithfulness") or {}).get("reason"),
                    "relevancy_reason": (score.get("relevancy") or {}).get("reason"),
                    "method": "retrieval only" if not include_answer_quality else "full quality metrics",
                }
            except Exception as exc:
                output["items"][current_id] = {
                    "trace_id": item["trace_id"],
                    "metrics": {},
                    "errors": [f"{type(exc).__name__}: {exc}"],
                }
        output["summary"] = summarize(output["items"])
        output_path.write_text(json.dumps(output, indent=2, sort_keys=True) + "\n")
        scored += 1
        print(f"{run['pipeline']} {run['dataset']}: {len(output['items'])}/{len(result['item_results'])}: {current_id}",
              flush=True)
        if limit is not None and scored >= limit:
            break
    output["summary"] = summarize(output["items"])
    output_path.write_text(json.dumps(output, indent=2, sort_keys=True) + "\n")
    return output_path


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pipeline", choices=["v2.51", "v2.33"])
    parser.add_argument("--dataset")
    parser.add_argument("--item-id")
    parser.add_argument("--limit", type=int)
    parser.add_argument("--write", action="store_true")
    parser.add_argument("--retrieval-only", action="store_true")
    parser.add_argument("--judge-model", default="qwen3:8b")
    args = parser.parse_args()
    selected = [run for run in RUNS
                if (args.pipeline is None or run["pipeline"] == args.pipeline)
                and (args.dataset is None or run["dataset"] == args.dataset)]
    if not selected:
        raise SystemExit("No matching runs")
    for run in selected:
        path = score_run(run, write=args.write, retrieval_only=args.retrieval_only,
                         limit=args.limit, item_id=args.item_id, judge_model=args.judge_model)
        print(path)


if __name__ == "__main__":
    main()
