"""Corpus-agnostic chronological timeline extractor using the frozen teacher KV prefix."""
from __future__ import annotations

import argparse
import json
import os
import re
import unicodedata
from pathlib import Path
from typing import Any

from app.entity_cards.contract import VALIDATION_VERSION
from app.entity_cards.teacher_extract import (
    DEFAULT_LLAMA_SERVER_URL,
    DEFAULT_SLOT_FILENAME,
    DEFAULT_TEACHER_MODEL,
    QUOTE_WORD_MAX,
    QUOTE_WORD_MIN,
    LlamaServerClient,
    _quote_in_bounds,
    _require_str,
    corpus_system_prefix,
    extract_json_text,
    run_ledger_call,
    write_json,
)
from app.entity_cards.teacher_ground import (
    _document_title,
    _ground_quote_items,
    _norm_title,
    load_passages_file,
    prepare_inventory,
)
from app.entity_cards.validation import IncompleteWindow, parse_response, source_inventory
from app.experiments.full_corpus_baseline import extract_epub_text
from app.identity import canonical_json

QUOTE_MATCH_GATE = 0.90
TIMELINE_MAX_ATTEMPTS = 4
DOCUMENT_EVENT_MIN = 20
DOCUMENT_EVENT_MAX = 35
QUOTE_WORD_TARGET_MIN = 8
QUOTE_WORD_TARGET_MAX = 25
LIVE_STREAM_NAME = "timeline-live-stream.txt"
_PUNCT_RE = re.compile(r"[^\w\s]+", re.UNICODE)

TIMELINE_USER_PROMPT = """Extract chronological plot events using ONLY the provided corpus.
Return valid JSON matching this schema and nothing else:
{{
  "events": [
    {{
      "fact": "concise factual statement of what happened",
      "people": ["canonical person or group names"],
      "document": "document title",
      "chapter": "chapter or section title if known, else empty string",
      "order": 1,
      "quote": "exact verbatim quote copied word-for-word from the corpus"
    }}
  ]
}}
Rules:
- Cover only the requested target document. Stop when that document ends. Do not include events from later documents even if they continue the same plot.
- Return between {event_min} and {event_max} of the most important plot-driving chronological events that occur in that document.
- List events in chronological order within the document, with sequential order starting at 1.
- Every event MUST include an exact verbatim quote copied word-for-word from the target document. Target {quote_target_min}-{quote_target_max} words; {quote_min}-{quote_max} words is allowed. Do not paraphrase and do not quote another document.
- Copy quotes exactly as written, including original wording and punctuation. Do not rewrite a quote into a summary sentence.
- Escape quotation marks inside JSON strings.
- people MUST be names that appear in the quote or the surrounding passage. Deduplicate names.
- Do not infer or invent unsupported events; omit uncertain items.
- Keep wording corpus-agnostic and grounded in the provided documents.
- Return a JSON object with an events array, not a bare array.
"""

TIMELINE_RETRY_INSTRUCTION = (
    "Keep only events that occur in the requested target document. "
    "Do not continue into later documents. "
    "Every quote must be copied verbatim from that document; replace any quote that was not found there. "
    "Escape quotation marks inside JSON strings and return a JSON object with an events array."
)


def timeline_user_prompt(document_title: str | None = None) -> str:
    prompt = TIMELINE_USER_PROMPT.format(
        event_min=DOCUMENT_EVENT_MIN,
        event_max=DOCUMENT_EVENT_MAX,
        quote_target_min=QUOTE_WORD_TARGET_MIN,
        quote_target_max=QUOTE_WORD_TARGET_MAX,
        quote_min=QUOTE_WORD_MIN,
        quote_max=QUOTE_WORD_MAX,
    )
    if document_title:
        prompt += f"\nTarget document: {document_title}\n"
    return prompt


def timeline_target_key(document_title: str) -> str:
    return f"timeline:document:{document_title}"


def parse_timeline_json(content: str) -> dict[str, Any]:
    payload = parse_response(extract_json_text(content))
    if isinstance(payload, list):
        return {"events": payload}
    if not isinstance(payload, dict):
        raise IncompleteWindow("timeline response must be a JSON object or event array")
    return payload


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


