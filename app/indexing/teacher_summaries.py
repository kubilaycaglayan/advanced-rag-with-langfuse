"""Corpus-agnostic hierarchical summary extractor using the frozen teacher KV prefix."""
from __future__ import annotations

import argparse
import json
import os
import re
import unicodedata
from pathlib import Path
from typing import Any

from app.corpus_config import corpus_config
from app.entity_cards.build import append, read_rows
from app.entity_cards.contract import VALIDATION_VERSION
from app.entity_cards.teacher_extract import (
    DEFAULT_LLAMA_SERVER_URL,
    DEFAULT_SLOT_FILENAME,
    DEFAULT_TEACHER_MODEL,
    QUOTE_WORD_MIN,
    LlamaServerClient,
    _accepts_kwarg,
    completed_ledger_rows,
    corpus_system_prefix,
    extract_json_text,
    frozen_prefix_think_compatible,
    ledger_key,
    message_content,
    message_reasoning_content,
    per_document_mode_enabled,
    prefix_sha256,
    resolve_document_selection,
    safe_target_filename,
    sha256_text,
    single_document_system_prefix,
    teacher_messages,
    word_count,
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
from app.identity import canonical_json
from app.indexing.teacher_timeline import (
    assert_no_stray_scripts,
    document_source_texts,
    list_corpus_documents,
)

QUOTE_MATCH_GATE = 0.90
SUMMARY_MAX_ATTEMPTS = 4
SCENE_COLLECTION_PREFIX = "teacher_scenes"
QUOTE_WORD_TARGET_MIN = 8
QUOTE_WORD_TARGET_MAX = 25
SUMMARY_QUOTE_WORD_MAX = 80
SUMMARY_CHAPTER_MIN_CHARS = 1500
SUMMARY_CHAPTER_MIN_PASSAGES = 3
TYPOGRAPHY_GROUNDING_NOTE = (
    "Downstream grounding automatically normalizes curly versus straight quotation marks, "
    "apostrophes, and whitespace. Do not deliberate typography differences when selecting verbatim quotes."
)
FACTUAL_PRECISION_NOTE = (
    "FACTUAL PRECISION: Never literalize similes, metaphors, or comparisons (e.g., 'could have been X' "
    "or 'like X' is NOT literal X). Verify exact kinship, legal/professional roles, and gender/pronouns "
    "directly from the source without transposing possessives or flattening multi-step relations. Preserve "
    "exact subject/object directionality and causal agency (who acted versus who was affected; distinguish "
    "suicide, accident, and homicide; do not merge actions of distinct actors). Respect borrowed identities "
    "and aliases (attribute actions to the real actor, not the name owner). Preserve exact numbers, dates, "
    "ages, and time units."
)
CORPUS_SUBPLOT_MIN = 3
CORPUS_SUBPLOT_MAX = 8
CORPUS_REVERSAL_MIN = 3
CORPUS_REVERSAL_MAX = 8
DOCUMENT_SUBPLOT_MIN = 3
DOCUMENT_SUBPLOT_MAX = 6
DOCUMENT_REVERSAL_MIN = 2
DOCUMENT_REVERSAL_MAX = 6
CHAPTER_BATCH_SIZE = 3
SCENE_MIN = 2
SCENE_MAX = 4
LIVE_STREAM_NAME = "summaries-live-stream.txt"
DOCUMENT_MISMATCH = "quotation document mismatch"
QUOTE_MISMATCH = "quotation mismatch"
REVERSAL_KINDS = ("false_premise_disproven", "dismissed_truth_confirmed")
_PUNCT_RE = re.compile(r"[^\w\s]+", re.UNICODE)
_SLUG_RE = re.compile(r"[^a-z0-9]+")

CORPUS_ARCS_FROM_SUMMARIES_PROMPT = """Synthesize corpus-level narrative arcs using ONLY the verified per-document summaries below.
Return valid JSON matching this schema and nothing else:
{{
  "corpus_main_plotline": {{"title": "string", "summary": "string", "quote": "exact verbatim quote copied from the verified quotes below"}},
  "corpus_subplots": [{{"title": "string", "summary": "string", "quote": "exact verbatim quote copied from the verified quotes below"}}],
  "corpus_reversals": [
    {{
      "kind": "false_premise_disproven|dismissed_truth_confirmed",
      "title": "string",
      "premise": "string",
      "held_by": "string",
      "reality": "string",
      "premise_quote": "exact verbatim quote copied from the verified quotes below",
      "resolution_quote": "exact verbatim quote copied from the verified quotes below"
    }}
  ]
}}
Rules:
- Summarize plotlines that span the provided documents.
- Return between {subplot_min} and {subplot_max} corpus subplots. Deduplicate titles and summaries.
- Return between {reversal_min} and {reversal_max} corpus reversals. Omit uncertain reversals rather than inventing them.
- Every node MUST include an exact verbatim quote copied word-for-word from the verified quotes listed below. Target {quote_target_min}-{quote_target_max} words; {quote_min}-{quote_max} words is allowed. Do not paraphrase.
- Copy quotes exactly as written, including original wording and punctuation.
- {typography_note}
- Escape quotation marks inside JSON strings.
- Do not infer or invent unsupported arcs.
- {factual_precision_note}
- Keep wording corpus-agnostic and grounded in the provided verified summaries.
- Do not return chapter or scene lists in this call.
- Do not request or rely on raw full-corpus source text.

Verified per-document summaries:
{document_summaries}
"""

CORPUS_USER_PROMPT = """Extract corpus-level narrative arcs using ONLY the provided corpus.
Return valid JSON matching this schema and nothing else:
{{
  "corpus_main_plotline": {{"title": "string", "summary": "string", "quote": "exact verbatim quote copied word-for-word from the corpus"}},
  "corpus_subplots": [{{"title": "string", "summary": "string", "quote": "exact verbatim quote copied word-for-word from the corpus"}}],
  "corpus_reversals": [
    {{
      "kind": "false_premise_disproven|dismissed_truth_confirmed",
      "title": "string",
      "premise": "string",
      "held_by": "string",
      "reality": "string",
      "premise_quote": "exact verbatim quote copied word-for-word from the corpus",
      "resolution_quote": "exact verbatim quote copied word-for-word from the corpus"
    }}
  ]
}}
Rules:
- Summarize plotlines that span the provided documents.
- Return between {subplot_min} and {subplot_max} corpus subplots. Deduplicate titles and summaries.
- Return between {reversal_min} and {reversal_max} corpus reversals. Omit uncertain reversals rather than inventing them.
- Every node MUST include an exact verbatim quote copied word-for-word from the corpus. Target {quote_target_min}-{quote_target_max} words; {quote_min}-{quote_max} words is allowed. Do not paraphrase.
- Copy quotes exactly as written, including original wording and punctuation.
- {typography_note}
- Escape quotation marks inside JSON strings.
- Do not infer or invent unsupported arcs.
- {factual_precision_note}
- Keep wording corpus-agnostic and grounded in the provided documents.
- Do not return chapter or scene lists in this call.
"""

DOCUMENT_MACRO_PROMPT = """Extract a bounded document-level summary and narrative arcs using ONLY the provided corpus.
Return valid JSON matching this schema and nothing else:
{{
  "id": "document-id",
  "title": "document title",
  "summary": "document-level summary",
  "quote": "exact verbatim quote copied word-for-word from the corpus",
  "main_plotline": {{"title": "string", "summary": "string", "quote": "exact verbatim quote copied word-for-word from the corpus"}},
  "subplots": [{{"title": "string", "summary": "string", "quote": "exact verbatim quote copied word-for-word from the corpus"}}],
  "reversals": [
    {{
      "kind": "false_premise_disproven|dismissed_truth_confirmed",
      "title": "string",
      "premise": "string",
      "held_by": "string",
      "reality": "string",
      "premise_quote": "exact verbatim quote copied word-for-word from the corpus",
      "resolution_quote": "exact verbatim quote copied word-for-word from the corpus"
    }}
  ],
  "chapters": [
    {{
      "id": "chapter-id",
      "title": "chapter or section title",
      "summary": "chapter summary",
      "quote": "exact verbatim quote copied word-for-word from the corpus"
    }}
  ]
}}
Rules:
- Cover only the requested target document. Stop when that document ends. Do not include material from later documents even if they continue the same plot.
- Extract ONLY material that occurs strictly inside the target document delimiters === DOCUMENT: {title} === and === END DOCUMENT: {title} ===. Ignore text before the opening delimiter and after the closing delimiter.
- Return between {subplot_min} and {subplot_max} document subplots. Deduplicate titles and summaries.
- Return between {reversal_min} and {reversal_max} document reversals. Omit uncertain reversals rather than inventing them.
- Return a bounded chapter or section outline for this document only. Do not include scenes in this call.
- Every summary node MUST include an exact verbatim quote copied word-for-word from the target document. Target {quote_target_min}-{quote_target_max} words; {quote_min}-{quote_max} words is allowed. Do not paraphrase and do not quote another document.
- Copy quotes exactly as written, including original wording and punctuation. Do not rewrite a quote into a summary sentence.
- {typography_note}
- Escape quotation marks inside JSON strings.
- Do not infer or invent unsupported plot points.
- {factual_precision_note}
- Keep wording corpus-agnostic and grounded in the provided documents.
"""

DOCUMENT_MACRO_NO_CHAPTERS_PROMPT = """Extract a bounded document-level summary and narrative arcs using ONLY the provided corpus.
Return valid JSON matching this schema and nothing else:
{{
  "id": "document-id",
  "title": "document title",
  "summary": "document-level summary",
  "quote": "exact verbatim quote copied word-for-word from the corpus",
  "main_plotline": {{"title": "string", "summary": "string", "quote": "exact verbatim quote copied word-for-word from the corpus"}},
  "subplots": [{{"title": "string", "summary": "string", "quote": "exact verbatim quote copied word-for-word from the corpus"}}],
  "reversals": [
    {{
      "kind": "false_premise_disproven|dismissed_truth_confirmed",
      "title": "string",
      "premise": "string",
      "held_by": "string",
      "reality": "string",
      "premise_quote": "exact verbatim quote copied word-for-word from the corpus",
      "resolution_quote": "exact verbatim quote copied word-for-word from the corpus"
    }}
  ]
}}
Rules:
- Cover only the requested target document. Stop when that document ends. Do not include material from later documents even if they continue the same plot.
- Extract ONLY material that occurs strictly inside the target document delimiters === DOCUMENT: {title} === and === END DOCUMENT: {title} ===. Ignore text before the opening delimiter and after the closing delimiter.
- Return between {subplot_min} and {subplot_max} document subplots. Deduplicate titles and summaries.
- Return between {reversal_min} and {reversal_max} document reversals. Omit uncertain reversals rather than inventing them.
- Do not return chapter or scene lists in this call.
- Every summary node MUST include an exact verbatim quote copied word-for-word from the target document. Target {quote_target_min}-{quote_target_max} words; {quote_min}-{quote_max} words is allowed. Do not paraphrase and do not quote another document.
- Copy quotes exactly as written, including original wording and punctuation. Do not rewrite a quote into a summary sentence.
- {typography_note}
- Escape quotation marks inside JSON strings.
- Do not infer or invent unsupported plot points.
- {factual_precision_note}
- Keep wording corpus-agnostic and grounded in the provided documents.
"""

CHAPTER_SCENE_BATCH_PROMPT = """Extract bounded chapter and scene summaries for the requested chapter batch using ONLY the provided corpus.
Return valid JSON matching this schema and nothing else:
{{
  "chapters": [
    {{
      "id": "chapter-id",
      "title": "chapter or section title",
      "summary": "chapter summary",
      "quote": "exact verbatim quote copied word-for-word from the corpus",
      "scenes": [
        {{
          "id": "scene-id",
          "title": "scene title",
          "summary": "scene summary naming who does what",
          "quote": "exact verbatim quote copied word-for-word from the corpus"
        }}
      ]
    }}
  ]
}}
Rules:
- Cover only the requested target document and only the chapter or section titles listed below.
- Extract ONLY material that occurs strictly inside the target document delimiters === DOCUMENT: {title} === and === END DOCUMENT: {title} ===. Ignore text before the opening delimiter and after the closing delimiter.
- Return one chapter object for each requested chapter title, in the same order, copying each title exactly.
- Return between {scene_min} and {scene_max} concise scenes per chapter. If a chapter is too short for two distinct scenes, return 1 scene.
- Scene summaries MUST name who does what so later retrieval can recover unnamed dialogue.
- Deduplicate chapter titles, scene titles, and summaries.
- Every summary node MUST include an exact verbatim quote copied word-for-word from the target document. Target {quote_target_min}-{quote_target_max} words; {quote_min}-{quote_max} words is allowed. Do not paraphrase and do not quote another document.
- Copy quotes exactly as written, including original wording and punctuation.
- {typography_note}
- Escape quotation marks inside JSON strings.
- Do not infer or invent unsupported plot points.
- {factual_precision_note}
- Keep wording corpus-agnostic and grounded in the provided documents.

Requested chapters:
{chapter_list}
"""

SUMMARY_REPAIR_PROMPT = """Repair only the failed summary quotes for this extraction call.
Return valid JSON matching this schema and nothing else:
{{
  "repairs": [
    {{
      "owner": "failed quote owner id",
      "quote": "exact verbatim quote copied word-for-word from the corpus"
    }}
  ]
}}
Rules:
- Repair or replace ONLY the failed quotes listed below. Do not repeat already verified quotes.
- If a target document is named, copy every quote strictly inside:
=== DOCUMENT: {title} ===
Opening excerpt: {opening}
Closing excerpt: {closing}
=== END DOCUMENT: {title} ===
- If the reason is quotation document mismatch, replace the quote with an exact word-for-word verbatim quote copied from inside the target document.
- If the reason is quotation mismatch, keep the same summary node and replace the quote with an exact word-for-word verbatim quote copied from the corpus.
- Every quote MUST be copied exactly as written. Target {quote_target_min}-{quote_target_max} words; {quote_min}-{quote_max} words is allowed. Do not paraphrase.
- Escape quotation marks inside JSON strings.
- Return a JSON object with a repairs array of the repaired quotes only.

Target document: {title}
Failed quotes:
{failed_quotes}
"""

SUMMARY_RETRY_INSTRUCTION = (
    "Keep every quote verbatim and inside the requested target document when a document is named. "
    "Return only the bounded JSON schema for this call. Do not add chapter or scene lists unless this call asked for them. "
    "Escape quotation marks inside JSON strings."
)


def slug_id(value: str, fallback: str = "item") -> str:
    slug = _SLUG_RE.sub("-", str(value or "").casefold()).strip("-")
    return slug or fallback


def normalize_summary_text(value: str | None) -> str:
    folded = unicodedata.normalize("NFKC", str(value or "")).casefold()
    folded = _PUNCT_RE.sub(" ", folded)
    return " ".join(folded.split())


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
        "Extract ONLY material that occurs strictly inside this document boundary:",
        f"=== DOCUMENT: {document_title} ===",
    ]
    if opening:
        lines.append(f"Opening excerpt: {opening}")
    if closing:
        lines.append(f"Closing excerpt: {closing}")
    lines.append(f"=== END DOCUMENT: {document_title} ===")
    lines.append(
        "Do not include material from text before the opening delimiter or after the closing delimiter."
    )
    return "\n".join(lines) + "\n"


