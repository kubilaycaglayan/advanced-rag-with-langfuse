"""Stage 2 pilot gate: quote-match rate, grounding breakdown, artifact validity."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from app.entity_cards.artifacts import load_artifact, resolve_artifact, verify_sources
from app.entity_cards.readers import project
from app.entity_cards.teacher_ground import ground_cards
from app.entity_cards.validation import source_inventory

QUOTE_MATCH_GATE = 0.90


def _cards_from_payload(payload) -> list[dict[str, Any]]:
    cards = payload["cards"] if isinstance(payload, dict) and "cards" in payload else payload
    if cards and isinstance(cards[0], dict) and "payload" in cards[0]:
        return [row["payload"] for row in cards]
    return list(cards)


def per_entity_summary(grounding: dict[str, Any]) -> list[dict[str, Any]]:
    grouped: dict[str, dict[str, Any]] = {}
    for row in grounding["quotes"]:
        key = row["owner"]
        item = grouped.setdefault(key, {
            "owner": key,
            "canonical_name": row["canonical_name"],
            "entity_class": row["entity_class"],
            "total_quotes": 0,
            "matched_quotes": 0,
            "ambiguous_quotes": 0,
            "mismatched_quotes": 0,
        })
        item["total_quotes"] += 1
        if row["status"] == "matched":
            item["matched_quotes"] += 1
        elif row["status"] == "ambiguous":
            item["ambiguous_quotes"] += 1
        else:
            item["mismatched_quotes"] += 1
    summary = []
    for item in grouped.values():
        total = item["total_quotes"]
        item["quote_match_rate"] = (item["matched_quotes"] / total) if total else 0.0
        summary.append(item)
    return summary


def validate_artifact(artifact_id: str, *, root, collection=None, corpus_checksum=None, sources=None) -> dict[str, Any]:
    try:
        manifest = resolve_artifact(artifact_id, root=root, collection=collection, corpus_checksum=corpus_checksum)
        loaded_manifest, data = load_artifact(artifact_id, root=root, collection=collection, corpus_checksum=corpus_checksum)
        if sources is not None:
            verify_sources(data, source_inventory(sources.values() if isinstance(sources, dict) else sources))
        projected = project(loaded_manifest, data)
        if projected.get("format") != "entity-claims-v2":
            raise ValueError("projected artifact format mismatch")
        return {
            "ok": True,
            "artifact_id": artifact_id,
            "cards": len(projected["cards"]),
            "claims": len(projected["claims"]),
            "manifest_checksum": manifest["manifest_checksum"],
        }
    except Exception as exc:
        return {"ok": False, "artifact_id": artifact_id, "error": str(exc)}


def score_pilot(
    *,
    cards,
    sources,
    artifact_id: str | None = None,
    root=None,
    collection=None,
    corpus_checksum=None,
    gate: float = QUOTE_MATCH_GATE,
) -> dict[str, Any]:
    inventory = source_inventory(sources.values() if isinstance(sources, dict) else sources)
    grounding = ground_cards(_cards_from_payload(cards), inventory)
    artifact = {"ok": False, "error": "artifact not scored"}
    if artifact_id:
        artifact = validate_artifact(
            artifact_id,
            root=root,
            collection=collection,
            corpus_checksum=corpus_checksum,
            sources=inventory,
        )
    rate = grounding["quote_match_rate"]
    passed = bool(grounding["total_quotes"]) and rate >= gate and (artifact["ok"] if artifact_id else True)
    if artifact_id and not artifact["ok"]:
        passed = False
    return {
        "total_quotes": grounding["total_quotes"],
        "matched_quotes": grounding["matched_quotes"],
        "quote_match_rate": rate,
        "gate": gate,
        "ambiguous_quotes": grounding["ambiguous_quotes"],
        "mismatched_quotes": grounding["mismatched_quotes"],
        "ambiguous": [row for row in grounding["quotes"] if row["status"] == "ambiguous"],
        "mismatched": [row for row in grounding["quotes"] if row["status"] == "mismatched"],
        "schema_artifact_validation": artifact,
        "per_entity": per_entity_summary(grounding),
        "passed": passed,
    }


def cli(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Stage 2 pilot gate scorer.")
    parser.add_argument("--cards", type=Path, required=True)
    parser.add_argument("--passages", type=Path, required=True)
    parser.add_argument("--artifact-id")
    parser.add_argument("--root", type=Path)
    parser.add_argument("--collection")
    parser.add_argument("--corpus-checksum")
    parser.add_argument("--gate", type=float, default=QUOTE_MATCH_GATE)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args(argv)
    cards = json.loads(args.cards.read_text())
    passages = json.loads(args.passages.read_text())
    sources = passages["passages"] if isinstance(passages, dict) and "passages" in passages else passages
    report = score_pilot(
        cards=cards,
        sources=sources,
        artifact_id=args.artifact_id,
        root=args.root,
        collection=args.collection or (passages.get("collection") if isinstance(passages, dict) else None),
        corpus_checksum=args.corpus_checksum or (passages.get("corpus_checksum") if isinstance(passages, dict) else None),
        gate=args.gate,
    )
    text = json.dumps(report, indent=2, ensure_ascii=False)
    if args.output:
        args.output.write_text(text + "\n", encoding="utf-8")
    print(text)
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(cli())