def normalize_event_text(value: str | None) -> str:
    folded = unicodedata.normalize("NFKC", str(value or "")).casefold()
    folded = _PUNCT_RE.sub(" ", folded)
    return " ".join(folded.split())


def dedupe_people(people: list[str] | None) -> list[str]:
    cleaned = []
    seen: set[str] = set()
    for name in people or []:
        text = str(name).strip()
        key = normalize_event_text(text)
        if not text or not key or key in seen:
            continue
        seen.add(key)
        cleaned.append(text)
    return cleaned


def _optional_event_quote(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    text = value.strip()
    if not text or not _quote_in_bounds(text):
        return None
    return text


def validate_timeline_payload(
    payload: dict[str, Any],
    document_title: str | None = None,
) -> dict[str, Any]:
    if not isinstance(payload, dict):
        raise IncompleteWindow("timeline payload must be an object")
    events = payload.get("events")
    if not isinstance(events, list) or not events:
        raise IncompleteWindow("timeline events must be a non-empty array")
    cleaned = []
    for index, event in enumerate(events):
        if not isinstance(event, dict):
            continue
        fact = event.get("fact")
        if not isinstance(fact, str) or not fact.strip():
            continue
        quote = _optional_event_quote(event.get("quote"))
        if quote is None:
            continue
        people = event.get("people") or []
        if not isinstance(people, list) or any(not isinstance(name, str) for name in people):
            raise IncompleteWindow(f"events[{index}].people must be an array of strings")
        order = event.get("order", index + 1)
        if isinstance(order, bool) or not isinstance(order, (int, float)):
            raise IncompleteWindow(f"events[{index}].order must be a number")
        document = document_title
        if document is None:
            document = _require_str(event.get("document"), f"events[{index}].document").strip()
        chapter = event.get("chapter")
        if chapter is None:
            chapter = ""
        elif not isinstance(chapter, str):
            raise IncompleteWindow(f"events[{index}].chapter must be a string")
        cleaned.append({
            "fact": fact.strip(),
            "people": dedupe_people(people),
            "document": document,
            "chapter": chapter.strip(),
            "order": int(order),
            "quote": quote,
        })
    if not cleaned:
        raise IncompleteWindow("timeline events were empty after dropping invalid quotes")
    cleaned.sort(key=lambda row: (row["order"], row["document"], row["fact"]))
    return {"events": deduplicate_events(cleaned)}


def _event_keys(event: dict[str, Any]) -> set[str]:
    keys = set()
    fact_key = normalize_event_text(event.get("fact"))
    quote_key = normalize_event_text(event.get("quote"))
    if fact_key:
        keys.add(f"fact:{fact_key}")
    if quote_key:
        keys.add(f"quote:{quote_key}")
    span = event.get("span") if isinstance(event.get("span"), dict) else None
    if span:
        passage_id = span.get("passage_id")
        start = span.get("start")
        end = span.get("end")
        grounded_quote = normalize_event_text(span.get("quote"))
        if passage_id is not None and start is not None and end is not None:
            keys.add(f"span:{passage_id}:{start}:{end}")
        if passage_id is not None and grounded_quote:
            keys.add(f"grounded:{passage_id}:{grounded_quote}")
    members = event.get("members") or []
    quote = normalize_event_text(event.get("quote"))
    if members and quote:
        keys.add(f"member-quote:{members[0]}:{quote}")
    return keys


def deduplicate_events(events: list[dict[str, Any]]) -> list[dict[str, Any]]:
    kept: list[dict[str, Any]] = []
    index_by_key: dict[str, int] = {}
    for event in events:
        keys = _event_keys(event)
        match_index = next((index_by_key[key] for key in keys if key in index_by_key), None)
        if match_index is None:
            kept.append({**event, "people": dedupe_people(event.get("people") or [])})
            match_index = len(kept) - 1
        else:
            existing = kept[match_index]
            existing["people"] = dedupe_people(list(existing.get("people") or []) + list(event.get("people") or []))
        for key in _event_keys(kept[match_index]):
            index_by_key[key] = match_index
    return kept


def merge_document_events(
    document_events: list[tuple[str, list[dict[str, Any]]]],
) -> tuple[list[dict[str, Any]], int]:
    merged: list[dict[str, Any]] = []
    for document_index, (title, events) in enumerate(document_events):
        ordered = sorted(events, key=lambda row: (int(row.get("order") or 0), row.get("fact") or ""))
        for event in ordered:
            merged.append({
                **event,
                "document": title,
                "document_index": document_index,
            })
    before = len(merged)
    deduped = deduplicate_events(merged)
    for index, event in enumerate(deduped, start=1):
        event["order"] = index
    return deduped, before - len(deduped)


def ground_timeline(
    events: list[dict[str, Any]],
    sources: dict[str, dict[str, Any]],
    *,
    workers: int | None = None,
) -> dict[str, Any]:
    inventory = prepare_inventory(source_inventory(sources.values() if isinstance(sources, dict) else sources))
    items = [
        {
            "index": index,
            "quote": event["quote"],
            "document": event.get("document"),
            "event": event,
        }
        for index, event in enumerate(events)
    ]
    results = _ground_quote_items(items, inventory, workers=workers)
    grounded = []
    matched = 0
    for item in results:
        event = item["event"]
        result = {key: value for key, value in item.items() if key not in {"event", "index", "quote", "document"}}
        row = {**event, **result, "index": item["index"]}
        if result.get("status") == "matched":
            span_doc = _document_title(inventory[result["span"]["passage_id"]])
            wanted = event.get("document")
            if wanted and _norm_title(span_doc) != _norm_title(wanted):
                result = {
                    "status": "mismatched",
                    "error": "quotation document mismatch",
                    "quote": event["quote"],
                    "document": wanted,
                    "candidates": result.get("candidates") or [],
                }
                row = {**event, **result, "index": item["index"]}
                row["members"] = []
            else:
                matched += 1
                row["members"] = [result["span"]["passage_id"]]
        else:
            row["members"] = []
        grounded.append(row)
    grounded.sort(key=lambda row: row["index"])
    before = len(grounded)
    grounded = deduplicate_events(grounded)
    dropped = before - len(grounded)
    matched = sum(1 for row in grounded if row.get("status") == "matched")
    total = len(grounded)
    rate = (matched / total) if total else 0.0
    catalog = [
        {"fact": row["fact"], "people": dedupe_people(row.get("people") or []), "members": row["members"]}
        for row in grounded
        if row.get("members")
    ]
    public_events = []
    for row in grounded:
        public_events.append({key: value for key, value in row.items() if not str(key).startswith("_")})
    return {
        "validation": VALIDATION_VERSION,
        "events": public_events,
        "catalog": catalog,
        "total_quotes": total,
        "matched_quotes": matched,
        "quote_match_rate": rate,
        "passed": rate >= QUOTE_MATCH_GATE and bool(catalog),
        "gate": QUOTE_MATCH_GATE,
        "dedup_dropped": dropped,
    }


def run_timeline(
    *,
    corpus_dir: Path,
    ledger_path: Path,
    client,
    system_instruction: str | None = None,
    max_attempts: int = TIMELINE_MAX_ATTEMPTS,
    live_path: Path | None = None,
    raw_dir: Path | None = None,
    sources: dict[str, dict[str, Any]] | None = None,
) -> dict[str, Any]:
    system_prompt, summary = corpus_system_prefix(corpus_dir, system_instruction=system_instruction)
    documents = list_corpus_documents(corpus_dir)
    resolved_live_path = Path(live_path) if live_path is not None else Path(ledger_path).parent / LIVE_STREAM_NAME
    resolved_raw_dir = Path(raw_dir) if raw_dir is not None else Path(ledger_path).parent / "raw"
    rows = []
    document_events = []

    def _validate_document(payload: dict[str, Any], title: str) -> dict[str, Any]:
        cleaned = validate_timeline_payload(payload, title)
        if sources is not None:
            report = ground_timeline(cleaned["events"], sources)
            if report["quote_match_rate"] < QUOTE_MATCH_GATE:
                misses = [
                    row["quote"]
                    for row in report["events"]
                    if row.get("status") != "matched"
                ][:3]
                raise IncompleteWindow(
                    "timeline quotes must be verbatim spans from the target document; "
                    f"quote_match_rate={report['quote_match_rate']:.3f}; misses={misses}"
                )
        return cleaned

    for document in documents:
        title = document["title"]
        row = run_ledger_call(
            ledger_path=ledger_path,
            target_key=timeline_target_key(title),
            system_prompt=system_prompt,
            user_prompt=timeline_user_prompt(title),
            client=client,
            validator=lambda payload, title=title: _validate_document(payload, title),
            max_attempts=max_attempts,
            raw_dir=resolved_raw_dir,
            live_path=resolved_live_path,
            parser=parse_timeline_json,
            retry_context={"instruction": TIMELINE_RETRY_INSTRUCTION},
        )
        rows.append(row)
        document_events.append((title, row["payload"]["events"]))
    events, dedup_dropped = merge_document_events(document_events)
    return {
        "system_prompt_sha256": summary["system_prompt_sha256"],
        "corpus": summary,
        "documents": documents,
        "rows": rows,
        "events": events,
        "dedup_dropped": dedup_dropped,
        "live_path": str(resolved_live_path),
        "raw_dir": str(resolved_raw_dir),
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
            "dedup_dropped": int(extracted.get("dedup_dropped") or 0) + int(report.get("dedup_dropped") or 0),
        })
        (output_dir / "timeline-grounded.json").write_text(canonical_json(report) + "\n", encoding="utf-8")
    return report or extracted


