"""Sequential frozen evaluations; no build, fallback, promotion or automatic next variant."""
from __future__ import annotations

import math
import json
import subprocess
import sys
import time
from pathlib import Path
import uuid

from app.entity_cards.budget import bounded_inference
from app.entity_cards.comparison import check_protected
from app.entity_cards.contract import digest


def evaluate(protocol, authorization, artifact_id, limits, max_usd):
    from app.corpus_config import corpus_data_dir
    from app.experiments.execution import execute_execution
    from app.pipelines.resolver import resolve
    if not math.isfinite(max_usd) or max_usd < 0:
        raise ValueError("explicit finite non-negative USD cap required")
    required = {"dataset_version", "item_ids", "dataset_snapshot_sha256", "evaluators_hash", "pipeline_config_hash",
                "agent_settings_hash", "source_inventory_hash", "scene_inventory_hash", "evaluator_output_cap", "evaluator_id", "evaluator_models"}
    if not required <= protocol.keys() or not protocol["dataset_version"] or not protocol["item_ids"]:
        raise ValueError("evaluation protocol must freeze dataset, ordered IDs, evaluators, pipeline, sources and scenes")
    if len(protocol["item_ids"]) != len(set(protocol["item_ids"])):
        raise ValueError("duplicate evaluation item IDs")
    settings = dict(protocol.get("settings", {}))
    if "entity_index" in settings:
        raise ValueError("select one artifact explicitly, not through protocol settings")
    if artifact_id:
        settings["entity_index"] = artifact_id
    run = resolve("v2.19", settings)
    frozen = {"protocol": protocol, "artifact_id": artifact_id, "pipeline_id": run.pipeline_id,
              "manifest_checksum": run.config.entity_index_checksum}
    if authorization.get("phase_2_authorized") is not True or authorization.get("evaluation_contract") != digest(frozen):
        raise ValueError("Phase 2 authorization must match frozen evaluation contract: " + digest(frozen))
    condition = protocol.get("condition")
    if condition not in {"cold", "warm"}:
        raise ValueError("freeze an explicit cold or warm answer condition in the evaluation protocol")
    cap = protocol["evaluator_output_cap"]
    if type(cap) is not int or cap <= 0:
        raise ValueError("positive frozen evaluator output budget required")
    # Do not bypass request limits via unbounded CLI/gateway judge implementations.
    from app.evaluation.specs import JUDGE_MODELS, DEFAULT_CORRECTNESS
    correctness = protocol.get("correctness_evaluator", DEFAULT_CORRECTNESS)
    if correctness in JUDGE_MODELS:
        raise ValueError("this evaluator executor lacks enforceable output limits; use a reviewed bounded protocol, not a fallback")
    comparison_id = digest(frozen)
    directory = corpus_data_dir() / "entity-card-experiments" / "evaluations" / comparison_id
    directory.mkdir(parents=True, exist_ok=True)
    from app.entity_cards.build import atomic_json, lock
    results = []
    from contextlib import nullcontext
    guard = bounded_inference(directory / "budget.json", limits, usd_cap=max_usd, local_output_cap=cap) if condition == "warm" else nullcontext()
    with lock(corpus_data_dir() / "entity-card-experiments" / ".evaluation.lock"), lock(directory / ".lock"), guard:
        atomic_json(directory / "contract.json", frozen)
        if condition == "warm":
            # Preload index/card data only: never warm the model with an unmeasured inference call.
            from app.entity_cards.readers import selected_cards
            from app.retrieval.passages import passage_index
            selected_cards(run.index["collection"], run.config)
            passage_index(run.index["collection"])
        started = time.monotonic()
        # Three repetitions are explicit parts of one selected-variant evaluation, not a variant loop.
        for repetition in range(3):
            path = directory / f"repetition-{repetition + 1}.json"
            if path.exists():
                raise ValueError("evaluation results already exist; inspect rather than overwrite")
            execution_id = str(uuid.uuid4())
            payload = {"pipeline": "v2.19", "settings": settings, "dataset_name": "set3",
                       "dataset_version": protocol["dataset_version"], "item_ids": protocol["item_ids"],
                       "cache_mode": "bypass", "correctness_evaluator": correctness,
                       "entity_comparison": protocol, "variant_label": artifact_id or "retained-legacy"}
            try:
                if condition == "cold":
                    item_results = []
                    for item_id in protocol["item_ids"]:
                        item_execution_id = str(uuid.uuid4())
                        item_path = directory / f"cold-{repetition + 1}-{digest(item_id)[:16]}.json"
                        request_path = item_path.with_suffix(".request.json")
                        atomic_json(request_path, {"protocol": protocol, "artifact_id": artifact_id, "authorization": authorization,
                            "payload": payload | {"item_ids": [item_id]}, "execution_id": item_execution_id,
                            "output_root": str(directory / "executions"), "result_path": str(item_path),
                            "budget_path": str(directory / "budget.json"), "limits": limits.__dict__, "max_usd": max_usd})
                        remaining = limits.seconds - (time.monotonic() - started)
                        if remaining <= 0:
                            raise RuntimeError("cold evaluation time budget exhausted")
                        subprocess.run([sys.executable, "-m", "app.entity_cards.evaluation", "--worker-request", str(request_path)],
                                       check=True, timeout=remaining)
                        item_result = json.loads(item_path.read_text())
                        item_results.append(item_result)
                        if item_result.get("status") != "completed":
                            break
                    result = {"status": "completed" if len(item_results) == len(protocol["item_ids"]) and all(r.get("status") == "completed" for r in item_results) else "failed",
                              "condition": "cold", "items": item_results}
                else:
                    result = execute_execution(execution_id, isolated_payload=payload, output_root=directory / "executions")
                atomic_json(path, result)
                results.append(result)
            finally:
                check_protected()
            if result.get("status") != "completed":
                break
    return results


def prepare_evaluation(protocol, artifact_id):
    """Resolve only; no providers, dataset fetches, queueing, or inference."""
    from app.pipelines.resolver import resolve
    settings = dict(protocol.get("settings", {}))
    if "entity_index" in settings:
        raise ValueError("entity_index must be selected explicitly")
    if artifact_id:
        settings["entity_index"] = artifact_id
    run = resolve("v2.19", settings)
    frozen = {"protocol": protocol, "artifact_id": artifact_id, "pipeline_id": run.pipeline_id,
              "manifest_checksum": run.config.entity_index_checksum}
    return {"contract": frozen, "evaluation_contract": digest(frozen), "phase_2_authorized": False}


def cold_worker(request_path):
    """One fresh answer process, including bounded answering AND evaluator calls."""
    import json
    from app.entity_cards.build import Limits, atomic_json
    from app.experiments.execution import execute_execution
    request = json.loads(Path(request_path).read_text())
    prepared = prepare_evaluation(request["protocol"], request["artifact_id"])
    if request["authorization"].get("phase_2_authorized") is not True or request["authorization"].get("evaluation_contract") != prepared["evaluation_contract"]:
        raise ValueError("cold worker requires the same frozen Phase 2 authorization")
    with bounded_inference(request["budget_path"], Limits(**request["limits"]), usd_cap=request["max_usd"],
                           local_output_cap=request["protocol"]["evaluator_output_cap"]):
        result = execute_execution(request["execution_id"], isolated_payload=request["payload"], output_root=request["output_root"])
        atomic_json(Path(request["result_path"]), result)


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description="Internal authorized cold-evaluation worker")
    parser.add_argument("--worker-request", required=True)
    cold_worker(parser.parse_args().worker_request)
