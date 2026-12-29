"""Score the 3 qualifying v2.65 archive runs (QA.csv, set3, right-set-3) with remapped qrels and local Faith/Rel."""
from __future__ import annotations

import json
import statistics
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.evaluation.metrics import score_trace

QRELS = "corpora/millennium/retrieval-qrels.v5-59b17360dd15df4153a1.json"
JUDGE_MODEL = "qwen3:8b"

RUNS = [
    {
        "pipeline": "v2.65",
        "dataset": "QA.csv",
        "execution_id": "680975f4-5b1f-4f50-8441-26df0099a596",
    },
    {
        "pipeline": "v2.65",
        "dataset": "set3",
        "execution_id": "8b7e645b-73f6-4660-a206-677f6a8301f4",
    },
    {
        "pipeline": "v2.65",
        "dataset": "right-set-3",
        "execution_id": "41d9028b-409b-4098-baeb-da76e865b8c0",
    },
]


def summarize(items: dict[str, dict]) -> dict[str, dict[str, float | int | None]]:
    names = sorted({name for item in items.values() for name in item.get("metrics", {})})
    summary = {}
    for name in names:
        values = [
            item["metrics"][name]
            for item in items.values()
            if isinstance(item.get("metrics", {}).get(name), (int, float))
        ]
        summary[name] = {
            "mean": statistics.mean(values) if values else None,
            "valid_count": len(values),
        }
    return summary


def main() -> int:
    folder = Path(__file__).resolve().parent
    qrels_path = ROOT / QRELS
    qrels_all = json.loads(qrels_path.read_text(encoding="utf-8"))["datasets"]

    for run in RUNS:
        execution_dir = ROOT / "data/millennium/executions" / run["execution_id"]
        result = json.loads((execution_dir / "results.json").read_text(encoding="utf-8"))
        qrels = qrels_all.get(run["dataset"], {})
        slug = run["dataset"].replace(" ", "-").lower()
        output_path = folder / f"v2.65-{slug}-full.json"
        output = json.loads(output_path.read_text(encoding="utf-8")) if output_path.exists() else {
            "pipeline": run["pipeline"],
            "dataset": run["dataset"],
            "execution_id": run["execution_id"],
            "qrels": QRELS,
            "judge_model": JUDGE_MODEL,
            "include_answer_quality": True,
            "items": {},
        }
        for item in result["item_results"]:
            cid = item["item_id"]
            if cid in output["items"]:
                continue
            try:
                score = score_trace(
                    item["trace_id"],
                    qrels_path,
                    run["dataset"],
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
                    "in_qrels": cid in qrels,
                    "method": "full quality metrics",
                }
            except Exception as exc:
                output["items"][cid] = {
                    "trace_id": item["trace_id"],
                    "metrics": {},
                    "errors": [f"{type(exc).__name__}: {exc}"],
                }
            output["summary"] = summarize(output["items"])
            output_path.write_text(json.dumps(output, indent=2, sort_keys=True) + "\n", encoding="utf-8")
            print(f"v2.65 {run['dataset']}: {len(output['items'])}/{len(result['item_results'])} {cid}", flush=True)
        print(f"SUMMARY {run['dataset']}: {json.dumps(output['summary'], sort_keys=True)}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
