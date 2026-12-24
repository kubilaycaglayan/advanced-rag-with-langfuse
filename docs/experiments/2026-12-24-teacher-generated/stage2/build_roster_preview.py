"""Package Stage 2 Pass 1 roster output into a preview entity-claims-v2 artifact for immediate visualizer review."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[4]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.corpus_config import corpus_data_dir, corpus_id
from app.entity_cards.contract import digest
from app.entity_cards.teacher_ground import build_roster_preview_artifact, load_pass1_roster, load_readonly_passages
from app.identity import canonical_json

CONFIG = Path(__file__).with_name("config.json")


def _corpus_checksum(books_dir: Path) -> str:
    entries = [
        {"path": path.name, "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}
        for path in sorted(books_dir.glob("*.epub"))
    ]
    return digest(entries) if entries else digest({"books_dir": str(books_dir)})


def main(argv=None) -> int:
    config = json.loads(CONFIG.read_text(encoding="utf-8"))
    default_ledger = ROOT / config["ledger_dir"]
    parser = argparse.ArgumentParser(description="Build an immutable Pass 1 roster preview artifact for the Index Visualizer.")
    parser.add_argument("--roster", type=Path, help="Path to roster.json or pass1.jsonl (defaults to stage2/run/roster.json or pass1.jsonl)")
    parser.add_argument("--root", type=Path, default=corpus_data_dir(), help="Corpus data root containing entity-card-artifacts/")
    parser.add_argument("--collection", help="Read-only passage collection name (auto-detected from pipeline if omitted)")
    parser.add_argument("--books-dir", type=Path, help="Optional source documents directory for corpus checksum")
    parser.add_argument("--corpus-checksum", help="Optional explicit corpus checksum")
    parser.add_argument("--pipeline", default="v2.34", help="Pipeline used only to read active collection name when --collection is omitted")
    args = parser.parse_args(argv)

    roster_path = args.roster
    if roster_path is None:
        roster_json = default_ledger / "roster.json"
        roster_path = roster_json if roster_json.is_file() else (default_ledger / "pass1.jsonl")
    if not roster_path.is_file():
        parser.error(f"roster file not found: {roster_path}")

    roster = load_pass1_roster(roster_path)
    collection = args.collection
    corpus_checksum = args.corpus_checksum
    corpus = corpus_id()
    if not collection:
        inventory = load_readonly_passages(args.pipeline)
        collection = inventory["collection"]
        corpus = inventory.get("corpus") or corpus
        corpus_checksum = corpus_checksum or inventory["corpus_checksum"]
    elif not corpus_checksum:
        corpus_checksum = _corpus_checksum(args.books_dir) if args.books_dir else digest({"collection": collection})

    built = build_roster_preview_artifact(
        roster=roster,
        root=args.root,
        collection=collection,
        corpus=corpus,
        corpus_checksum=corpus_checksum,
        model={"provider": "llama-server", "name": config["model"]},
    )
    artifact_id = built["manifest"]["artifact_id"]
    print(canonical_json({
        "artifact_id": artifact_id,
        "entities": len(built["projection"]["cards"]),
        "aliases": len(built["data"]["names"]),
        "collection": collection,
        "reused": built["reused"],
        "visualizer_flag": f"--teacher-entity-index {artifact_id}",
    }))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
