"""Remap retrieval qrels onto another passage collection by unique quote match."""
from __future__ import annotations

import argparse
import json
import os
from copy import deepcopy
from pathlib import Path
from typing import Any, Iterable

from qdrant_client import QdrantClient

from app.corpus_config import corpus_config


def load_collection_passages(collection: str, *, qdrant_url: str | None = None) -> list[dict[str, Any]]:
    client = QdrantClient(url=qdrant_url or os.getenv("QDRANT_URL", "http://127.0.0.1:6334"), timeout=30)
    passages: list[dict[str, Any]] = []
    offset = None
    while True:
        batch, offset = client.scroll(collection_name=collection, limit=500, offset=offset, with_payload=True)
        for point in batch:
            payload = dict(point.payload or {})
            passages.append({
                "id": str(point.id),
                "text": str(payload.get("text") or ""),
                "book": payload.get("book"),
                "chapter": payload.get("chapter"),
                "paragraph": payload.get("paragraph"),
                "section": payload.get("section"),
            })
        if offset is None:
            break
    return passages


def _paragraph_matches(row: dict[str, Any], passage: dict[str, Any]) -> bool:
    start = row.get("paragraph_start")
    end = row.get("paragraph_end")
    paragraph = passage.get("paragraph")
    if start is None or paragraph is None:
        return True
    try:
        paragraph_n = int(paragraph)
        start_n = int(start)
        end_n = int(end) if end is not None else start_n
    except (TypeError, ValueError):
        return True
    return start_n <= paragraph_n <= end_n or paragraph_n <= start_n <= end_n


def match_passage(row: dict[str, Any], passages: Iterable[dict[str, Any]]) -> dict[str, Any]:
    quote = row.get("quote")
    if not isinstance(quote, str) or not quote:
        raise ValueError("qrels passage is missing a quote")
    hits = [passage for passage in passages if quote in passage.get("text", "")]
    if row.get("book") is not None:
        hits = [passage for passage in hits if passage.get("book") == row.get("book")]
    confirmed = [passage for passage in hits if _paragraph_matches(row, passage)]
    if len(confirmed) == 1:
        return confirmed[0]
    if len(hits) == 1 and not confirmed:
        raise ValueError(
            f"quote matched one passage but book/paragraph confirmation failed for {row.get('short_id')}"
        )
    if not hits:
        raise ValueError(f"quote was not found for {row.get('short_id')}")
    raise ValueError(f"quote matched {len(confirmed) or len(hits)} passages for {row.get('short_id')}")


def remap_qrels(document: dict[str, Any], collection: str, passages: list[dict[str, Any]]) -> dict[str, Any]:
    remapped = deepcopy(document)
    remapped["index_collection"] = collection
    remapped["source_qrels_version"] = document.get("version")
    remapped["source_index_collection"] = document.get("index_collection")
    remapped["remap"] = {
        "method": "unique_quote_book_paragraph",
        "collection": collection,
        "passage_count": 0,
        "unchanged_ids": 0,
        "rewritten_ids": 0,
    }
    unchanged = rewritten = 0
    for dataset in remapped.get("datasets", {}).values():
        for item in dataset.values():
            for row in item.get("passages") or []:
                match = match_passage(row, passages)
                new_id = match["id"]
                if new_id == row.get("id"):
                    unchanged += 1
                else:
                    rewritten += 1
                row["id"] = new_id
                row["short_id"] = new_id[:8]
    remapped["remap"]["passage_count"] = unchanged + rewritten
    remapped["remap"]["unchanged_ids"] = unchanged
    remapped["remap"]["rewritten_ids"] = rewritten
    return remapped


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--qrels", type=Path, default=corpus_config().root / "retrieval-qrels.json")
    parser.add_argument("--collection", required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--qdrant-url", default=os.getenv("QDRANT_URL", "http://127.0.0.1:6334"))
    args = parser.parse_args()
    document = json.loads(args.qrels.read_text(encoding="utf-8"))
    passages = load_collection_passages(args.collection, qdrant_url=args.qdrant_url)
    remapped = remap_qrels(document, args.collection, passages)
    args.output.write_text(json.dumps(remapped, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(json.dumps({
        "output": str(args.output),
        "collection": args.collection,
        **remapped["remap"],
    }, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