def _quote_rule_values() -> dict[str, Any]:
    return {
        "quote_target_min": QUOTE_WORD_TARGET_MIN,
        "quote_target_max": QUOTE_WORD_TARGET_MAX,
        "quote_min": QUOTE_WORD_MIN,
        "quote_max": SUMMARY_QUOTE_WORD_MAX,
        "typography_note": TYPOGRAPHY_GROUNDING_NOTE,
        "factual_precision_note": FACTUAL_PRECISION_NOTE,
    }


def _summary_quote_in_bounds(quote: str) -> bool:
    count = word_count(quote)
    return QUOTE_WORD_MIN <= count <= SUMMARY_QUOTE_WORD_MAX


def corpus_user_prompt() -> str:
    return CORPUS_USER_PROMPT.format(
        subplot_min=CORPUS_SUBPLOT_MIN,
        subplot_max=CORPUS_SUBPLOT_MAX,
        reversal_min=CORPUS_REVERSAL_MIN,
        reversal_max=CORPUS_REVERSAL_MAX,
        **_quote_rule_values(),
    )


def compact_document_summary_block(document: dict[str, Any]) -> str:
    lines = [
        f"Document: {document.get('title') or ''}",
        f"Summary: {document.get('summary') or ''}",
        f"Document quote: {document.get('quote') or ''}",
    ]
    main = document.get("main_plotline") if isinstance(document.get("main_plotline"), dict) else None
    if main:
        lines.append(f"Main plotline: {main.get('title') or ''} — {main.get('summary') or ''}")
        lines.append(f"Main plotline quote: {main.get('quote') or ''}")
    for index, subplot in enumerate(document.get("subplots") or [], start=1):
        if not isinstance(subplot, dict):
            continue
        lines.append(f"Subplot {index}: {subplot.get('title') or ''} — {subplot.get('summary') or ''}")
        lines.append(f"Subplot {index} quote: {subplot.get('quote') or ''}")
    for index, reversal in enumerate(document.get("reversals") or [], start=1):
        if not isinstance(reversal, dict):
            continue
        lines.append(
            f"Reversal {index}: {reversal.get('title') or ''} — {reversal.get('premise') or ''} -> {reversal.get('reality') or ''}"
        )
        lines.append(f"Reversal {index} premise quote: {reversal.get('premise_quote') or ''}")
        lines.append(f"Reversal {index} resolution quote: {reversal.get('resolution_quote') or ''}")
    return "\n".join(lines)


def corpus_arcs_from_summaries_prompt(documents: list[dict[str, Any]]) -> str:
    blocks = [compact_document_summary_block(document) for document in documents]
    return CORPUS_ARCS_FROM_SUMMARIES_PROMPT.format(
        subplot_min=CORPUS_SUBPLOT_MIN,
        subplot_max=CORPUS_SUBPLOT_MAX,
        reversal_min=CORPUS_REVERSAL_MIN,
        reversal_max=CORPUS_REVERSAL_MAX,
        document_summaries="\n\n".join(blocks) if blocks else "(no verified document summaries)",
        **_quote_rule_values(),
    )


