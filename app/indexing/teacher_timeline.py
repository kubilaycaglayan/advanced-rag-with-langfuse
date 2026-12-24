"""Corpus-agnostic chronological timeline extractor using the frozen teacher KV prefix."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
from typing import Any

from app.entity_cards.contract import VALIDATION_VERSION
from app.entity_cards.teacher_extract import (
    DEFAULT_LLAMA_SERVER_URL,
    DEFAULT_SLOT_FILENAME,
    DEFAULT_TEACHER_MODEL,
    LlamaServerClient,
    corpus_system_prefix,
    run_ledger_call,
    write_json,
    _require_str,
    _validate_quote,
)
from app.entity_cards.teacher_ground import ground_quote
from app.entity_cards.validation import IncompleteWindow, source_inventory
from app.experiments.full_corpus_baseline import extract_epub_text
from app.identity import canonical_json

QUOTE_MATCH_GATE = 0.90

TIMELINE_USER_PROMPT = """Extract a chronological event timeline using ONLY the provided corpus.
Return valid JSON matching this schema and nothing else:
{
  "events": [
    {
      "fact": "concise factual statement of what happened",
      "people": ["canonical person or group names"],
      "document": "document title",
      "chapter": "chapter or section title if known, else empty string",
      "order": 1,
      "quote": "exact 8-25 word verbatim quote from the corpus"
    }
  ]
}
Rules:
- List events in chronological order across ALL documents.
- Every event MUST include an exact 8-25 word verbatim quote that appears in the corpus.
- people MUST be names that appear in the quote or the surrounding passage.
- Do not infer or invent unsupported events; omit uncertain items.
- Keep wording corpus-agnostic and grounded in the provided documents.
"""


def timeline_user_prompt() -> str:
    return TIMELINE_USER_PROMPT


def list_corpus_documents(corpus_dir: Path) -> list[dict[str, str]]:
    documents = []
    for path in sorted(Path(corpus_dir).iterdir()):
        if not path.is_file():
            continue
        suffix = path.suffix.lower()
        if suffix == ".epub":
            title, text = extract_epub_text(path)
        elif suffix in {".txt", ".md"}:
            title = path.stem
            text = path.read_text(encoding="utf-8", errors="ignore").strip()
        else:
            continue
        if text:
            documents.append({"file": path.name, "title": title})
    if not documents:
        raise ValueError(f"no readable corpus documents found in {corpus_dir}")
    return documents


def validate_timeline_payload(payload: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(payload, dict):
        raise IncompleteWindow("timeline payload must be an object")
    events = payload.get("events")
    if not isinstance(events, list) or not events:
        raise IncompleteWindow("timeline events must be a non-empty array")
    cleaned = []
    for index, event in enumerate(events):
        if not isinstance(event, dict):
            raise IncompleteWindow(f"events[{index}] must be an object")
        people = event.get("people") or []
        if not isinstance(people, list) or any(not isinstance(name, str) for name in people):
            raise IncompleteWindow(f"events[{index}].people must be an array of strings")
        order = event.get("order", index + 1)
        if isinstance(order, bool) or not isinstance(order, (int, float)):
            raise IncompleteWindow(f"events[{index}].order must be a number")
        cleaned.append({
            "fact": _require_str(event.get("fact"), f"events[{index}].fact").strip(),
            "people": [name.strip() for name in people if name.strip()],
            "document": _require_str(event.get("document"), f"events[{index}].document").strip(),
            "chapter": _require_str(event.get("chapter"), f"events[{index}].chapter", allow_empty=True).strip(),
            "order": int(order),
            "quote": _validate_quote(event.get("quote"), f"events[{index}].quote", bounded=True),
        })
    cleaned.sort(key=lambda row: (row["order"], row["document"], row["fact"]))
    return {"events": cleaned}


def ground_timeline(events: list[dict[str, Any]], sources: dict[str, dict[str, Any]]) -> dict[str, Any]:
    inventory = source_inventory(sources.values() if isinstance(sources, dict) else sources)
    grounded = []
    matched = 0
    for index, event in enumerate(events):
        result = ground_quote(event["quote"], inventory, event.get("document"))
        row = {**event, **result, "index": index}
        if result["status"] == "matched":
            matched += 1
            row["members"] = [result["span"]["passage_id"]]
        else:
            row["members"] = []
        grounded.append(row)
    total = len(events)
    rate = (matched / total) if total else 0.0
    catalog = [
        {"fact": row["fact"], "people": row["people"], "members": row["members"]}
        for row in grounded
        if row["members"]
    ]
    return {
        "validation": VALIDATION_VERSION,
        "events": grounded,
        "catalog": catalog,
        "total_quotes": total,
        "matched_quotes": matched,
        "quote_match_rate": rate,
        "passed": rate >= QUOTE_MATCH_GATE and bool(catalog),
        "gate": QUOTE_MATCH_GATE,
    }


def run_timeline(
    *,
    corpus_dir: Path,
    ledger_path: Path,
    client,
    system_instruction: str | None = None,
) -> dict[str, Any]:
    system_prompt, summary = corpus_system_prefix(corpus_dir, system_instruction=system_instruction)
    row = run_ledger_call(
        ledger_path=ledger_path,
        target_key="timeline:corpus",
        system_prompt=system_prompt,
        user_prompt=timeline_user_prompt(),
        client=client,
        validator=validate_timeline_payload,
    )
    return {
        "system_prompt_sha256": summary["system_prompt_sha256"],
        "corpus": summary,
        "documents": list_corpus_documents(corpus_dir),
        "row": row,
        "events": row["payload"]["events"],
    }


def write_timeline_outputs(output_dir: Path, extracted: dict[str, Any], sources: dict[str, dict[str, Any]] | None = None) -> dict[str, Any]:
    output_dir.mkdir(parents=True, exist_ok=True)
    write_json(output_dir / "timeline-raw.json", extracted)
    report = None
    if sources is not None:
        report = ground_timeline(extracted["events"], sources)
        write_json(output_dir / "events.json", report["catalog"])
        write_json(output_dir / "timeline-gate.json", {
            "validation": report["validation"],
            "total_quotes": report["total_quotes"],
            "matched_quotes": report["matched_quotes"],
            "quote_match_rate": report["quote_match_rate"],
            "gate": report["gate"],
            "passed": report["passed"],
        })
        (output_dir / "timeline-grounded.json").write_text(canonical_json(report) + "\n", encoding="utf-8")
    return report or extracted


def cli(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Teacher chronological timeline extractor.")
    parser.add_argument("--corpus-dir", type=Path, required=True)
    parser.add_argument("--ledger-dir", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--passages", type=Path, help="Optional read-only passage inventory JSON")
    parser.add_argument("--llama-server-url", default=os.getenv("LLAMA_SERVER_URL", DEFAULT_LLAMA_SERVER_URL))
    parser.add_argument("--model", default=DEFAULT_TEACHER_MODEL)
    parser.add_argument("--think", default="default")
    parser.add_argument("--temperature", type=float, default=0)
    parser.add_argument("--id-slot", type=int, default=0)
    parser.add_argument("--slot-filename", default=DEFAULT_SLOT_FILENAME)
    parser.add_argument("--restore-slot", action="store_true")
    parser.add_argument("--confirm-inference", action="store_true")
    args = parser.parse_args(argv)
    if not args.confirm_inference:
        parser.error("live extraction requires --confirm-inference")
    client = LlamaServerClient(
        args.llama_server_url,
        model=args.model,
        temperature=args.temperature,
        think=args.think,
        id_slot=args.id_slot,
        slot_filename=args.slot_filename,
    )
    if args.restore_slot:
        client.restore_slot(args.slot_filename)
    args.ledger_dir.mkdir(parents=True, exist_ok=True)
    extracted = run_timeline(
        corpus_dir=args.corpus_dir,
        ledger_path=args.ledger_dir / "timeline.jsonl",
        client=client,
    )
    sources = None
    if args.passages:
        payload = json.loads(args.passages.read_text())
        passages = payload["passages"] if isinstance(payload, dict) and "passages" in payload else payload
        sources = source_inventory(passages)
    report = write_timeline_outputs(args.output_dir, extracted, sources)
    print(json.dumps({
        "events": len(extracted["events"]),
        "system_prompt_sha256": extracted["system_prompt_sha256"],
        "quote_match_rate": None if sources is None else report["quote_match_rate"],
        "passed": None if sources is None else report["passed"],
    }))
    return 0


if __name__ == "__main__":
    raise SystemExit(cli())
