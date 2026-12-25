"""Corpus-agnostic chronological timeline extractor using the frozen teacher KV prefix."""
from __future__ import annotations

import argparse
import json
import os
import re
import unicodedata
from pathlib import Path
from typing import Any

from app.entity_cards.build import append, read_rows
from app.entity_cards.contract import VALIDATION_VERSION
from app.entity_cards.teacher_extract import (
    DEFAULT_LLAMA_SERVER_URL,
    DEFAULT_SLOT_FILENAME,
    DEFAULT_TEACHER_MODEL,
    QUOTE_WORD_MAX,
    QUOTE_WORD_MIN,
    LlamaServerClient,
    _accepts_kwarg,
    _quote_in_bounds,
    _require_str,
    completed_ledger_rows,
    corpus_system_prefix,
    extract_json_text,
    frozen_prefix_think_compatible,
    ledger_key,
    load_corpus_document_texts,
    message_content,
    message_reasoning_content,
    per_document_mode_enabled,
    prefix_sha256,
    resolve_document_selection,
    safe_target_filename,
    sha256_text,
    single_document_system_prefix,
    teacher_messages,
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
DOCUMENT_EVENT_TARGET_MAX = 35
DOCUMENT_EVENT_MAX = 45
QUOTE_WORD_TARGET_MIN = 8
QUOTE_WORD_TARGET_MAX = 25
EXCERPT_WORD_COUNT = 20
LIVE_STREAM_NAME = "timeline-live-stream.txt"
DOCUMENT_MISMATCH = "quotation document mismatch"
QUOTE_MISMATCH = "quotation mismatch"
EVENT_FIELDS = ("fact", "people", "document", "chapter", "order", "quote")
_PUNCT_RE = re.compile(r"[^\w\s]+", re.UNICODE)
WATCHED_SCRIPT_RANGES = {
    "cjk": (
        (0x3400, 0x4DBF),
        (0x4E00, 0x9FFF),
        (0xF900, 0xFAFF),
        (0x20000, 0x2A6DF),
        (0x2A700, 0x2B73F),
        (0x2B740, 0x2B81F),
        (0x2B820, 0x2CEAF),
    ),
    "cyrillic": ((0x0400, 0x04FF), (0x0500, 0x052F), (0x2DE0, 0x2DFF), (0xA640, 0xA69F)),
    "arabic": ((0x0600, 0x06FF), (0x0750, 0x077F), (0x08A0, 0x08FF), (0xFB50, 0xFDFF), (0xFE70, 0xFEFF)),
    "hangul": ((0x1100, 0x11FF), (0x3130, 0x318F), (0xAC00, 0xD7AF)),
    "devanagari": ((0x0900, 0x097F), (0xA8E0, 0xA8FF)),
}


_WATCHED_SCRIPT_REGEXES = {
    name: re.compile("[" + "".join(f"{chr(start)}-{chr(end)}" for start, end in ranges) + "]")
    for name, ranges in WATCHED_SCRIPT_RANGES.items()
}
_ANY_WATCHED_SCRIPT_RE = re.compile(
    "[" + "".join(
        f"{chr(start)}-{chr(end)}"
        for ranges in WATCHED_SCRIPT_RANGES.values()
        for start, end in ranges
    ) + "]"
)


def _char_watched_script(character: str) -> str | None:
    code = ord(character)
    for name, ranges in WATCHED_SCRIPT_RANGES.items():
        if any(start <= code <= end for start, end in ranges):
            return name
    return None


def scripts_in_text(text: str | None) -> set[str]:
    raw = str(text or "")
    if not raw:
        return set()
    return {name for name, pattern in _WATCHED_SCRIPT_REGEXES.items() if pattern.search(raw)}


def stray_script_characters(
    extracted: str | None,
    source_text: str | None,
    *,
    allowed_scripts: set[str] | None = None,
) -> list[str]:
    """Return unexpected watched-script characters absent from the source text."""
    raw = str(extracted or "")
    if not raw:
        return []
    allowed = scripts_in_text(source_text) if allowed_scripts is None else allowed_scripts
    stray: list[str] = []
    seen: set[str] = set()
    for match in _ANY_WATCHED_SCRIPT_RE.finditer(raw):
        character = match.group(0)
        script = _char_watched_script(character)
        if script and script not in allowed and character not in seen:
            seen.add(character)
            stray.append(character)
    return stray


def collect_payload_strings(value: Any) -> list[str]:
    found: list[str] = []
    if isinstance(value, str):
        found.append(value)
    elif isinstance(value, dict):
        for item in value.values():
            found.extend(collect_payload_strings(item))
    elif isinstance(value, list):
        for item in value:
            found.extend(collect_payload_strings(item))
    return found


def assert_no_stray_scripts(extracted: Any, source_text: str | None, *, field: str = "text") -> None:
    if source_text is None:
        return
    allowed = scripts_in_text(source_text)
    stray: list[str] = []
    seen: set[str] = set()
    for chunk in collect_payload_strings(extracted):
        for character in stray_script_characters(chunk, None, allowed_scripts=allowed):
            if character not in seen:
                seen.add(character)
                stray.append(character)
    if stray:
        raise IncompleteWindow(
            f"{field} contains unexpected non-source-script characters: {''.join(stray[:8])}"
        )


def document_source_texts(corpus_dir: Path) -> dict[str, str]:
    return {row["title"]: row["text"] for row in load_corpus_document_texts(corpus_dir)}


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
- Extract ONLY events that occur strictly inside the target document delimiters === DOCUMENT: {title} === and === END DOCUMENT: {title} ===. Ignore text before the opening delimiter and after the closing delimiter.
- Return between {event_min} and {event_max} of the most important plot-driving chronological events that occur in that document.
- List events in chronological order within the document, with sequential order starting at 1.
- Every event MUST include an exact verbatim quote copied word-for-word from the target document. Target {quote_target_min}-{quote_target_max} words; {quote_min}-{quote_max} words is allowed. Do not paraphrase and do not quote another document.
- Copy quotes exactly as written, including original wording and punctuation. Do not rewrite a quote into a summary sentence.
- Escape quotation marks inside JSON strings.
- people MUST be names that appear in the quote or the surrounding passage. Deduplicate names.
- Do not infer or invent unsupported events; omit uncertain items.
- FACTUAL PRECISION: Never literalize similes or figurative comparisons ("could have been X" or "like X" is NOT literal X). Verify exact kinship, roles, and gender/pronouns from the text. Preserve exact subject/object directionality and causal agency (distinguish suicide, accident, and homicide; keep distinct actors separate). Attribute actions taken under a borrowed identity/alias to the real actor. Preserve exact numbers, dates, ages, and time units.
- Keep wording corpus-agnostic and grounded in the provided documents.
- Return a JSON object with an events array, not a bare array.
"""

TIMELINE_RETRY_INSTRUCTION = (
    "Keep only events that occur strictly inside the requested target document delimiters. "
    "Do not continue into later documents or include events from neighboring documents. "
    "Every quote must be copied verbatim from that document; replace any quote that was not found there. "
    "Escape quotation marks inside JSON strings and return a JSON object with an events array."
)

TIMELINE_REPAIR_PROMPT = """Repair only the failed chronological events for the target document.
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
- Extract ONLY events that occur strictly inside:
=== DOCUMENT: {title} ===
Opening excerpt: {opening}
Closing excerpt: {closing}
=== END DOCUMENT: {title} ===
- Repair or replace ONLY the failed events listed below. Do not repeat already verified events.
- If the reason is quotation document mismatch, omit that cross-document event. Replace it with a real in-document event when needed to keep between {event_min} and {event_max} events after merging with the {kept_count} already verified in-document events.
- If the reason is quotation mismatch, keep the in-document event and replace the quote with an exact word-for-word verbatim quote copied from inside the target document.
- Every quote MUST be copied exactly as written from the target document. Do not paraphrase and do not quote another document.
- people MUST be names that appear in the quote or the surrounding passage. Deduplicate names.
- Escape quotation marks inside JSON strings.
- Return a JSON object with an events array of the repaired or replacement events only.

Target document: {title}
Failed events:
{failed_events}
"""


def excerpt_words(text: str, *, closing: bool = False, count: int = EXCERPT_WORD_COUNT) -> str:
    words = " ".join(str(text or "").split()).split()
    if not words:
        return ""
    chosen = words[-count:] if closing else words[:count]
    return " ".join(chosen)


def document_boundary_block(
    document_title: str,
    *,
    opening_excerpt: str | None = None,
    closing_excerpt: str | None = None,
) -> str:
    opening = str(opening_excerpt or "").strip()
    closing = str(closing_excerpt or "").strip()
    lines = [
        f"Target document: {document_title}",
        "Extract ONLY events that occur strictly inside this document boundary:",
        f"=== DOCUMENT: {document_title} ===",
    ]
    if opening:
        lines.append(f"Opening excerpt: {opening}")
    if closing:
        lines.append(f"Closing excerpt: {closing}")
    lines.append(f"=== END DOCUMENT: {document_title} ===")
    lines.append(
        "Do not include events from text before the opening delimiter or after the closing delimiter."
    )
    return "\n".join(lines) + "\n"


def timeline_user_prompt(
    document_title: str | None = None,
    *,
    opening_excerpt: str | None = None,
    closing_excerpt: str | None = None,
) -> str:
    prompt = TIMELINE_USER_PROMPT.format(
        event_min=DOCUMENT_EVENT_MIN,
        event_max=DOCUMENT_EVENT_TARGET_MAX,
        quote_target_min=QUOTE_WORD_TARGET_MIN,
        quote_target_max=QUOTE_WORD_TARGET_MAX,
        quote_min=QUOTE_WORD_MIN,
        quote_max=QUOTE_WORD_MAX,
        title=document_title or "the requested target document",
    )
    if document_title:
        prompt += "\n" + document_boundary_block(
            document_title,
            opening_excerpt=opening_excerpt,
            closing_excerpt=closing_excerpt,
        )
    return prompt


def timeline_repair_prompt(
    document_title: str,
    failed_events: list[dict[str, Any]],
    *,
    kept_count: int,
    opening_excerpt: str | None = None,
    closing_excerpt: str | None = None,
) -> str:
    lines = []
    for event in failed_events:
        reason = event.get("reason") or QUOTE_MISMATCH
        lines.append(
            "- order={order}; reason={reason}; fact={fact}; quote={quote}".format(
                order=event.get("order"),
                reason=reason,
                fact=event.get("fact") or "",
                quote=event.get("quote") or "",
            )
        )
    return TIMELINE_REPAIR_PROMPT.format(
        title=document_title,
        opening=str(opening_excerpt or "").strip() or "(opening excerpt unavailable)",
        closing=str(closing_excerpt or "").strip() or "(closing excerpt unavailable)",
        event_min=DOCUMENT_EVENT_MIN,
        event_max=DOCUMENT_EVENT_TARGET_MAX,
        kept_count=kept_count,
        failed_events="\n".join(lines) if lines else "- none",
    )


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
            documents.append({
                "file": path.name,
                "title": title,
                "opening_excerpt": excerpt_words(text),
                "closing_excerpt": excerpt_words(text, closing=True),
            })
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
    source_text: str | None = None,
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
    cleaned_payload = {"events": deduplicate_events(cleaned)}
    assert_no_stray_scripts(cleaned_payload, source_text, field="timeline")
    return cleaned_payload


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


def public_event(event: dict[str, Any], document_title: str | None = None) -> dict[str, Any]:
    row = {field: event.get(field) for field in EVENT_FIELDS}
    if document_title:
        row["document"] = document_title
    row["people"] = dedupe_people(row.get("people") or [])
    row["chapter"] = str(row.get("chapter") or "").strip()
    row["fact"] = str(row.get("fact") or "").strip()
    row["quote"] = str(row.get("quote") or "").strip()
    row["order"] = int(row.get("order") or 0)
    return row


def failed_grounding_events(report: dict[str, Any]) -> list[dict[str, Any]]:
    failed = []
    for row in report.get("events") or []:
        if row.get("status") == "matched":
            continue
        reason = DOCUMENT_MISMATCH if row.get("error") == DOCUMENT_MISMATCH else QUOTE_MISMATCH
        failed.append({
            **public_event(row),
            "reason": reason,
        })
    return failed


def verified_grounding_events(report: dict[str, Any], document_title: str) -> list[dict[str, Any]]:
    return [
        public_event(row, document_title)
        for row in report.get("events") or []
        if row.get("status") == "matched"
    ]


def repairable_timeline(cleaned: dict[str, Any], report: dict[str, Any]) -> bool:
    total = int(report.get("total_quotes") or 0)
    matched = int(report.get("matched_quotes") or 0)
    event_count = len(cleaned.get("events") or [])
    if not (DOCUMENT_EVENT_MIN <= event_count <= DOCUMENT_EVENT_MAX):
        return False
    if float(report.get("quote_match_rate") or 0.0) >= QUOTE_MATCH_GATE:
        return False
    return total > 0 and matched * 2 >= total


def merge_repaired_events(
    kept_events: list[dict[str, Any]],
    repaired_events: list[dict[str, Any]],
    document_title: str,
) -> list[dict[str, Any]]:
    combined = [
        public_event(event, document_title)
        for event in list(kept_events) + list(repaired_events)
    ]
    combined.sort(key=lambda row: (int(row.get("order") or 0), row.get("fact") or ""))
    merged = deduplicate_events(combined)
    merged.sort(key=lambda row: (int(row.get("order") or 0), row.get("fact") or ""))
    for index, event in enumerate(merged, start=1):
        event["order"] = index
        event["document"] = document_title
        event["people"] = dedupe_people(event.get("people") or [])
    return merged


def honest_quote_match_rate(report: dict[str, Any]) -> float:
    total = int(report.get("total_quotes") or 0)
    matched = int(report.get("matched_quotes") or 0)
    return (matched / total) if total else 0.0


def _call_teacher(client, messages: list[dict[str, str]], live_path: Path) -> dict[str, Any]:
    if not messages or messages[0].get("role") != "system":
        raise RuntimeError("system prefix mutated")
    complete = client.complete
    if _accepts_kwarg(complete, "live_path"):
        return complete(messages, live_path=live_path)
    return complete(messages)


def _write_raw_reply(raw_dir: Path, target_key: str, attempt: int, content: str, reasoning: str = "") -> Path:
    raw_dir.mkdir(parents=True, exist_ok=True)
    raw_file = raw_dir / f"{safe_target_filename(target_key)}-attempt{attempt}.txt"
    raw_file.write_text(content, encoding="utf-8")
    if reasoning:
        reasoning_file = raw_dir / f"{safe_target_filename(target_key)}-attempt{attempt}.reasoning.txt"
        reasoning_file.write_text(reasoning, encoding="utf-8")
    return raw_file


def _append_live_header(live_path: Path, header: str) -> None:
    live_path.parent.mkdir(parents=True, exist_ok=True)
    with live_path.open("a", encoding="utf-8") as fh:
        fh.write(f"=== {header} ===\n")
        fh.flush()


def _ground_document_events(
    events: list[dict[str, Any]],
    sources: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    report = ground_timeline(events, sources)
    report["quote_match_rate"] = honest_quote_match_rate(report)
    report["passed"] = report["quote_match_rate"] >= QUOTE_MATCH_GATE and bool(report.get("catalog"))
    return report


def _gate_error(report: dict[str, Any]) -> str:
    misses = [
        row["quote"]
        for row in report.get("events") or []
        if row.get("status") != "matched"
    ][:3]
    return (
        "timeline quotes must be verbatim spans from the target document; "
        f"quote_match_rate={report['quote_match_rate']:.3f}; misses={misses}"
    )


def run_document_timeline(
    *,
    document: dict[str, str],
    ledger_path: Path,
    system_prompt: str,
    client,
    max_attempts: int,
    live_path: Path,
    raw_dir: Path,
    sources: dict[str, dict[str, Any]] | None = None,
    source_text: str | None = None,
) -> dict[str, Any]:
    title = document["title"]
    target_key = timeline_target_key(title)
    user_prompt = timeline_user_prompt(
        title,
        opening_excerpt=document.get("opening_excerpt"),
        closing_excerpt=document.get("closing_excerpt"),
    )
    prompt_digest = sha256_text(user_prompt)
    key = ledger_key(target_key, prompt_digest)
    done = completed_ledger_rows(ledger_path)
    if key in done:
        return done[key]
    last_error = None
    prior = [row for row in read_rows(ledger_path) if ledger_key(row.get("target_key"), row.get("prompt_sha256")) == key]
    start = (prior[-1].get("attempt") or 0) + 1 if prior else 1
    if prior and prior[-1].get("status") == "failed":
        last_error = prior[-1].get("error")
    for attempt in range(start, max_attempts + 1):
        messages = teacher_messages(
            system_prompt,
            user_prompt,
            last_error if attempt > 1 else None,
            retry_context={"instruction": TIMELINE_RETRY_INSTRUCTION},
        )
        if messages[0]["content"] != system_prompt:
            raise RuntimeError("system prefix mutated")
        append(ledger_path, {
            "target_key": target_key,
            "prompt_sha256": prompt_digest,
            "system_prompt_sha256": prefix_sha256(system_prompt),
            "attempt": attempt,
            "status": "dispatched",
        })
        _append_live_header(live_path, f"{target_key} attempt {attempt}")
        raw_file: Path | None = None
        try:
            response = _call_teacher(client, messages, live_path)
            raw_content = message_content(response)
            raw_file = _write_raw_reply(
                raw_dir,
                target_key,
                attempt,
                raw_content,
                message_reasoning_content(response),
            )
            cleaned = validate_timeline_payload(parse_timeline_json(raw_content), title, source_text)
            if sources is not None:
                event_count = len(cleaned["events"])
                if not (DOCUMENT_EVENT_MIN <= event_count <= DOCUMENT_EVENT_MAX):
                    raise IncompleteWindow(
                        f"timeline must return between {DOCUMENT_EVENT_MIN} and {DOCUMENT_EVENT_MAX} events; "
                        f"got {event_count}"
                    )
                report = _ground_document_events(cleaned["events"], sources)
                if report["quote_match_rate"] < QUOTE_MATCH_GATE:
                    if not repairable_timeline(cleaned, report):
                        raise IncompleteWindow(_gate_error(report))
                    kept = verified_grounding_events(report, title)
                    failed = failed_grounding_events(report)
                    repair_prompt = timeline_repair_prompt(
                        title,
                        failed,
                        kept_count=len(kept),
                        opening_excerpt=document.get("opening_excerpt"),
                        closing_excerpt=document.get("closing_excerpt"),
                    )
                    repair_messages = [
                        {"role": "system", "content": system_prompt},
                        {"role": "user", "content": repair_prompt},
                    ]
                    append(ledger_path, {
                        "target_key": target_key,
                        "prompt_sha256": prompt_digest,
                        "system_prompt_sha256": prefix_sha256(system_prompt),
                        "attempt": attempt,
                        "status": "repair-dispatched",
                        "kept_events": len(kept),
                        "failed_events": len(failed),
                        "quote_match_rate": report["quote_match_rate"],
                        "total_quotes": report["total_quotes"],
                        "matched_quotes": report["matched_quotes"],
                    })
                    _append_live_header(live_path, f"{target_key} attempt {attempt} repair")
                    repair_response = _call_teacher(client, repair_messages, live_path)
                    repair_content = message_content(repair_response)
                    repair_raw = raw_dir / f"{safe_target_filename(target_key)}-attempt{attempt}-repair.txt"
                    raw_dir.mkdir(parents=True, exist_ok=True)
                    repair_raw.write_text(repair_content, encoding="utf-8")
                    repair_reasoning = message_reasoning_content(repair_response)
                    if repair_reasoning:
                        (raw_dir / f"{safe_target_filename(target_key)}-attempt{attempt}-repair.reasoning.txt").write_text(
                            repair_reasoning,
                            encoding="utf-8",
                        )
                    repaired = validate_timeline_payload(parse_timeline_json(repair_content), title, source_text)
                    merged_events = merge_repaired_events(kept, repaired["events"], title)
                    merged_count = len(merged_events)
                    if not (DOCUMENT_EVENT_MIN <= merged_count <= DOCUMENT_EVENT_MAX):
                        raise IncompleteWindow(
                            f"repaired timeline must keep between {DOCUMENT_EVENT_MIN} and {DOCUMENT_EVENT_MAX} events; "
                            f"got {merged_count}"
                        )
                    report = _ground_document_events(merged_events, sources)
                    if report["quote_match_rate"] < QUOTE_MATCH_GATE:
                        raise IncompleteWindow(_gate_error(report))
                    cleaned = {"events": [public_event(event, title) for event in merged_events]}
            row = {
                "target_key": target_key,
                "prompt_sha256": prompt_digest,
                "system_prompt_sha256": prefix_sha256(system_prompt),
                "attempt": attempt,
                "status": "success",
                "payload": cleaned,
                "raw_path": str(raw_file),
            }
            append(ledger_path, row)
            return row
        except (IncompleteWindow, ValueError, KeyError, TypeError) as exc:
            last_error = str(exc)
            failed_row: dict[str, Any] = {
                "target_key": target_key,
                "prompt_sha256": prompt_digest,
                "system_prompt_sha256": prefix_sha256(system_prompt),
                "attempt": attempt,
                "status": "failed",
                "error": last_error,
            }
            if raw_file is not None:
                failed_row["raw_path"] = str(raw_file)
            append(ledger_path, failed_row)
        except Exception as exc:
            last_error = str(exc)
            failed_row = {
                "target_key": target_key,
                "prompt_sha256": prompt_digest,
                "system_prompt_sha256": prefix_sha256(system_prompt),
                "attempt": attempt,
                "status": "failed",
                "error": last_error,
            }
            if raw_file is not None:
                failed_row["raw_path"] = str(raw_file)
            append(ledger_path, failed_row)
    raise IncompleteWindow(f"{target_key} exhausted retries: {last_error}")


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
    document_title: str | None = None,
    document_index: int | None = None,
    per_document: bool = False,
) -> dict[str, Any]:
    documents = list_corpus_documents(corpus_dir)
    selected = resolve_document_selection(
        documents,
        document_title=document_title,
        document_index=document_index,
    )
    use_per_document = per_document_mode_enabled(
        document_title=document_title,
        document_index=document_index,
        per_document=per_document,
    )
    resolved_live_path = Path(live_path) if live_path is not None else Path(ledger_path).parent / LIVE_STREAM_NAME
    resolved_raw_dir = Path(raw_dir) if raw_dir is not None else Path(ledger_path).parent / "raw"
    rows = []
    document_events = []
    prefixes = []
    summary: dict[str, Any] | None = None
    shared_prompt = None
    source_texts = document_source_texts(corpus_dir)
    if not use_per_document:
        shared_prompt, summary = corpus_system_prefix(corpus_dir, system_instruction=system_instruction)

    for document in selected:
        title = document["title"]
        if use_per_document:
            system_prompt, summary = single_document_system_prefix(
                corpus_dir,
                title,
                system_instruction=system_instruction,
            )
        else:
            system_prompt = shared_prompt
        prefixes.append({
            "title": title,
            "system_prompt_sha256": prefix_sha256(system_prompt),
        })
        row = run_document_timeline(
            document=document,
            ledger_path=ledger_path,
            system_prompt=system_prompt,
            client=client,
            max_attempts=max_attempts,
            live_path=resolved_live_path,
            raw_dir=resolved_raw_dir,
            sources=sources,
            source_text=source_texts.get(title),
        )
        rows.append(row)
        document_events.append((title, row["payload"]["events"]))
    events, dedup_dropped = merge_document_events(document_events)
    return {
        "system_prompt_sha256": (summary or {}).get("system_prompt_sha256"),
        "corpus": summary,
        "documents": selected,
        "rows": rows,
        "events": events,
        "dedup_dropped": dedup_dropped,
        "live_path": str(resolved_live_path),
        "raw_dir": str(resolved_raw_dir),
        "per_document": use_per_document,
        "document_prefixes": prefixes,
    }


def _load_json(path: Path) -> Any:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def load_document_timeline_events(path: Path, document_title: str | None = None) -> list[dict[str, Any]]:
    payload = _load_json(path)
    events: list[dict[str, Any]] = []
    if isinstance(payload, dict):
        if isinstance(payload.get("events"), list):
            events = [row for row in payload["events"] if isinstance(row, dict)]
        elif isinstance(payload.get("rows"), list):
            for row in payload["rows"]:
                if isinstance(row, dict) and isinstance(row.get("payload"), dict):
                    events.extend(
                        event for event in (row["payload"].get("events") or []) if isinstance(event, dict)
                    )
        elif isinstance(payload.get("payload"), dict):
            events = [row for row in (payload["payload"].get("events") or []) if isinstance(row, dict)]
    elif isinstance(payload, list):
        events = [row for row in payload if isinstance(row, dict)]
    cleaned = []
    for event in events:
        row = public_event(event, document_title or event.get("document"))
        if row.get("fact") and row.get("quote"):
            cleaned.append(row)
    return cleaned


def resolve_timeline_input(path: Path) -> Path:
    candidate = Path(path)
    if candidate.is_file():
        return candidate
    for name in ("timeline-grounded.json", "timeline-raw.json", "events.json"):
        nested = candidate / name
        if nested.is_file():
            return nested
        nested = candidate / "timeline" / name
        if nested.is_file():
            return nested
    raise FileNotFoundError(f"no timeline output found in {path}")


def merge_per_document_timelines(
    *,
    corpus_dir: Path,
    input_paths: list[Path],
    sources: dict[str, dict[str, Any]] | None = None,
) -> dict[str, Any]:
    documents = list_corpus_documents(corpus_dir)
    by_title: dict[str, list[dict[str, Any]]] = {}
    for path in input_paths:
        resolved = resolve_timeline_input(path)
        loaded = load_document_timeline_events(resolved)
        for event in loaded:
            title = str(event.get("document") or "").strip()
            if not title:
                continue
            by_title.setdefault(title, []).append(event)
    document_events = []
    selected = []
    for document in documents:
        title = document["title"]
        events = by_title.get(title) or []
        if not events:
            continue
        selected.append(document)
        document_events.append((title, events))
    missing = [document["title"] for document in documents if document["title"] not in {row["title"] for row in selected}]
    if missing and len(input_paths) >= len(documents):
        raise ValueError(f"missing per-document timeline outputs for: {missing}")
    events, dedup_dropped = merge_document_events(document_events)
    extracted = {
        "system_prompt_sha256": None,
        "corpus": None,
        "documents": selected,
        "rows": [],
        "events": events,
        "dedup_dropped": dedup_dropped,
        "per_document": True,
        "merged": True,
    }
    if sources is not None:
        report = ground_timeline(events, sources)
        extracted["grounded"] = report
    return extracted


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
    parser.add_argument("--top-p", type=float, default=None)
    parser.add_argument("--top-k", type=int, default=None)
    parser.add_argument("--document", default=None, help="Extract one document by title")
    parser.add_argument("--document-index", type=int, default=None, help="Extract one document by 1-based index")
    parser.add_argument(
        "--per-document",
        action="store_true",
        help="Use a single-document system prefix for each extracted document",
    )
    parser.add_argument(
        "--stream",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="Stream SSE tokens from llama-server to timeline-live-stream.txt (use --no-stream to disable)",
    )
    parser.add_argument("--restore-slot", action="store_true")
    parser.add_argument("--max-attempts", type=int, default=TIMELINE_MAX_ATTEMPTS)
    parser.add_argument("--confirm-inference", action="store_true")
    parser.add_argument(
        "--merge-inputs",
        nargs="+",
        type=Path,
        help="Merge per-document timeline outputs in corpus order without a teacher call",
    )
    args = parser.parse_args(argv)
    if args.merge_inputs:
        args.ledger_dir.mkdir(parents=True, exist_ok=True)
        inventory = load_passages_file(args.passages)
        extracted = merge_per_document_timelines(
            corpus_dir=args.corpus_dir,
            input_paths=args.merge_inputs,
            sources=inventory["sources"],
        )
        report = write_timeline_outputs(args.output_dir, extracted, inventory["sources"])
        print(json.dumps({
            "events": len(extracted["events"]),
            "documents": len(extracted["documents"]),
            "quote_match_rate": report["quote_match_rate"],
            "passed": report["passed"],
            "dedup_dropped": int(extracted.get("dedup_dropped") or 0) + int(report.get("dedup_dropped") or 0),
            "merged": True,
        }))
        return 0 if report.get("passed") else 1
    if not args.confirm_inference:
        parser.error("live extraction requires --confirm-inference")
    per_document = per_document_mode_enabled(
        document_title=args.document,
        document_index=args.document_index,
        per_document=args.per_document,
    )
    frozen_prefix = frozen_prefix_think_compatible(args.think) and not per_document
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
        top_p=args.top_p,
        top_k=args.top_k,
        frozen_prefix=frozen_prefix,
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
        document_title=args.document,
        document_index=args.document_index,
        per_document=args.per_document,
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
