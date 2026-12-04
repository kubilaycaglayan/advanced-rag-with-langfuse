"""Score the completed run's traces with the repository quality metrics."""

import json
import statistics
import sys
from pathlib import Path

from app.evaluation.metrics import score_trace


def main() -> None:
    execution_id = sys.argv[1]
    root = Path(__file__).resolve().parents[3]
    folder = Path(__file__).resolve().parent
    result = json.loads((root / "data/millennium/executions" / execution_id / "results.json").read_text())
    if result["status"] not in {"completed", "partial"}:
        raise SystemExit(f"Experiment status: {result['status']}")
    output_path = folder / "quality-metrics.json"
    output = json.loads(output_path.read_text()) if output_path.exists() else {
        "execution_id": execution_id,
        "judge_model": "qwen3.6:35b-judge-16k",
        "items": {},
    }
    if output["execution_id"] != execution_id:
        raise SystemExit("Existing quality results belong to another execution")

    for item in result["item_results"]:
        item_id = item["item_id"]
        if item_id in output["items"]:
            continue
        try:
            score = score_trace(
                item["trace_id"],
                root / "corpora/millennium/retrieval-qrels.json",
                "QA.csv", item_id, (5, 10), output["judge_model"], write=True,
            )
            output["items"][item_id] = {
                "trace_id": item["trace_id"],
                "metrics": score["metrics"],
                "errors": score["errors"],
                "faithfulness_reason": score["faithfulness"].get("reason"),
                "relevancy_reason": score["relevancy"].get("reason"),
            }
        except Exception as exc:
            output["items"][item_id] = {"trace_id": item["trace_id"], "metrics": {},
                                        "errors": [f"{type(exc).__name__}: {exc}"]}
        output_path.write_text(json.dumps(output, indent=2, sort_keys=True) + "\n")
        print(f"{len(output['items'])}/{len(result['item_results'])}: {item_id}", flush=True)

    names = sorted({name for item in output["items"].values() for name in item["metrics"]})
    output["summary"] = {
        name: {"mean": statistics.mean(values) if values else None, "valid_count": len(values)}
        for name in names
        for values in [[item["metrics"][name] for item in output["items"].values()
                        if isinstance(item["metrics"].get(name), (int, float))]]
    }
    output_path.write_text(json.dumps(output, indent=2, sort_keys=True) + "\n")


if __name__ == "__main__":
    main()
