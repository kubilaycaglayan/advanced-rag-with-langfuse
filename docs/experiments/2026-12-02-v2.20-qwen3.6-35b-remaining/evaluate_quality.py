"""Score one completed dataset execution with the repository quality judges."""

import json
import statistics
import sys
from pathlib import Path

from langfuse import Langfuse

from app.evaluation.metrics import (
    extract_trace,
    faithfulness_context,
    fetch_observations,
    judge_faithfulness,
    judge_relevancy,
    score_trace,
)


DATASETS = {
    "set3": "set3",
    "right-set-3": "right-set-3",
    "additional": "Additional Questions",
}
JUDGE_MODEL = "qwen3.6:35b-judge-16k"


def score_without_qrels(trace_id: str, question: str) -> dict:
    """Score answer quality when a new item has no retrieval labels yet."""
    client = Langfuse()
    try:
        observations = fetch_observations(client, trace_id)
        _, _, _, answer, _ = extract_trace(observations)
        context, reason = faithfulness_context(observations)
        faithfulness = (judge_faithfulness(question, answer, context, JUDGE_MODEL)
                        if answer and context is not None else {"score": None, "reason": reason or "Missing answer"})
        relevancy = (judge_relevancy(question, answer, JUDGE_MODEL)
                     if answer else {"score": None, "reason": "Missing answer"})
        return {"metrics": {"qm_faithfulness_generation": faithfulness.get("score"),
                            "qm_relevancy_generation": relevancy.get("score")},
                "faithfulness": faithfulness, "relevancy": relevancy, "errors": [],
                "method": "answer quality only; no retrieval qrels"}
    finally:
        client.shutdown()


def main() -> None:
    key, execution_id = sys.argv[1:3]
    dataset = DATASETS[key]
    root = Path(__file__).resolve().parents[3]
    folder = Path(__file__).resolve().parent
    execution_dir = root / "data/millennium/executions" / execution_id
    result = json.loads((execution_dir / "results.json").read_text())
    manifest = json.loads((execution_dir / "manifest.json").read_text())
    if result["status"] not in {"completed", "partial"}:
        raise SystemExit(f"Experiment status: {result['status']}")
    if manifest["dataset_snapshot"]["dataset_name"] != dataset:
        raise SystemExit("Dataset name does not match the execution")
    questions = {item["id"]: item["input"]["question"]
                 for item in manifest["dataset_snapshot"]["items"]}
    qrels_path = root / "corpora/millennium/retrieval-qrels.json"
    qrels = json.loads(qrels_path.read_text())["datasets"].get(dataset, {})
    output_path = folder / f"quality-{key}.json"
    output = json.loads(output_path.read_text()) if output_path.exists() else {
        "dataset": dataset, "execution_id": execution_id, "judge_model": JUDGE_MODEL, "items": {},
    }
    if output["execution_id"] != execution_id:
        raise SystemExit("Existing quality results belong to another execution")

    for item in result["item_results"]:
        item_id = item["item_id"]
        if item_id in output["items"]:
            continue
        try:
            score = (score_trace(item["trace_id"], qrels_path, dataset, item_id,
                                 (5, 10), JUDGE_MODEL, write=True)
                     if item_id in qrels else
                     score_without_qrels(item["trace_id"], questions[item_id]))
            output["items"][item_id] = {
                "trace_id": item["trace_id"], "metrics": score["metrics"],
                "errors": score["errors"],
                "faithfulness_reason": score["faithfulness"].get("reason"),
                "relevancy_reason": score["relevancy"].get("reason"),
                "method": score.get("method", "full quality metrics"),
            }
        except Exception as exc:
            output["items"][item_id] = {"trace_id": item["trace_id"], "metrics": {},
                                        "errors": [f"{type(exc).__name__}: {exc}"]}
        output_path.write_text(json.dumps(output, indent=2, sort_keys=True) + "\n")
        print(f"{dataset}: {len(output['items'])}/{len(result['item_results'])}: {item_id}", flush=True)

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