def summary_user_prompt(
    document_title: str,
    *,
    opening_excerpt: str | None = None,
    closing_excerpt: str | None = None,
    include_chapter_outline: bool = True,
) -> str:
    title = str(document_title).strip()
    if not title:
        raise ValueError("document_title must not be empty")
    template = DOCUMENT_MACRO_PROMPT if include_chapter_outline else DOCUMENT_MACRO_NO_CHAPTERS_PROMPT
    prompt = template.format(
        title=title,
        subplot_min=DOCUMENT_SUBPLOT_MIN,
        subplot_max=DOCUMENT_SUBPLOT_MAX,
        reversal_min=DOCUMENT_REVERSAL_MIN,
        reversal_max=DOCUMENT_REVERSAL_MAX,
        **_quote_rule_values(),
    )
    prompt += "\n" + document_boundary_block(
        title,
        opening_excerpt=opening_excerpt,
        closing_excerpt=closing_excerpt,
    )
    return prompt


def chapter_scene_batch_prompt(
    document_title: str,
    chapter_titles: list[str],
    *,
    opening_excerpt: str | None = None,
    closing_excerpt: str | None = None,
) -> str:
    title = str(document_title).strip()
    if not title:
        raise ValueError("document_title must not be empty")
    titles = [str(item).strip() for item in chapter_titles if str(item).strip()]
    if not titles:
        raise ValueError("chapter_titles must not be empty")
    if len(titles) > CHAPTER_BATCH_SIZE:
        raise ValueError(f"chapter batch cannot exceed {CHAPTER_BATCH_SIZE} chapters")
    chapter_list = "\n".join(f"{index}. {chapter}" for index, chapter in enumerate(titles, start=1))
    prompt = CHAPTER_SCENE_BATCH_PROMPT.format(
        title=title,
        scene_min=SCENE_MIN,
        scene_max=SCENE_MAX,
        chapter_list=chapter_list,
        **_quote_rule_values(),
    )
    prompt += "\n" + document_boundary_block(
        title,
        opening_excerpt=opening_excerpt,
        closing_excerpt=closing_excerpt,
    )
    return prompt


def summary_repair_prompt(
    failed_quotes: list[dict[str, Any]],
    *,
    document_title: str | None = None,
    opening_excerpt: str | None = None,
    closing_excerpt: str | None = None,
) -> str:
    lines = []
    for item in failed_quotes:
        lines.append(
            "- owner={owner}; reason={reason}; quote={quote}".format(
                owner=item.get("owner") or "",
                reason=item.get("reason") or QUOTE_MISMATCH,
                quote=item.get("quote") or "",
            )
        )
    title = str(document_title or "").strip() or "(corpus-level call; any provided document is allowed)"
    return SUMMARY_REPAIR_PROMPT.format(
        title=title,
        opening=str(opening_excerpt or "").strip() or "(opening excerpt unavailable)",
        closing=str(closing_excerpt or "").strip() or "(closing excerpt unavailable)",
        failed_quotes="\n".join(lines) if lines else "- none",
        **_quote_rule_values(),
    )


def parse_summary_json(content: str) -> dict[str, Any]:
    payload = parse_response(extract_json_text(content))
    if not isinstance(payload, dict):
        raise IncompleteWindow("summary response must be a JSON object")
    return payload


