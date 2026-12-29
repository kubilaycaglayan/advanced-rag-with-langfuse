"""Score Alienist set-1 v2.65 run with remapped qrels and local qwen3:8b Faith/Rel."""
from __future__ import annotations

import json
import statistics
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.evaluation.metrics import score_trace

EXECUTION_ID = "5d96c75c-990f-4f63-b748-e821f2deae26"
DATASET = "set-1"
QRELS = "corpora/thealienist/retrieval-qrels.v2-036190559990bc1ffe47.json"
JUDGE_MODEL = "qwen3:8b"


def summarize(items: dict[str, dict]) -> dict[str, dict[str, float | int | None]]:
    names = sorted({name for item in items.values() for name in item.get("metrics", {})})
    out = {}
    for name in names:
        vals = [
            item["metrics"][name]
            for item in items.values()
            if isinstance(item.get("metrics", {}).get(name), (int, float))
        ]
        out[name] = {"mean": statistics.mean(vals) if vals else None, "valid_count": len(vals)}
    return out


def main() -> int:
    folder = Path(__file__).resolve().parent
    qrels_path = ROOT / QRELS
    result = json.loads((ROOT / "data/thealienist/executions" / EXECUTION_ID / "results.json").read_text(encoding="utf-8"))
    output_path = folder / "v2.65-set-1-full.json"
    output = {
        "pipeline": "v2.65",
        "corpus": "thealienist",
        "dataset": DATASET,
        "execution_id": EXECUTION_ID,
        "qrels": QRELS,
        "judge_model": JUDGE_MODEL,
        "items": {},
    }
    lats = [
        item["output"]["latency_seconds"]
        for item in result["item_results"]
        if isinstance(item.get("output"), dict) and item["output"].get("latency_seconds") is not None
    ]
    tools = [
        item["output"].get("tool_calls", 0) or 0
        for item in result["item_results"]
        if isinstance(item.get("output"), dict)
    ]
    output["latency_mean_seconds"] = statistics.mean(lats)
    output["latency_median_seconds"] = statistics.median(lats)
    output["mean_tool_calls"] = statistics.mean(tools)

    for item in result["item_results"]:
        cid = item["item_id"]
        score = score_trace(
            item["trace_id"],
            qrels_path,
            DATASET,
            cid,
            (5, 10),
            JUDGE_MODEL,
            write=False,
            include_answer_quality=True,
        )
        output["items"][cid] = {
            "trace_id": item["trace_id"],
            "metrics": score["metrics"],
            "errors": score["errors"],
            "search_calls": len(score.get("search_calls") or []),
            "union_passage_count": score.get("union_passage_count"),
            "direct_gold_count": score.get("direct_gold_count"),
            "direct_gold_found": score.get("direct_gold_found"),
            "faithfulness_reason": (score.get("faithfulness") or {}).get("reason"),
            "relevancy_reason": (score.get("relevancy") or {}).get("reason"),
        }
        output["summary"] = summarize(output["items"])
        output_path.write_text(json.dumps(output, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        print(f"alienist set-1: {len(output['items'])}/{len(result['item_results'])} {cid}", flush=True)
    print("LATENCY:", round(output["latency_mean_seconds"], 3), "MEDIAN:", round(output["latency_median_seconds"], 3), "TOOLS:", round(output["mean_tool_calls"], 2), flush=True)
    print("SUMMARY:", json.dumps(output["summary"], sort_keys=True), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