def cli(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Teacher chronological timeline extractor.")
    parser.add_argument("--corpus-dir", type=Path, required=True)
    parser.add_argument("--ledger-dir", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--passages", type=Path, required=True, help="Read-only passage inventory JSON")
    parser.add_argument("--llama-server-url", default=os.getenv("LLAMA_SERVER_URL", DEFAULT_LLAMA_SERVER_URL))
    parser.add_argument("--model", default=DEFAULT_TEACHER_MODEL)
    parser.add_argument("--think", default="off")
    parser.add_argument("--temperature", type=float, default=0)
    parser.add_argument("--id-slot", type=int, default=0)
    parser.add_argument("--timeout", type=int, default=None, help="Read timeout in seconds (0 or omitted = unlimited)")
    parser.add_argument("--slot-filename", default=DEFAULT_SLOT_FILENAME)
    parser.add_argument("--max-tokens", type=int, default=None)
    parser.add_argument("--repeat-penalty", type=float, default=None)
    parser.add_argument(
        "--stream",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="Stream SSE tokens from llama-server to timeline-live-stream.txt (use --no-stream to disable)",
    )
    parser.add_argument("--restore-slot", action="store_true")
    parser.add_argument("--max-attempts", type=int, default=TIMELINE_MAX_ATTEMPTS)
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
        timeout=args.timeout,
        slot_filename=args.slot_filename,
        stream=args.stream,
        stream_log_path=args.ledger_dir / LIVE_STREAM_NAME,
        max_tokens=args.max_tokens,
        repeat_penalty=args.repeat_penalty,
    )
    if args.restore_slot:
        client.restore_slot(args.slot_filename)
    args.ledger_dir.mkdir(parents=True, exist_ok=True)
    inventory = load_passages_file(args.passages)
    extracted = run_timeline(
        corpus_dir=args.corpus_dir,
        ledger_path=args.ledger_dir / "timeline.jsonl",
        client=client,
        max_attempts=args.max_attempts,
        live_path=args.ledger_dir / LIVE_STREAM_NAME,
        raw_dir=args.ledger_dir / "raw",
        sources=inventory["sources"],
    )
    report = write_timeline_outputs(args.output_dir, extracted, inventory["sources"])
    print(json.dumps({
        "events": len(extracted["events"]),
        "documents": len(extracted["documents"]),
        "system_prompt_sha256": extracted["system_prompt_sha256"],
        "quote_match_rate": report["quote_match_rate"],
        "passed": report["passed"],
        "dedup_dropped": int(extracted.get("dedup_dropped") or 0) + int(report.get("dedup_dropped") or 0),
    }))
    return 0


if __name__ == "__main__":
    raise SystemExit(cli())