def _optional_summary_quote(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    text = value.strip()
    if not text or not _summary_quote_in_bounds(text):
        return None
    return text


def _clean_quote_node(node: dict[str, Any], field: str) -> dict[str, Any]:
    if not isinstance(node, dict):
        raise IncompleteWindow(f"{field} must be an object")
    quote = _optional_summary_quote(node.get("quote"))
    if quote is None:
        raise IncompleteWindow(f"{field}.quote must be an exact {QUOTE_WORD_MIN}-{SUMMARY_QUOTE_WORD_MAX} word quote")
    summary = node.get("summary")
    if not isinstance(summary, str) or not summary.strip():
        raise IncompleteWindow(f"{field}.summary must be a non-empty string")
    title = node.get("title")
    if title is None:
        title = ""
    elif not isinstance(title, str):
        raise IncompleteWindow(f"{field}.title must be a string")
    cleaned = {
        "title": title.strip(),
        "summary": summary.strip(),
        "quote": quote,
    }
    if node.get("id"):
        cleaned["id"] = str(node.get("id")).strip()
    return cleaned


def _clean_reversal(node: dict[str, Any], field: str) -> dict[str, Any]:
    if not isinstance(node, dict):
        raise IncompleteWindow(f"{field} must be an object")
    kind = node.get("kind")
    if kind not in REVERSAL_KINDS:
        raise IncompleteWindow(f"{field}.kind is invalid")
    premise = node.get("premise")
    reality = node.get("reality")
    if not isinstance(premise, str) or not premise.strip():
        raise IncompleteWindow(f"{field}.premise must be a non-empty string")
    if not isinstance(reality, str) or not reality.strip():
        raise IncompleteWindow(f"{field}.reality must be a non-empty string")
    premise_quote = _optional_summary_quote(node.get("premise_quote"))
    resolution_quote = _optional_summary_quote(node.get("resolution_quote"))
    if premise_quote is None or resolution_quote is None:
        raise IncompleteWindow(f"{field} quotes must be exact {QUOTE_WORD_MIN}-{SUMMARY_QUOTE_WORD_MAX} word quotes")
    held_by = node.get("held_by")
    if held_by is None:
        held_by = ""
    elif not isinstance(held_by, str):
        raise IncompleteWindow(f"{field}.held_by must be a string")
    title = node.get("title")
    if title is None:
        title = ""
    elif not isinstance(title, str):
        raise IncompleteWindow(f"{field}.title must be a string")
    cleaned = {
        "kind": kind,
        "title": title.strip(),
        "premise": premise.strip(),
        "held_by": held_by.strip(),
        "reality": reality.strip(),
        "premise_quote": premise_quote,
        "resolution_quote": resolution_quote,
    }
    if node.get("id"):
        cleaned["id"] = str(node.get("id")).strip()
    return cleaned


def _dedupe_nodes(items: list[dict[str, Any]], *, title_key: str = "title", summary_key: str = "summary") -> list[dict[str, Any]]:
    kept: list[dict[str, Any]] = []
    seen_titles: set[str] = set()
    seen_summaries: set[str] = set()
    for item in items:
        title_key_value = normalize_summary_text(item.get(title_key))
        summary_key_value = normalize_summary_text(item.get(summary_key) or item.get("premise"))
        if title_key_value and title_key_value in seen_titles:
            continue
        if summary_key_value and summary_key_value in seen_summaries:
            continue
        if title_key_value:
            seen_titles.add(title_key_value)
        if summary_key_value:
            seen_summaries.add(summary_key_value)
        kept.append(item)
    return kept


def validate_corpus_summary(payload: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(payload, dict):
        raise IncompleteWindow("corpus summary payload must be an object")
    subplots = payload.get("corpus_subplots") or []
    reversals = payload.get("corpus_reversals") or []
    if not isinstance(subplots, list) or not isinstance(reversals, list):
        raise IncompleteWindow("corpus_subplots and corpus_reversals must be arrays")
    main = payload.get("corpus_main_plotline")
    if not isinstance(main, dict):
        raise IncompleteWindow("corpus_main_plotline must be an object")
    cleaned_subplots = _dedupe_nodes([
        _clean_quote_node(item, f"corpus_subplots[{index}]") for index, item in enumerate(subplots)
    ])[:CORPUS_SUBPLOT_MAX]
    cleaned_reversals = _dedupe_nodes([
        _clean_reversal(item, f"corpus_reversals[{index}]") for index, item in enumerate(reversals)
    ], summary_key="premise")[:CORPUS_REVERSAL_MAX]
    return {
        "corpus_main_plotline": _clean_quote_node(main, "corpus_main_plotline"),
        "corpus_subplots": cleaned_subplots,
        "corpus_reversals": cleaned_reversals,
    }


def _clean_scene(scene: dict[str, Any], field: str, fallback_id: str) -> dict[str, Any]:
    if not isinstance(scene, dict):
        raise IncompleteWindow(f"{field} must be an object")
    quote = _optional_summary_quote(scene.get("quote"))
    if quote is None:
        raise IncompleteWindow(f"{field}.quote must be an exact {QUOTE_WORD_MIN}-{SUMMARY_QUOTE_WORD_MAX} word quote")
    summary = scene.get("summary")
    if not isinstance(summary, str) or not summary.strip():
        raise IncompleteWindow(f"{field}.summary must be a non-empty string")
    title = scene.get("title")
    if title is None:
        title = ""
    elif not isinstance(title, str):
        raise IncompleteWindow(f"{field}.title must be a string")
    scene_id = str(scene.get("id") or fallback_id).strip() or fallback_id
    return {
        "id": scene_id,
        "title": title.strip(),
        "summary": summary.strip(),
        "quote": quote,
    }


def _clean_chapter(
    chapter: dict[str, Any],
    field: str,
    fallback_id: str,
    *,
    require_scenes: bool,
) -> dict[str, Any]:
    if not isinstance(chapter, dict):
        raise IncompleteWindow(f"{field} must be an object")
    quote = _optional_summary_quote(chapter.get("quote"))
    if quote is None:
        raise IncompleteWindow(f"{field}.quote must be an exact {QUOTE_WORD_MIN}-{SUMMARY_QUOTE_WORD_MAX} word quote")
    title = chapter.get("title")
    summary = chapter.get("summary")
    if not isinstance(title, str) or not title.strip():
        raise IncompleteWindow(f"{field}.title must be a non-empty string")
    if not isinstance(summary, str) or not summary.strip():
        raise IncompleteWindow(f"{field}.summary must be a non-empty string")
    chapter_id = str(chapter.get("id") or fallback_id).strip() or fallback_id
    cleaned = {
        "id": chapter_id,
        "title": title.strip(),
        "summary": summary.strip(),
        "quote": quote,
        "scenes": [],
    }
    scenes = chapter.get("scenes")
    if require_scenes:
        if not isinstance(scenes, list) or not scenes:
            raise IncompleteWindow(f"{field}.scenes must be a non-empty array")
        clean_scenes = [
            _clean_scene(scene, f"{field}.scenes[{index}]", f"{chapter_id}-sc-{index + 1}")
            for index, scene in enumerate(scenes)
        ]
        cleaned["scenes"] = _dedupe_nodes(clean_scenes)[:SCENE_MAX]
        if not cleaned["scenes"]:
            raise IncompleteWindow(f"{field}.scenes must be a non-empty array")
    elif scenes:
        if not isinstance(scenes, list):
            raise IncompleteWindow(f"{field}.scenes must be an array")
    return cleaned


def validate_chapter_outline(payload: dict[str, Any]) -> dict[str, Any]:
    chapters = payload.get("chapters") if isinstance(payload, dict) else None
    if not isinstance(chapters, list) or not chapters:
        raise IncompleteWindow("chapters must be a non-empty array")
    cleaned = [
        _clean_chapter(chapter, f"chapters[{index}]", f"ch-{index + 1}", require_scenes=False)
        for index, chapter in enumerate(chapters)
    ]
    cleaned = _dedupe_nodes(cleaned)
    if not cleaned:
        raise IncompleteWindow("chapters must be a non-empty array")
    return {"chapters": cleaned}


def validate_chapter_scene_batch(
    payload: dict[str, Any],
    chapter_titles: list[str] | None = None,
) -> dict[str, Any]:
    chapters = payload.get("chapters") if isinstance(payload, dict) else None
    if not isinstance(chapters, list) or not chapters:
        raise IncompleteWindow("chapters must be a non-empty array")
    cleaned = [
        _clean_chapter(chapter, f"chapters[{index}]", f"ch-{index + 1}", require_scenes=True)
        for index, chapter in enumerate(chapters)
    ]
    cleaned = _dedupe_nodes(cleaned)
    if chapter_titles:
        by_title = {normalize_summary_text(chapter["title"]): chapter for chapter in cleaned}
        ordered = []
        for index, title in enumerate(chapter_titles):
            match = by_title.get(normalize_summary_text(title))
            if match is None and index < len(cleaned):
                match = dict(cleaned[index])
                match["title"] = title
            if match is None:
                raise IncompleteWindow(f"missing chapter batch title: {title}")
            match = dict(match)
            match["title"] = title
            ordered.append(match)
        cleaned = ordered
    if not cleaned:
        raise IncompleteWindow("chapters must be a non-empty array")
    return {"chapters": cleaned}


def validate_document_macro(
    payload: dict[str, Any],
    document_title: str,
    *,
    require_chapter_outline: bool = False,
) -> dict[str, Any]:
    if not isinstance(payload, dict):
        raise IncompleteWindow("document summary payload must be an object")
    title = payload.get("title")
    if not isinstance(title, str) or not title.strip():
        raise IncompleteWindow("title must be a non-empty string")
    if title.strip().casefold() != document_title.strip().casefold():
        raise IncompleteWindow("document title mismatch")
    summary = payload.get("summary")
    if not isinstance(summary, str) or not summary.strip():
        raise IncompleteWindow("summary must be a non-empty string")
    quote = _optional_summary_quote(payload.get("quote"))
    if quote is None:
        raise IncompleteWindow(f"quote must be an exact {QUOTE_WORD_MIN}-{SUMMARY_QUOTE_WORD_MAX} word quote")
    subplots = payload.get("subplots") or []
    reversals = payload.get("reversals") or []
    if not isinstance(subplots, list) or not isinstance(reversals, list):
        raise IncompleteWindow("subplots and reversals must be arrays")
    main_plotline = payload.get("main_plotline")
    document_id = str(payload.get("id") or slug_id(title, "document")).strip() or slug_id(title, "document")
    cleaned = {
        "id": document_id,
        "title": title.strip(),
        "summary": summary.strip(),
        "quote": quote,
        "main_plotline": _clean_quote_node(main_plotline, "main_plotline") if main_plotline else None,
        "subplots": _dedupe_nodes([
            _clean_quote_node(item, f"subplots[{index}]") for index, item in enumerate(subplots)
        ])[:DOCUMENT_SUBPLOT_MAX],
        "reversals": _dedupe_nodes([
            _clean_reversal(item, f"reversals[{index}]") for index, item in enumerate(reversals)
        ], summary_key="premise")[:DOCUMENT_REVERSAL_MAX],
        "chapters": [],
    }
    if require_chapter_outline or payload.get("chapters"):
        outline = validate_chapter_outline(payload)
        cleaned["chapters"] = outline["chapters"]
    return cleaned


def validate_document_summary(payload: dict[str, Any], document_title: str) -> dict[str, Any]:
    cleaned = validate_document_macro(payload, document_title, require_chapter_outline=True)
    chapters = payload.get("chapters")
    if not isinstance(chapters, list) or not chapters:
        raise IncompleteWindow("chapters must be a non-empty array")
    cleaned_chapters = [
        _clean_chapter(chapter, f"chapters[{index}]", f"{cleaned['id']}-ch-{index + 1}", require_scenes=True)
        for index, chapter in enumerate(chapters)
    ]
    cleaned["chapters"] = _dedupe_nodes(cleaned_chapters)
    if not cleaned["chapters"]:
        raise IncompleteWindow("chapters must be a non-empty array")
    return cleaned


def validate_repair_payload(payload: dict[str, Any]) -> dict[str, Any]:
    repairs = payload.get("repairs") if isinstance(payload, dict) else None
    if not isinstance(repairs, list) or not repairs:
        raise IncompleteWindow("repairs must be a non-empty array")
    cleaned = []
    for index, item in enumerate(repairs):
        if not isinstance(item, dict):
            raise IncompleteWindow(f"repairs[{index}] must be an object")
        owner = item.get("owner")
        quote = _optional_summary_quote(item.get("quote"))
        if not isinstance(owner, str) or not owner.strip():
            raise IncompleteWindow(f"repairs[{index}].owner must be a non-empty string")
        if quote is None:
            raise IncompleteWindow(f"repairs[{index}].quote must be an exact {QUOTE_WORD_MIN}-{SUMMARY_QUOTE_WORD_MAX} word quote")
        cleaned.append({"owner": owner.strip(), "quote": quote})
    return {"repairs": cleaned}


def list_document_chapters(
    sources: dict[str, dict[str, Any]] | None,
    document_title: str,
) -> list[str]:
    if not sources:
        return []
    inventory = source_inventory(sources.values() if isinstance(sources, dict) else sources)
    wanted = _norm_title(document_title)
    ordered_keys: list[str] = []
    stats: dict[str, dict[str, Any]] = {}
    for row in inventory.values():
        if _norm_title(_document_title(row)) != wanted:
            continue
        title = str(row.get("chapter") or row.get("section") or "").strip()
        key = normalize_summary_text(title)
        if not title or not key:
            continue
        if key not in stats:
            stats[key] = {"title": title, "chars": 0, "passages": 0}
            ordered_keys.append(key)
        stats[key]["chars"] += len(str(row.get("text") or ""))
        stats[key]["passages"] += 1
    has_real_chapter = any(
        item["chars"] >= SUMMARY_CHAPTER_MIN_CHARS and item["passages"] >= SUMMARY_CHAPTER_MIN_PASSAGES
        for item in stats.values()
    )
    chapters: list[str] = []
    for key in ordered_keys:
        item = stats[key]
        if has_real_chapter and (
            item["chars"] < SUMMARY_CHAPTER_MIN_CHARS or item["passages"] < SUMMARY_CHAPTER_MIN_PASSAGES
        ):
            continue
        chapters.append(item["title"])
    return chapters


def batched(items: list[str], size: int = CHAPTER_BATCH_SIZE) -> list[list[str]]:
    if size < 1:
        raise ValueError("batch size must be positive")
    return [items[index:index + size] for index in range(0, len(items), size)]


def collect_corpus_quotes(payload: dict[str, Any]) -> list[dict[str, Any]]:
    quotes = []
    if payload.get("corpus_main_plotline"):
        quotes.append({
            "owner": "corpus:main",
            "quote": payload["corpus_main_plotline"]["quote"],
            "document": None,
            "field": "quote",
        })
    for index, subplot in enumerate(payload.get("corpus_subplots") or []):
        quotes.append({
            "owner": f"corpus:subplot:{index}",
            "quote": subplot["quote"],
            "document": None,
            "field": "quote",
        })
    for index, reversal in enumerate(payload.get("corpus_reversals") or []):
        quotes.append({
            "owner": f"corpus:reversal:{index}:premise",
            "quote": reversal["premise_quote"],
            "document": None,
            "field": "premise_quote",
        })
        quotes.append({
            "owner": f"corpus:reversal:{index}:resolution",
            "quote": reversal["resolution_quote"],
            "document": None,
            "field": "resolution_quote",
        })
    return quotes


def collect_summary_quotes(document: dict[str, Any]) -> list[dict[str, Any]]:
    quotes = [{"owner": document["id"], "quote": document["quote"], "document": document["title"], "field": "quote"}]
    if document.get("main_plotline"):
        quotes.append({
            "owner": f"{document['id']}:main",
            "quote": document["main_plotline"]["quote"],
            "document": document["title"],
            "field": "quote",
        })
    for index, subplot in enumerate(document.get("subplots") or []):
        quotes.append({
            "owner": f"{document['id']}:subplot:{index}",
            "quote": subplot["quote"],
            "document": document["title"],
            "field": "quote",
        })
    for index, reversal in enumerate(document.get("reversals") or []):
        quotes.append({
            "owner": f"{document['id']}:reversal:{index}:premise",
            "quote": reversal["premise_quote"],
            "document": document["title"],
            "field": "premise_quote",
        })
        quotes.append({
            "owner": f"{document['id']}:reversal:{index}:resolution",
            "quote": reversal["resolution_quote"],
            "document": document["title"],
            "field": "resolution_quote",
        })
    for chapter in document.get("chapters") or []:
        quotes.append({
            "owner": chapter["id"],
            "quote": chapter["quote"],
            "document": document["title"],
            "field": "quote",
        })
        for scene in chapter.get("scenes") or []:
            quotes.append({
                "owner": scene["id"],
                "quote": scene["quote"],
                "document": document["title"],
                "field": "quote",
            })
    return quotes


def collect_chapter_batch_quotes(chapters: list[dict[str, Any]], document_title: str) -> list[dict[str, Any]]:
    quotes = []
    for chapter in chapters:
        quotes.append({
            "owner": chapter["id"],
            "quote": chapter["quote"],
            "document": document_title,
            "field": "quote",
        })
        for scene in chapter.get("scenes") or []:
            quotes.append({
                "owner": scene["id"],
                "quote": scene["quote"],
                "document": document_title,
                "field": "quote",
            })
    return quotes


def _inventory(
    sources: dict[str, dict[str, Any]],
    document_texts: dict[str, str] | None = None,
) -> dict[str, dict[str, Any]]:
    if isinstance(sources, dict):
        sample = next(iter(sources.values()), None)
        if sample is not None and "_folded" in sample:
            return sources
    raw = source_inventory(sources.values() if isinstance(sources, dict) else sources)
    return prepare_inventory(raw, document_texts=document_texts)


def ground_quote_items(
    items: list[dict[str, Any]],
    sources: dict[str, dict[str, Any]],
    *,
    workers: int | None = None,
    document_texts: dict[str, str] | None = None,
) -> list[dict[str, Any]]:
    inventory = _inventory(sources, document_texts=document_texts)
    grounded = _ground_quote_items(items, inventory, workers=workers)
    results = []
    for item in grounded:
        row = dict(item)
        wanted = item.get("document")
        if row.get("status") == "matched" and wanted:
            span_doc = _document_title(inventory[row["span"]["passage_id"]])
            if _norm_title(span_doc) != _norm_title(wanted):
                row = {
                    **item,
                    "status": "mismatched",
                    "error": DOCUMENT_MISMATCH,
                    "quote": item["quote"],
                    "document": wanted,
                    "candidates": row.get("candidates") or [],
                }
        results.append(row)
    return results


def honest_quote_match_rate(report: dict[str, Any]) -> float:
    total = int(report.get("total_quotes") or 0)
    matched = int(report.get("matched_quotes") or 0)
    return (matched / total) if total else 0.0


def ground_quote_list(
    quotes: list[dict[str, Any]],
    sources: dict[str, dict[str, Any]],
    *,
    workers: int | None = None,
    document_texts: dict[str, str] | None = None,
) -> dict[str, Any]:
    items = [
        {
            "index": index,
            "quote": item["quote"],
            "document": item.get("document"),
            "owner": item.get("owner"),
            "field": item.get("field") or "quote",
        }
        for index, item in enumerate(quotes)
    ]
    grounded = ground_quote_items(items, sources, workers=workers, document_texts=document_texts)
    grounded.sort(key=lambda row: row["index"])
    matched = sum(1 for row in grounded if row.get("status") == "matched")
    total = len(grounded)
    return {
        "quotes": grounded,
        "total_quotes": total,
        "matched_quotes": matched,
        "quote_match_rate": (matched / total) if total else 0.0,
    }


def repairable_quotes(report: dict[str, Any]) -> bool:
    total = int(report.get("total_quotes") or 0)
    matched = int(report.get("matched_quotes") or 0)
    if float(report.get("quote_match_rate") or 0.0) >= QUOTE_MATCH_GATE:
        return False
    return total > 0 and matched * 2 >= total


def failed_grounding_quotes(report: dict[str, Any]) -> list[dict[str, Any]]:
    failed = []
    for row in report.get("quotes") or []:
        if row.get("status") == "matched":
            continue
        reason = DOCUMENT_MISMATCH if row.get("error") == DOCUMENT_MISMATCH else QUOTE_MISMATCH
        failed.append({
            "owner": row.get("owner"),
            "quote": row.get("quote"),
            "reason": reason,
            "document": row.get("document"),
        })
    return failed


def apply_quote_repairs(payload: dict[str, Any], repairs: list[dict[str, Any]], quotes: list[dict[str, Any]]) -> dict[str, Any]:
    updated = json.loads(json.dumps(payload))
    repair_by_owner = {item["owner"]: item["quote"] for item in repairs}
    owner_fields = {item["owner"]: item for item in quotes}

    def set_quote(owner: str, container: dict[str, Any], field: str) -> None:
        if owner in repair_by_owner:
            container[field] = repair_by_owner[owner]

    if "corpus_main_plotline" in updated:
        set_quote("corpus:main", updated["corpus_main_plotline"], "quote")
        for index, subplot in enumerate(updated.get("corpus_subplots") or []):
            set_quote(f"corpus:subplot:{index}", subplot, "quote")
        for index, reversal in enumerate(updated.get("corpus_reversals") or []):
            set_quote(f"corpus:reversal:{index}:premise", reversal, "premise_quote")
            set_quote(f"corpus:reversal:{index}:resolution", reversal, "resolution_quote")
    if updated.get("id") and updated.get("title") and "quote" in updated:
        document_id = updated["id"]
        set_quote(document_id, updated, "quote")
        if updated.get("main_plotline"):
            set_quote(f"{document_id}:main", updated["main_plotline"], "quote")
        for index, subplot in enumerate(updated.get("subplots") or []):
            set_quote(f"{document_id}:subplot:{index}", subplot, "quote")
        for index, reversal in enumerate(updated.get("reversals") or []):
            set_quote(f"{document_id}:reversal:{index}:premise", reversal, "premise_quote")
            set_quote(f"{document_id}:reversal:{index}:resolution", reversal, "resolution_quote")
    for chapter in updated.get("chapters") or []:
        set_quote(chapter.get("id"), chapter, "quote")
        for scene in chapter.get("scenes") or []:
            set_quote(scene.get("id"), scene, "quote")
    if repair_by_owner and not any(owner in owner_fields for owner in repair_by_owner):
        raise IncompleteWindow("repair payload did not match any failed quote owners")
    return updated


def _members_for(quote_row: dict[str, Any] | None) -> list[str]:
    if quote_row and quote_row.get("status") == "matched":
        return [quote_row["span"]["passage_id"]]
    return []


def _attach_members(payload: dict[str, Any], grounded_quotes: list[dict[str, Any]]) -> dict[str, Any]:
    attached = json.loads(json.dumps(payload))
    by_owner = {row.get("owner"): row for row in grounded_quotes}

    def members(owner: str) -> list[str]:
        return _members_for(by_owner.get(owner))

    if attached.get("corpus_main_plotline"):
        attached["corpus_main_plotline"]["members"] = members("corpus:main")
        for index, subplot in enumerate(attached.get("corpus_subplots") or []):
            subplot["members"] = members(f"corpus:subplot:{index}")
        for index, reversal in enumerate(attached.get("corpus_reversals") or []):
            reversal["premise_members"] = members(f"corpus:reversal:{index}:premise")
            reversal["resolution_members"] = members(f"corpus:reversal:{index}:resolution")
            reversal["members"] = list(dict.fromkeys(reversal["premise_members"] + reversal["resolution_members"]))
    if attached.get("id") and "quote" in attached:
        document_id = attached["id"]
        attached["members"] = members(document_id)
        if attached.get("main_plotline"):
            attached["main_plotline"]["members"] = members(f"{document_id}:main")
        for index, subplot in enumerate(attached.get("subplots") or []):
            subplot["members"] = members(f"{document_id}:subplot:{index}")
        for index, reversal in enumerate(attached.get("reversals") or []):
            reversal["premise_members"] = members(f"{document_id}:reversal:{index}:premise")
            reversal["resolution_members"] = members(f"{document_id}:reversal:{index}:resolution")
            reversal["members"] = list(dict.fromkeys(reversal["premise_members"] + reversal["resolution_members"]))
        for chapter in attached.get("chapters") or []:
            chapter["members"] = members(chapter["id"])
            for scene in chapter.get("scenes") or []:
                scene["members"] = members(scene["id"])
    return attached


def ground_document_summary(
    document: dict[str, Any],
    sources: dict[str, dict[str, Any]],
    *,
    workers: int | None = None,
) -> dict[str, Any]:
    quotes = collect_summary_quotes(document)
    report = ground_quote_list(quotes, sources, workers=workers)
    grounded = _attach_members(document, report["quotes"])
    scenes = []
    for chapter in grounded.get("chapters") or []:
        for scene in chapter.get("scenes") or []:
            scenes.append({
                "id": scene["id"],
                "title": scene["title"],
                "summary": scene["summary"],
                "quote": scene["quote"],
                "members": scene.get("members") or [],
                "document": grounded["title"],
                "chapter": chapter["title"],
            })
    return {
        "document": grounded,
        "scenes": scenes,
        "quotes": report["quotes"],
        "total_quotes": report["total_quotes"],
        "matched_quotes": report["matched_quotes"],
        "quote_match_rate": report["quote_match_rate"],
    }


def scene_collection_name(collection: str, build_id: str) -> str:
    token = str(build_id).strip()
    if not token:
        raise ValueError("build_id must not be empty")
    return f"{collection}_{SCENE_COLLECTION_PREFIX}_{token}"


def assemble_hierarchy(corpus_payload: dict[str, Any] | None, documents: list[dict[str, Any]]) -> dict[str, Any]:
    hierarchy = {"documents": documents}
    if corpus_payload:
        hierarchy.update(corpus_payload)
    return hierarchy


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


def _gate_error(report: dict[str, Any]) -> str:
    misses = [
        row.get("quote")
        for row in report.get("quotes") or []
        if row.get("status") != "matched"
    ][:3]
    return (
        "summary quotes must be verbatim spans from the requested document when a document is named; "
        f"quote_match_rate={report['quote_match_rate']:.3f}; misses={misses}"
    )


def run_summary_call(
    *,
    target_key: str,
    user_prompt: str,
    ledger_path: Path,
    system_prompt: str,
    client,
    validator,
    max_attempts: int,
    live_path: Path,
    raw_dir: Path,
    quotes_from_payload,
    sources: dict[str, dict[str, Any]] | None = None,
    document: dict[str, str] | None = None,
    source_text: str | None = None,
) -> dict[str, Any]:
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
    document_title = document["title"] if document else None
    for attempt in range(start, max_attempts + 1):
        messages = teacher_messages(
            system_prompt,
            user_prompt,
            last_error if attempt > 1 else None,
            retry_context={"instruction": SUMMARY_RETRY_INSTRUCTION},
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
            cleaned = validator(parse_summary_json(raw_content))
            assert_no_stray_scripts(cleaned, source_text, field="summary")
            pre_repair_report = None
            if sources is not None:
                quotes = quotes_from_payload(cleaned)
                report = ground_quote_list(quotes, sources)
                report["quote_match_rate"] = honest_quote_match_rate(report)
                pre_repair_report = {
                    "quote_match_rate": report["quote_match_rate"],
                    "total_quotes": report["total_quotes"],
                    "matched_quotes": report["matched_quotes"],
                }
                if report["quote_match_rate"] < QUOTE_MATCH_GATE:
                    if not repairable_quotes(report):
                        raise IncompleteWindow(_gate_error(report))
                    failed = failed_grounding_quotes(report)
                    repair_prompt = summary_repair_prompt(
                        failed,
                        document_title=document_title,
                        opening_excerpt=(document or {}).get("opening_excerpt"),
                        closing_excerpt=(document or {}).get("closing_excerpt"),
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
                        "failed_quotes": len(failed),
                        "quote_match_rate": report["quote_match_rate"],
                        "total_quotes": report["total_quotes"],
                        "matched_quotes": report["matched_quotes"],
                    })
                    _append_live_header(live_path, f"{target_key} attempt {attempt} repair")
                    repair_response = _call_teacher(client, repair_messages, live_path)
                    repair_content = message_content(repair_response)
                    raw_dir.mkdir(parents=True, exist_ok=True)
                    repair_raw = raw_dir / f"{safe_target_filename(target_key)}-attempt{attempt}-repair.txt"
                    repair_raw.write_text(repair_content, encoding="utf-8")
                    repair_reasoning = message_reasoning_content(repair_response)
                    if repair_reasoning:
                        (raw_dir / f"{safe_target_filename(target_key)}-attempt{attempt}-repair.reasoning.txt").write_text(
                            repair_reasoning,
                            encoding="utf-8",
                        )
                    repaired = validate_repair_payload(parse_summary_json(repair_content))
                    cleaned = validator(apply_quote_repairs(cleaned, repaired["repairs"], quotes))
                    assert_no_stray_scripts(cleaned, source_text, field="summary")
                    quotes = quotes_from_payload(cleaned)
                    report = ground_quote_list(quotes, sources)
                    report["quote_match_rate"] = honest_quote_match_rate(report)
                    if report["quote_match_rate"] < QUOTE_MATCH_GATE:
                        raise IncompleteWindow(_gate_error(report))
            row = {
                "target_key": target_key,
                "prompt_sha256": prompt_digest,
                "system_prompt_sha256": prefix_sha256(system_prompt),
                "attempt": attempt,
                "status": "success",
                "payload": cleaned,
                "raw_path": str(raw_file),
            }
            if pre_repair_report is not None:
                row["pre_repair_quote_match_rate"] = pre_repair_report["quote_match_rate"]
                row["pre_repair_total_quotes"] = pre_repair_report["total_quotes"]
                row["pre_repair_matched_quotes"] = pre_repair_report["matched_quotes"]
                row["quote_match_rate"] = report["quote_match_rate"]
                row["total_quotes"] = report["total_quotes"]
                row["matched_quotes"] = report["matched_quotes"]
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


def _assign_chapter_ids(document_id: str, chapters: list[dict[str, Any]]) -> list[dict[str, Any]]:
    assigned = []
    for index, chapter in enumerate(chapters, start=1):
        chapter_id = f"{document_id}-ch-{index}"
        scenes = []
        for scene_index, scene in enumerate(chapter.get("scenes") or [], start=1):
            scenes.append({**scene, "id": f"{chapter_id}-sc-{scene_index}"})
        assigned.append({**chapter, "id": chapter_id, "scenes": _dedupe_nodes(scenes)})
    return _dedupe_nodes(assigned)


def parse_only_chapters(value: str | list[str] | None) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        items = [part.strip() for part in value.split(",") if part.strip()]
    else:
        items = [str(part).strip() for part in value if str(part).strip()]
    return items


def chapter_matches_selector(title: str, selectors: list[str]) -> bool:
    wanted = normalize_summary_text(title)
    for selector in selectors:
        folded = normalize_summary_text(selector)
        if not folded:
            continue
        if wanted == folded or folded in wanted or wanted in folded:
            return True
        range_match = re.fullmatch(r"(\d+)\s*-\s*(\d+)", selector.strip())
        if range_match:
            start, end = int(range_match.group(1)), int(range_match.group(2))
            numbers = [int(item) for item in re.findall(r"\d+", title)]
            if numbers and start <= numbers[-1] <= end:
                return True
        if selector.strip().isdigit():
            numbers = [int(item) for item in re.findall(r"\d+", title)]
            if numbers and numbers[-1] == int(selector.strip()):
                return True
    return False


def load_reuse_document(path: Path, document_title: str) -> dict[str, Any]:
    payload = json.loads(Path(path).read_text(encoding="utf-8"))
    documents = payload.get("documents") if isinstance(payload, dict) else payload
    if isinstance(payload, dict) and payload.get("title") and not documents:
        documents = [payload]
    if not isinstance(documents, list):
        raise ValueError(f"reuse hierarchy has no documents: {path}")
    wanted = _norm_title(document_title)
    for document in documents:
        if isinstance(document, dict) and _norm_title(document.get("title")) == wanted:
            return document
    raise ValueError(f"reuse hierarchy does not contain document {document_title}")


def run_summaries(
    *,
    corpus_dir: Path,
    ledger_path: Path,
    client,
    system_instruction: str | None = None,
    max_attempts: int = SUMMARY_MAX_ATTEMPTS,
    live_path: Path | None = None,
    raw_dir: Path | None = None,
    sources: dict[str, dict[str, Any]] | None = None,
    document_title: str | None = None,
    document_index: int | None = None,
    per_document: bool = False,
    only_chapters: list[str] | None = None,
    reuse_hierarchy: Path | None = None,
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
    prefixes = []
    summary: dict[str, Any] | None = None
    shared_prompt = None
    corpus_row = None
    source_texts = attach_document_texts(sources, corpus_dir)
    corpus_source_text = "\n".join(source_texts.values())
    selected_chapters = parse_only_chapters(only_chapters)
    if selected_chapters and reuse_hierarchy is None:
        raise ValueError("only_chapters requires reuse_hierarchy")
    if not use_per_document:
        shared_prompt, summary = corpus_system_prefix(corpus_dir, system_instruction=system_instruction)
        corpus_row = run_summary_call(
            target_key="summaries:corpus",
            user_prompt=corpus_user_prompt(),
            ledger_path=ledger_path,
            system_prompt=shared_prompt,
            client=client,
            validator=validate_corpus_summary,
            max_attempts=max_attempts,
            live_path=resolved_live_path,
            raw_dir=resolved_raw_dir,
            quotes_from_payload=collect_corpus_quotes,
            sources=sources,
            source_text=corpus_source_text,
        )
    document_rows = []
    for document in selected:
        if use_per_document:
            system_prompt, summary = single_document_system_prefix(
                corpus_dir,
                document["title"],
                system_instruction=system_instruction,
            )
        else:
            system_prompt = shared_prompt
        prefixes.append({
            "title": document["title"],
            "system_prompt_sha256": prefix_sha256(system_prompt),
        })
        title = document["title"]
        source_text = source_texts.get(title)
        inventory_chapters = list_document_chapters(sources, title) if sources is not None else []
        include_outline = not inventory_chapters
        reused = load_reuse_document(reuse_hierarchy, title) if reuse_hierarchy is not None else None
        if reused is not None and selected_chapters:
            macro_payload = {
                key: value for key, value in reused.items()
                if key != "chapters"
            }
            macro_row = {
                "target_key": f"summaries:document:{title}:macro",
                "status": "reused",
                "payload": validate_document_macro(macro_payload, title, require_chapter_outline=False),
            }
        else:
            macro_row = run_summary_call(
                target_key=f"summaries:document:{title}:macro",
                user_prompt=summary_user_prompt(
                    title,
                    opening_excerpt=document.get("opening_excerpt"),
                    closing_excerpt=document.get("closing_excerpt"),
                    include_chapter_outline=include_outline,
                ),
                ledger_path=ledger_path,
                system_prompt=system_prompt,
                client=client,
                validator=lambda payload, doc_title=title, outline=include_outline: validate_document_macro(
                    payload, doc_title, require_chapter_outline=outline
                ),
                max_attempts=max_attempts,
                live_path=resolved_live_path,
                raw_dir=resolved_raw_dir,
                quotes_from_payload=collect_summary_quotes,
                sources=sources,
                document=document,
                source_text=source_text,
            )
        chapter_titles = inventory_chapters or [chapter["title"] for chapter in macro_row["payload"].get("chapters") or []]
        if not chapter_titles and reused is not None:
            chapter_titles = [chapter["title"] for chapter in reused.get("chapters") or []]
        if not chapter_titles:
            raise IncompleteWindow(f"{title} chapter outline was empty")
        reused_by_title = {
            normalize_summary_text(chapter.get("title")): chapter
            for chapter in (reused.get("chapters") or [])
            if isinstance(chapter, dict)
        } if reused is not None else {}
        extract_titles = [
            chapter_title for chapter_title in chapter_titles
            if not selected_chapters or chapter_matches_selector(chapter_title, selected_chapters)
        ]
        assembled_chapters = []
        batch_rows = []
        extracted_by_title: dict[str, dict[str, Any]] = {}
        for batch_index, chapter_batch in enumerate(batched(extract_titles), start=1):
            batch_row = run_summary_call(
                target_key=f"summaries:document:{title}:scenes:{batch_index}",
                user_prompt=chapter_scene_batch_prompt(
                    title,
                    chapter_batch,
                    opening_excerpt=document.get("opening_excerpt"),
                    closing_excerpt=document.get("closing_excerpt"),
                ),
                ledger_path=ledger_path,
                system_prompt=system_prompt,
                client=client,
                validator=lambda payload, titles=chapter_batch: validate_chapter_scene_batch(payload, titles),
                max_attempts=max_attempts,
                live_path=resolved_live_path,
                raw_dir=resolved_raw_dir,
                quotes_from_payload=lambda payload, doc_title=title: collect_chapter_batch_quotes(
                    payload.get("chapters") or [], doc_title
                ),
                sources=sources,
                document=document,
                source_text=source_text,
            )
            batch_rows.append(batch_row)
            for chapter in batch_row["payload"]["chapters"]:
                extracted_by_title[normalize_summary_text(chapter["title"])] = chapter
        for chapter_title in chapter_titles:
            key = normalize_summary_text(chapter_title)
            if key in extracted_by_title:
                assembled_chapters.append(extracted_by_title[key])
                continue
            reused_chapter = reused_by_title.get(key)
            if reused_chapter is None:
                raise IncompleteWindow(f"missing reused chapter {chapter_title}")
            assembled_chapters.append({
                "id": reused_chapter.get("id"),
                "title": reused_chapter.get("title") or chapter_title,
                "summary": reused_chapter.get("summary"),
                "quote": reused_chapter.get("quote"),
                "scenes": [
                    {
                        "id": scene.get("id"),
                        "title": scene.get("title"),
                        "summary": scene.get("summary"),
                        "quote": scene.get("quote"),
                    }
                    for scene in reused_chapter.get("scenes") or []
                ],
            })
        assembled = dict(macro_row["payload"])
        assembled["id"] = assembled.get("id") or slug_id(title, "document")
        assembled["chapters"] = _assign_chapter_ids(assembled["id"], assembled_chapters)
        assembled = validate_document_summary(assembled, title)
        if selected_chapters and reuse_hierarchy is None:
            raise ValueError("only_chapters requires reuse_hierarchy")
        assert_no_stray_scripts(assembled, source_text, field="summary")
        document_rows.append({
            **macro_row,
            "target_key": f"summaries:document:{title}",
            "payload": assembled,
            "macro_row": macro_row,
            "batch_rows": batch_rows,
        })
    return {
        "system_prompt_sha256": (summary or {}).get("system_prompt_sha256"),
        "corpus": summary,
        "documents_meta": selected,
        "corpus_row": corpus_row,
        "document_rows": document_rows,
        "live_path": str(resolved_live_path),
        "raw_dir": str(resolved_raw_dir),
        "per_document": use_per_document,
        "document_prefixes": prefixes,
    }


def load_hierarchy_documents(paths: list[Path]) -> list[dict[str, Any]]:
    documents = []
    for path in paths:
        payload = json.loads(Path(path).read_text(encoding="utf-8"))
        if isinstance(payload, dict) and isinstance(payload.get("documents"), list):
            documents.extend(row for row in payload["documents"] if isinstance(row, dict))
        elif isinstance(payload, dict) and payload.get("title"):
            documents.append(payload)
        elif isinstance(payload, list):
            documents.extend(row for row in payload if isinstance(row, dict))
        else:
            raise ValueError(f"hierarchy input has no documents: {path}")
    return documents


def merge_document_hierarchies(
    *,
    corpus_dir: Path,
    hierarchy_paths: list[Path],
    corpus_payload: dict[str, Any] | None = None,
) -> dict[str, Any]:
    documents = list_corpus_documents(corpus_dir)
    loaded = load_hierarchy_documents(hierarchy_paths)
    by_title = {_norm_title(row.get("title")): row for row in loaded}
    ordered = []
    for document in documents:
        match = by_title.get(_norm_title(document["title"]))
        if match is None:
            continue
        cleaned = validate_document_summary(match, document["title"])
        ordered.append(cleaned)
    if len(ordered) != len(documents) and len(hierarchy_paths) >= len(documents):
        missing = [
            document["title"]
            for document in documents
            if _norm_title(document["title"]) not in {_norm_title(row.get("title")) for row in ordered}
        ]
        raise ValueError(f"missing per-document hierarchy outputs for: {missing}")
    titles = [normalize_summary_text(row.get("title")) for row in ordered]
    if len(titles) != len(set(titles)):
        raise ValueError("merged hierarchy contains duplicate documents")
    chapter_ids = []
    scene_ids = []
    for document in ordered:
        for chapter in document.get("chapters") or []:
            chapter_ids.append(chapter.get("id"))
            for scene in chapter.get("scenes") or []:
                scene_ids.append(scene.get("id"))
    if len(chapter_ids) != len(set(chapter_ids)):
        raise ValueError("merged hierarchy contains duplicate chapters")
    if len(scene_ids) != len(set(scene_ids)):
        raise ValueError("merged hierarchy contains duplicate scenes")
    corpus_clean = validate_corpus_summary(corpus_payload) if corpus_payload else None
    return {
        "corpus_row": {"payload": corpus_clean} if corpus_clean else None,
        "document_rows": [{"payload": document} for document in ordered],
        "per_document": True,
        "merged": True,
        "system_prompt_sha256": None,
    }


def synthesize_corpus_arcs(
    *,
    documents: list[dict[str, Any]],
    ledger_path: Path,
    client,
    max_attempts: int = SUMMARY_MAX_ATTEMPTS,
    live_path: Path | None = None,
    raw_dir: Path | None = None,
    sources: dict[str, dict[str, Any]] | None = None,
    source_text: str | None = None,
) -> dict[str, Any]:
    resolved_live_path = Path(live_path) if live_path is not None else Path(ledger_path).parent / LIVE_STREAM_NAME
    resolved_raw_dir = Path(raw_dir) if raw_dir is not None else Path(ledger_path).parent / "raw"
    system_prompt = (
        "Synthesize corpus-level narrative arcs from the verified per-document summaries. "
        "Use only the provided summaries and quotes. Return valid JSON and nothing else."
    )
    return run_summary_call(
        target_key="summaries:corpus-arcs",
        user_prompt=corpus_arcs_from_summaries_prompt(documents),
        ledger_path=ledger_path,
        system_prompt=system_prompt,
        client=client,
        validator=validate_corpus_summary,
        max_attempts=max_attempts,
        live_path=resolved_live_path,
        raw_dir=resolved_raw_dir,
        quotes_from_payload=collect_corpus_quotes,
        sources=sources,
        source_text=source_text,
    )


def write_summary_outputs(
    output_dir: Path,
    extracted: dict[str, Any],
    sources: dict[str, dict[str, Any]] | None = None,
    *,
    collection: str = "passages",
    build_id: str = "pending",
    workers: int | None = None,
) -> dict[str, Any]:
    output_dir.mkdir(parents=True, exist_ok=True)
    write_json(output_dir / "summaries-raw.json", extracted)
    documents = [row["payload"] for row in extracted["document_rows"]]
    corpus_row = extracted.get("corpus_row")
    corpus_payload = corpus_row["payload"] if isinstance(corpus_row, dict) else None
    hierarchy = assemble_hierarchy(corpus_payload, documents)
    if sources is None:
        write_json(output_dir / "hierarchy.json", hierarchy)
        return {"hierarchy": hierarchy, "qdrant_write": False}
    if corpus_payload:
        corpus_report = ground_quote_list(collect_corpus_quotes(corpus_payload), sources, workers=workers)
        grounded_corpus = _attach_members(corpus_payload, corpus_report["quotes"])
        total = corpus_report["total_quotes"]
        matched = corpus_report["matched_quotes"]
    else:
        grounded_corpus = None
        total = 0
        matched = 0
    grounded_docs = []
    scenes = []
    for document in documents:
        grounded = ground_document_summary(document, sources, workers=workers)
        grounded_docs.append(grounded["document"])
        scenes.extend(grounded["scenes"])
        total += grounded["total_quotes"]
        matched += grounded["matched_quotes"]
    hierarchy = assemble_hierarchy(grounded_corpus, grounded_docs)
    rate = (matched / total) if total else 0.0
    scene_records = [scene for scene in scenes if scene["members"]]
    report = {
        "validation": VALIDATION_VERSION,
        "total_quotes": total,
        "matched_quotes": matched,
        "quote_match_rate": rate,
        "gate": QUOTE_MATCH_GATE,
        "passed": rate >= QUOTE_MATCH_GATE and bool(scene_records),
        "scene_collection": scene_collection_name(collection, build_id),
        "existing_collections_untouched": True,
        "qdrant_write": False,
        "scene_count": len(scene_records),
    }
    write_json(output_dir / "hierarchy.json", hierarchy)
    write_json(output_dir / "summaries-gate.json", report)
    (output_dir / "scenes.jsonl").write_text(
        "".join(canonical_json(scene) + "\n" for scene in scene_records),
        encoding="utf-8",
    )
    return report


def attach_document_texts(
    sources: dict[str, dict[str, Any]] | None,
    corpus_dir: Path,
) -> dict[str, str]:
    try:
        source_texts = document_source_texts(corpus_dir)
    except (FileNotFoundError, ValueError, OSError):
        return {}
    if sources:
        for row in sources.values():
            title = str(row.get("book") or row.get("document") or "").strip()
            if title in source_texts:
                row["document_text"] = source_texts[title]
    return source_texts


def default_corpus_dir() -> Path:
    return Path(corpus_config().books)


def cli(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Teacher hierarchical summary extractor.")
    parser.add_argument("--corpus-dir", type=Path, default=None)
    parser.add_argument("--ledger-dir", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--passages", type=Path, required=True, help="Read-only passage inventory JSON")
    parser.add_argument("--collection", default="passages")
    parser.add_argument("--build-id", default="pending")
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
        help="Use a single-document system prefix and skip the corpus-level call",
    )
    parser.add_argument(
        "--stream",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="Stream SSE tokens from llama-server to summaries-live-stream.txt (use --no-stream to disable)",
    )
    parser.add_argument("--restore-slot", action="store_true")
    parser.add_argument("--max-attempts", type=int, default=SUMMARY_MAX_ATTEMPTS)
    parser.add_argument("--confirm-inference", action="store_true")
    parser.add_argument(
        "--only-chapters",
        default=None,
        help="Comma-separated chapter titles or numeric ranges to re-extract",
    )
    parser.add_argument(
        "--reuse-hierarchy",
        type=Path,
        default=None,
        help="Existing verified per-document hierarchy JSON used with --only-chapters",
    )
    parser.add_argument(
        "--synthesize-corpus-arcs",
        nargs="+",
        type=Path,
        help="Verified per-document hierarchy JSON files used to synthesize corpus arcs",
    )
    parser.add_argument(
        "--merge-hierarchies",
        nargs="+",
        type=Path,
        help="Per-document hierarchy JSON files to merge in corpus order",
    )
    parser.add_argument(
        "--corpus-arcs",
        type=Path,
        default=None,
        help="Synthesized corpus-arcs JSON used when merging hierarchies",
    )
    args = parser.parse_args(argv)
    corpus_dir = args.corpus_dir or default_corpus_dir()
    if args.merge_hierarchies:
        inventory = load_passages_file(args.passages)
        attach_document_texts(inventory["sources"], corpus_dir)
        corpus_payload = None
        if args.corpus_arcs is not None:
            loaded = json.loads(Path(args.corpus_arcs).read_text(encoding="utf-8"))
            corpus_payload = loaded.get("payload") if isinstance(loaded, dict) and "corpus_main_plotline" not in loaded else loaded
            if isinstance(corpus_payload, dict) and "payload" in corpus_payload and "corpus_main_plotline" not in corpus_payload:
                corpus_payload = corpus_payload["payload"]
        extracted = merge_document_hierarchies(
            corpus_dir=corpus_dir,
            hierarchy_paths=args.merge_hierarchies,
            corpus_payload=corpus_payload,
        )
        report = write_summary_outputs(
            args.output_dir,
            extracted,
            inventory["sources"],
            collection=inventory.get("collection") or args.collection,
            build_id=args.build_id,
        )
        print(json.dumps({
            "documents": len(extracted["document_rows"]),
            "quote_match_rate": report.get("quote_match_rate"),
            "passed": report.get("passed"),
            "merged": True,
            "qdrant_write": False,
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
    if args.synthesize_corpus_arcs:
        frozen_prefix = False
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
    attach_document_texts(inventory["sources"], corpus_dir)
    if args.synthesize_corpus_arcs:
        documents = load_hierarchy_documents(args.synthesize_corpus_arcs)
        source_text = "\n".join(document_source_texts(corpus_dir).values())
        corpus_row = synthesize_corpus_arcs(
            documents=documents,
            ledger_path=args.ledger_dir / "summaries.jsonl",
            client=client,
            max_attempts=args.max_attempts,
            live_path=args.ledger_dir / LIVE_STREAM_NAME,
            raw_dir=args.ledger_dir / "raw",
            sources=inventory["sources"],
            source_text=source_text,
        )
        args.output_dir.mkdir(parents=True, exist_ok=True)
        write_json(args.output_dir / "corpus-arcs.json", corpus_row["payload"])
        report = ground_quote_list(collect_corpus_quotes(corpus_row["payload"]), inventory["sources"])
        print(json.dumps({
            "quote_match_rate": report["quote_match_rate"],
            "passed": report["quote_match_rate"] >= QUOTE_MATCH_GATE,
            "synthesized": True,
        }))
        return 0 if report["quote_match_rate"] >= QUOTE_MATCH_GATE else 1
    extracted = run_summaries(
        corpus_dir=corpus_dir,
        ledger_path=args.ledger_dir / "summaries.jsonl",
        client=client,
        max_attempts=args.max_attempts,
        live_path=args.ledger_dir / LIVE_STREAM_NAME,
        raw_dir=args.ledger_dir / "raw",
        sources=inventory["sources"],
        document_title=args.document,
        document_index=args.document_index,
        per_document=args.per_document,
        only_chapters=parse_only_chapters(args.only_chapters),
        reuse_hierarchy=args.reuse_hierarchy,
    )
    report = write_summary_outputs(
        args.output_dir,
        extracted,
        inventory["sources"],
        collection=inventory.get("collection") or args.collection,
        build_id=args.build_id,
    )
    print(json.dumps({
        "documents": len(extracted["document_rows"]),
        "system_prompt_sha256": extracted["system_prompt_sha256"],
        "quote_match_rate": report.get("quote_match_rate"),
        "passed": report.get("passed"),
        "qdrant_write": False,
    }))
    return 0 if report.get("passed") else 1


if __name__ == "__main__":
    raise SystemExit(cli())
