"""Explicit entity-only preparation/build/evaluate commands. Preparation is inference-free."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import uuid

from app.corpus_config import corpus_data_dir, corpus_id
from app.entity_cards.build import Limits, atomic_json, build, build_contract, estimate
from app.entity_cards.comparison import check_protected, variant_config, variants
from app.entity_cards.contract import digest, effective_prompt, schema
from app.entity_cards.provider import OllamaExtractor
from app.entity_cards.validation import source_inventory


def read(path):
    return json.loads(Path(path).read_text())


def limits(args):
    return Limits(args.max_requests, args.max_tokens, args.max_seconds, args.max_storage_bytes)


def add_limits(parser):
    parser.add_argument("--max-requests", type=int, required=True)
    parser.add_argument("--max-tokens", type=int, required=True)
    parser.add_argument("--max-seconds", type=int, required=True)
    parser.add_argument("--max-storage-bytes", type=int, required=True)


def cli(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    contract = sub.add_parser("contract", help="Export effective prompt and schema without inference")
    contract.add_argument("--output", type=Path, required=True)
    inventory = sub.add_parser("inventory", help="Read existing passage collection only; no indexing/inference")
    inventory.add_argument("--pipeline", default="v2.19")
    inventory.add_argument("--output", type=Path, required=True)
    for name in ("prepare", "build"):
        p = sub.add_parser(name)
        p.add_argument("--sources", type=Path, required=True, help="Frozen inventory JSON from inventory command")
        p.add_argument("--variant", choices=[v["id"] for v in variants()], required=True)
        p.add_argument("--resolutions", type=Path, help="Reviewed source-anchored identity redirects, never loose names")
        if name == "build":
            p.add_argument("--authorization", type=Path, required=True)
            add_limits(p)
    sample = sub.add_parser("sample", help="Freeze reviewed target windows and 12 deterministic held-out windows; no extraction")
    sample.add_argument("--sources", type=Path, required=True)
    sample.add_argument("--targeted", type=Path, required=True)
    sample.add_argument("--output", type=Path, required=True)
    benchmark = sub.add_parser("benchmark", help="Phase 2 isolated serving measurements, no model calls")
    benchmark.add_argument("--entity-index", required=True)
    benchmark.add_argument("--requests", type=Path, required=True)
    benchmark.add_argument("--authorization", type=Path, required=True)
    benchmark.add_argument("--output", type=Path, required=True)
    benchmark.add_argument("--max-seconds", type=int, required=True)
    prep_eval = sub.add_parser("prepare-evaluation", help="Print frozen evaluation identity without fetching data or inference")
    prep_select = prep_eval.add_mutually_exclusive_group(required=True)
    prep_select.add_argument("--entity-index")
    prep_select.add_argument("--legacy", action="store_true")
    prep_eval.add_argument("--protocol", type=Path, required=True)
    evaluate = sub.add_parser("evaluate", help="Run one explicit completed artifact (or retained baseline), never builds")
    selection = evaluate.add_mutually_exclusive_group(required=True)
    selection.add_argument("--entity-index")
    selection.add_argument("--legacy", action="store_true")
    evaluate.add_argument("--protocol", type=Path, required=True)
    evaluate.add_argument("--authorization", type=Path, required=True)
    evaluate.add_argument("--max-usd", type=float, required=True)
    add_limits(evaluate)
    args = parser.parse_args(argv)
    check_protected()
    if args.command == "contract":
        args.output.mkdir(parents=True, exist_ok=True)
        (args.output / "effective-prompt.txt").write_text(effective_prompt())
        atomic_json(args.output / "schema.json", schema())
        print(json.dumps({"output": str(args.output), "prompt_sha256": digest(effective_prompt())}))
        return 0
    if args.command == "inventory":
        from app.entity_cards.inventory import live_inventory
        inventory = live_inventory(args.pipeline)
        atomic_json(args.output, inventory)
        source = source_inventory(inventory["passages"])
        print(json.dumps(estimate(source), indent=2))
        return 0
    if args.command == "sample":
        from app.entity_cards.sample import select_sample
        inventory = read(args.sources)
        source = source_inventory(inventory["passages"])
        sample = select_sample(source, read(args.targeted))
        members = {pid for w in sample["windows"] for pid in w["members"]}
        atomic_json(args.output, {**inventory, "scope": "sample", "sample": sample,
                                "passages": [row for pid, row in source.items() if pid in members]})
        print(json.dumps({"sample_id": sample["sample_id"], "windows": len(sample["windows"]), "review_status": "unreviewed"}))
        return 0
    if args.command == "benchmark":
        from app.entity_cards.benchmark import benchmark
        from app.entity_cards.artifacts import resolve_artifact
        artifact = resolve_artifact(args.entity_index)
        requests = read(args.requests)
        frozen = {"artifact_id": args.entity_index, "manifest_checksum": artifact["manifest_checksum"], "requests": requests, "calls_per_condition": 100}
        authorization = read(args.authorization)
        if authorization.get("phase_2_authorized") is not True or authorization.get("benchmark_contract") != digest(frozen):
            raise ValueError("Phase 2 benchmark authorization must match " + digest(frozen))
        if args.max_seconds <= 0:
            raise ValueError("positive benchmark time limit required")
        atomic_json(args.output, benchmark(args.entity_index, requests, args.max_seconds))
        return 0
    if args.command in {"prepare", "build"}:
        inventory = read(args.sources)
        if inventory["corpus"] != corpus_id():
            raise ValueError("source inventory corpus mismatch")
        source = source_inventory(inventory["passages"])
        variant = variant_config(args.variant)
        resolutions = read(args.resolutions) if args.resolutions else {}
        frozen = build_contract(source, variant, inventory["collection"], inventory["corpus"], inventory["corpus_checksum"], resolutions, {k:v for k,v in inventory.items() if k != "passages"})
        if args.command == "prepare":
            print(json.dumps({"build_contract": digest(frozen), "contract": frozen, "budget": estimate(source, inventory)}, indent=2))
            return 0
        from app.entity_cards.inventory import verify_live
        verify_live(inventory)
        try:
            manifest = build(sources=source, variant=variant, collection=inventory["collection"], corpus=inventory["corpus"],
                         corpus_checksum=inventory["corpus_checksum"], root=corpus_data_dir(),
                         provider=OllamaExtractor(variant["model"], variant["digest"]), limits=limits(args),
                         authorization=read(args.authorization), resolutions=resolutions, source_pin={k:v for k,v in inventory.items() if k != "passages"})
            print(json.dumps(manifest, indent=2))
        finally:
            check_protected()
        return 0
    if args.command == "prepare-evaluation":
        from app.entity_cards.evaluation import prepare_evaluation
        print(json.dumps(prepare_evaluation(read(args.protocol), args.entity_index), indent=2))
        return 0
    if args.command == "evaluate":
        from app.entity_cards.evaluation import evaluate
        result = evaluate(read(args.protocol), read(args.authorization), args.entity_index, limits(args), args.max_usd)
        print(json.dumps(result, indent=2))
        check_protected()
        return 0 if all(r["status"] == "completed" for r in result) else 1


if __name__ == "__main__":
    raise SystemExit(cli())
