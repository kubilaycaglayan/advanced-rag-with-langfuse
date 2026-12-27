"""Pass 1/2 teacher extractor with a frozen corpus prefix and resumable JSONL ledgers."""
from __future__ import annotations

import argparse
import hashlib
import inspect
import json
import os
from pathlib import Path
import re
from typing import Any, Callable

import requests

from app.entity_cards.build import append, read_rows
from app.entity_cards.contract import CLASSES
from app.entity_cards.teacher_prompts import (
    CLAIM_TOPICS,
    ENTITY_QUOTE_WORD_MAX,
    EPISTEMIC_STATUSES,
    PASS1_PER_DOCUMENT_CLASS_LIMITS,
    pass1_user_prompt,
    pass2_user_prompt,
    retry_user_prompt,
)
from app.entity_cards.validation import IncompleteWindow, parse_response
from app.experiments.full_corpus_baseline import extract_epub_text, load_corpus_prompt
from app.identity import canonical_json

DEFAULT_LLAMA_SERVER_URL = "http://127.0.0.1:11437"
DEFAULT_TEACHER_MODEL = "qwen4:35b-a3b"
DEFAULT_SLOT_FILENAME = "qwen4-35b-a3b-corpus-slot0-nothink.bin"
MAX_ATTEMPTS = 3
QUOTE_WORD_MIN = 3
QUOTE_WORD_MAX = 40
# Timeline and legacy full-corpus entity cards keep QUOTE_WORD_MAX=40.
# Per-document entity-card validation accepts verbatim spans up to 80 words.
# qwen4exp's jinja template injects a reasoning-effort system line BEFORE the
# caller system message. The Stage 1 no-thinking MTP freeze sets
# chat_template_kwargs={"enable_thinking": False}, so effort is "off". Omitting
# enable_thinking or enabling thinking rewrites that prefix and misses KV.
FREEZE_REASONING_EFFORT = "off"
FREEZE_THINK_DEFAULTS = (None, "", "default", "freeze", "off", "false", "0", "none", False)
THINK_OFF_VALUES = (False, "false", "off", "none", "0")
THINK_ON_VALUES = (True, "true", "on", "high", "low", "medium", "xhigh", "1")


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def corpus_system_prefix(corpus_dir: Path, *, system_instruction: str | None = None) -> tuple[str, dict[str, Any]]:
    """Reuse the Stage 1 corpus prompt so messages[0] stays byte-identical."""
    kwargs = {}
    if system_instruction is not None:
        kwargs["system_instruction"] = system_instruction
    return load_corpus_prompt(Path(corpus_dir), **kwargs)


def _norm_document_title(value: str | None) -> str:
    return " ".join(str(value or "").split()).casefold()


def load_corpus_document_texts(corpus_dir: Path) -> list[dict[str, Any]]:
    """Load readable corpus documents with titles and full text. Corpus-agnostic."""
    documents: list[dict[str, Any]] = []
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
        if not text:
            continue
        documents.append({
            "file": path.name,
            "title": title,
            "text": text,
            "words": len(text.split()),
            "chars": len(text),
            "sha256": sha256_text(text),
        })
    if not documents:
        raise ValueError(f"no readable corpus documents found in {corpus_dir}")
    return documents


def resolve_document_selection(
    documents: list[dict[str, Any]],
    *,
    document_title: str | None = None,
    document_index: int | None = None,
) -> list[dict[str, Any]]:
    """Select one document by title or 1-based index, or return every document."""
    if document_title and document_index is not None:
        raise ValueError("use either document title or document index, not both")
    if document_index is not None:
        if type(document_index) is not int or document_index < 1 or document_index > len(documents):
            raise ValueError(f"document_index must be between 1 and {len(documents)}")
        return [documents[document_index - 1]]
    if document_title:
        wanted = _norm_document_title(document_title)
        matches = [
            document for document in documents
            if _norm_document_title(document.get("title")) == wanted
            or _norm_document_title(Path(str(document.get("file") or "")).stem) == wanted
        ]
        if not matches:
            raise ValueError(f"document not found: {document_title}")
        if len(matches) > 1:
            raise ValueError(f"document title is ambiguous: {document_title}")
        return matches
    return list(documents)


def per_document_mode_enabled(
    *,
    document_title: str | None = None,
    document_index: int | None = None,
    per_document: bool = False,
) -> bool:
    return bool(per_document or document_title or document_index is not None)


def single_document_system_prefix(
    corpus_dir: Path,
    document_title: str,
    *,
    system_instruction: str | None = None,
) -> tuple[str, dict[str, Any]]:
    """Build a system prefix that contains exactly one corpus document."""
    documents = load_corpus_document_texts(Path(corpus_dir))
    selected = resolve_document_selection(documents, document_title=document_title)
    document = selected[0]
    title = document["title"]
    text = document["text"]
    block = f"=== DOCUMENT: {title} ===\n\n{text}\n\n=== END DOCUMENT: {title} ==="
    system_prompt = f"{system_instruction}\n\n{block}" if system_instruction else block
    summary = {
        "corpus_dir": str(corpus_dir),
        "document_count": 1,
        "total_words": document["words"],
        "total_chars": len(system_prompt),
        "system_prompt_sha256": sha256_text(system_prompt),
        "documents": [{
            "file": document["file"],
            "title": title,
            "words": document["words"],
            "chars": document["chars"],
            "sha256": document["sha256"],
        }],
        "per_document": True,
        "document_title": title,
    }
    return system_prompt, summary


def teacher_messages(
    system_prompt: str,
    user_prompt: str,
    retry_error: str | None = None,
    retry_context: dict[str, Any] | None = None,
) -> list[dict[str, str]]:
    messages = [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": user_prompt},
    ]
    if retry_error:
        context = retry_context or {}
        messages.append({
            "role": "user",
            "content": retry_user_prompt(
                retry_error,
                canonical_name=context.get("canonical_name"),
                entity_class=context.get("entity_class"),
                disambiguation=context.get("disambiguation"),
                instruction=context.get("instruction"),
            ),
        })
    return messages


def prefix_sha256(system_prompt: str) -> str:
    return sha256_text(system_prompt)


def ledger_key(target_key: str, prompt_sha256: str) -> tuple[str, str]:
    return (str(target_key), str(prompt_sha256))


def completed_ledger_rows(path: Path) -> dict[tuple[str, str], dict[str, Any]]:
    done: dict[tuple[str, str], dict[str, Any]] = {}
    for row in read_rows(path):
        if row.get("status") == "success":
            done[ledger_key(row["target_key"], row["prompt_sha256"])] = row
    return done


def extract_json_text(content: str) -> str:
    text = str(content or "").strip()
    if text.startswith("```"):
        newline = text.find("\n")
        first = text if newline < 0 else text[:newline]
        rest = "" if newline < 0 else text[newline + 1 :]
        fence_tail = first[3:].lstrip()
        if fence_tail.lower().startswith("json"):
            fence_tail = fence_tail[4:].lstrip()
        if fence_tail.startswith("{") or fence_tail.startswith("["):
            text = fence_tail if not rest else f"{fence_tail}\n{rest}"
        else:
            text = rest
        text = text.strip()
        if text.endswith("```"):
            text = text[:-3].rstrip()
        elif text.endswith("`") and (text.rstrip("`").rstrip().endswith("}") or text.rstrip("`").rstrip().endswith("]")):
            text = text.rstrip("`").rstrip()
    return text


def word_count(quote: str) -> int:
    return len(str(quote).split())


def _require_str(value, field, *, allow_empty=False):
    if not isinstance(value, str):
        raise IncompleteWindow(f"{field} must be a string")
    if not allow_empty and not value.strip():
        raise IncompleteWindow(f"{field} must not be empty")
    return value


def _assert_no_stray_scripts(extracted: Any, source_text: str | None, *, field: str) -> None:
    if source_text is None:
        return
    from app.indexing.teacher_timeline import assert_no_stray_scripts
    assert_no_stray_scripts(extracted, source_text, field=field)


def validate_pass1_payload(
    payload: dict[str, Any],
    entity_class: str,
    *,
    source_text: str | None = None,
    per_document: bool = False,
    document_title: str | None = None,
) -> dict[str, Any]:
    if not isinstance(payload, dict):
        raise IncompleteWindow("pass 1 payload must be an object")
    if payload.get("entity_class") != entity_class:
        raise IncompleteWindow("pass 1 entity_class mismatch")
    entities = payload.get("entities")
    if not isinstance(entities, list):
        raise IncompleteWindow("pass 1 entities must be an array")
    cleaned = []
    seen = set()
    stamped_title = str(document_title or "").strip()
    for index, entity in enumerate(entities):
        if not isinstance(entity, dict):
            raise IncompleteWindow(f"pass 1 entity {index} must be an object")
        name = _require_str(entity.get("canonical_name"), f"entities[{index}].canonical_name").strip()
        if entity.get("entity_class") != entity_class:
            raise IncompleteWindow(f"entities[{index}].entity_class mismatch")
        aliases = entity.get("aliases") or []
        if not isinstance(aliases, list) or any(not isinstance(item, str) for item in aliases):
            raise IncompleteWindow(f"entities[{index}].aliases must be an array of strings")
        documents = entity.get("documents") or []
        if not isinstance(documents, list) or any(not isinstance(item, str) for item in documents):
            raise IncompleteWindow(f"entities[{index}].documents must be an array of strings")
        disambiguation = entity.get("disambiguation") or ""
        if not isinstance(disambiguation, str):
            raise IncompleteWindow(f"entities[{index}].disambiguation must be a string")
        key = name.casefold()
        if key in seen:
            raise IncompleteWindow(f"duplicate canonical_name: {name}")
        seen.add(key)
        row_documents = [item.strip() for item in documents if item.strip()]
        if per_document and stamped_title:
            row_documents = [stamped_title]
        cleaned.append({
            "canonical_name": name,
            "entity_class": entity_class,
            "aliases": [item.strip() for item in aliases if item.strip()],
            "disambiguation": disambiguation.strip(),
            "documents": row_documents,
        })
    if per_document:
        cap = PASS1_PER_DOCUMENT_CLASS_LIMITS.get(entity_class)
        if cap is not None and len(cleaned) > cap:
            cleaned = cleaned[:cap]
    result = {"entity_class": entity_class, "entities": cleaned}
    _assert_no_stray_scripts(result, source_text, field="pass 1 roster")
    return result


def _norm_label(value: str) -> str:
    return " ".join(str(value or "").casefold().split())


LEADING_ARTICLES = ("the", "a", "an")


def _norm_canonical_name(value: str) -> str:
    """Casefold, collapse whitespace, and drop one leading article."""
    text = _norm_label(value)
    for article in LEADING_ARTICLES:
        prefix = article + " "
        if text.startswith(prefix):
            return text[len(prefix):]
    return text


_TRAILING_PARENTHETICAL = re.compile(r"\s*\([^)]*\)\s*$")


def _canonical_name_matches(returned: str, requested: str, aliases=None) -> bool:
    """Accept the roster name, a trailing parenthetical base, or a roster alias."""
    returned_norm = _norm_canonical_name(returned)
    requested_norm = _norm_canonical_name(requested)
    if returned_norm == requested_norm:
        return True
    requested_base = _TRAILING_PARENTHETICAL.sub("", requested_norm).strip()
    if requested_base and returned_norm == requested_base:
        return True
    returned_base = _TRAILING_PARENTHETICAL.sub("", returned_norm).strip()
    if returned_base and returned_base == requested_norm:
        return True
    if requested_base and returned_base and returned_base == requested_base:
        return True
    for alias in aliases or []:
        alias_text = alias.get("name") if isinstance(alias, dict) else alias
        if returned_norm == _norm_canonical_name(str(alias_text or "")):
            return True
    return False


def _optional_quote(value) -> str | None:
    if not isinstance(value, str) or not value.strip():
        return None
    return value


def _quote_in_bounds(quote: str, *, quote_word_max: int | None = None) -> bool:
    count = word_count(quote)
    ceiling = QUOTE_WORD_MAX if quote_word_max is None else int(quote_word_max)
    return QUOTE_WORD_MIN <= count <= ceiling


def _unique_strings(values) -> list[str]:
    seen: set[str] = set()
    cleaned: list[str] = []
    for item in values or []:
        text = str(item).strip()
        key = _norm_label(text)
        if not text or key in seen:
            continue
        seen.add(key)
        cleaned.append(text)
    return cleaned


def _clean_aliases(canonical_name: str, aliases) -> list[str]:
    canonical_key = _norm_label(canonical_name)
    return [alias for alias in _unique_strings(aliases) if _norm_label(alias) != canonical_key]


def _entity_keys(entity: dict[str, Any]) -> set[str]:
    keys = {_norm_label(entity.get("canonical_name") or "")}
    keys.update(_norm_label(alias) for alias in (entity.get("aliases") or []))
    keys.discard("")
    return keys


def _merge_entity_fields(target: dict[str, Any], source: dict[str, Any]) -> dict[str, Any]:
    merged = dict(target)
    merged["aliases"] = _clean_aliases(
        merged.get("canonical_name") or "",
        list(merged.get("aliases") or []) + list(source.get("aliases") or []) + [source.get("canonical_name") or ""],
    )
    merged["documents"] = _unique_strings(list(merged.get("documents") or []) + list(source.get("documents") or []))
    if not str(merged.get("disambiguation") or "").strip() and str(source.get("disambiguation") or "").strip():
        merged["disambiguation"] = source.get("disambiguation")
    return merged


def deduplicate_roster(roster: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Drop unknown overlaps and merge same-name typed duplicates. Corpus-agnostic."""
    cleaned: list[dict[str, Any]] = []
    for entity in roster:
        row = dict(entity)
        row["canonical_name"] = str(row.get("canonical_name") or "").strip()
        row["aliases"] = _clean_aliases(row["canonical_name"], row.get("aliases") or [])
        row["documents"] = _unique_strings(row.get("documents") or [])
        cleaned.append(row)

    typed = [row for row in cleaned if row.get("entity_class") != "unknown"]
    unknown = [row for row in cleaned if row.get("entity_class") == "unknown"]
    typed_by_key: dict[str, list[int]] = {}
    for index, entity in enumerate(typed):
        for key in _entity_keys(entity):
            typed_by_key.setdefault(key, []).append(index)

    kept_unknown: list[dict[str, Any]] = []
    for entity in unknown:
        match_indexes: list[int] = []
        for key in _entity_keys(entity):
            match_indexes.extend(typed_by_key.get(key) or [])
        if not match_indexes:
            kept_unknown.append(entity)
            continue
        best = min(
            dict.fromkeys(match_indexes),
            key=lambda index: (
                CLASSES.index(typed[index]["entity_class"]) if typed[index]["entity_class"] in CLASSES else len(CLASSES),
                index,
            ),
        )
        typed[best] = _merge_entity_fields(typed[best], entity)
        for key in _entity_keys(typed[best]):
            typed_by_key.setdefault(key, []).append(best)

    merged_typed: list[dict[str, Any]] = []
    for entity in typed:
        match_index = None
        entity_aliases = {_norm_label(alias) for alias in entity.get("aliases") or []}
        for index, existing in enumerate(merged_typed):
            if _norm_label(existing.get("canonical_name") or "") != _norm_label(entity.get("canonical_name") or ""):
                continue
            existing_aliases = {_norm_label(alias) for alias in existing.get("aliases") or []}
            if entity_aliases & existing_aliases:
                match_index = index
                break
        if match_index is None:
            merged_typed.append(entity)
            continue
        existing = merged_typed[match_index]
        existing_rank = CLASSES.index(existing["entity_class"]) if existing.get("entity_class") in CLASSES else len(CLASSES)
        incoming_rank = CLASSES.index(entity["entity_class"]) if entity.get("entity_class") in CLASSES else len(CLASSES)
        keeper, donor = (existing, entity) if existing_rank <= incoming_rank else (entity, existing)
        merged_typed[match_index] = _merge_entity_fields(keeper, donor)

    result = merged_typed + kept_unknown
    for entity in result:
        entity["aliases"] = _clean_aliases(entity.get("canonical_name") or "", entity.get("aliases") or [])
        entity["documents"] = _unique_strings(entity.get("documents") or [])
    return result


def _card_payload(row: dict[str, Any]) -> dict[str, Any]:
    if isinstance(row, dict) and isinstance(row.get("payload"), dict):
        return dict(row["payload"])
    return dict(row)


def _identity_keys(entity: dict[str, Any]) -> set[str]:
    from app.entity_cards.teacher_ground import entity_lookup_keys, normalize_entity_key

    keys: set[str] = set()
    name = str(entity.get("canonical_name") or "").strip()
    keys.update(entity_lookup_keys(name))
    primary = normalize_entity_key(name)
    if primary:
        keys.add(primary)
    for alias in entity.get("aliases") or []:
        alias_text = alias.get("name") if isinstance(alias, dict) else alias
        keys.update(entity_lookup_keys(str(alias_text or "")))
        alias_key = normalize_entity_key(str(alias_text or ""))
        if alias_key:
            keys.add(alias_key)
    keys.discard("")
    return keys


def _choose_canonical_name(names: list[str]) -> str:
    from app.entity_cards.teacher_ground import _label_rank, collapse_ws, normalize_entity_key

    cleaned = [collapse_ws(name) for name in names if collapse_ws(name)]
    if not cleaned:
        return ""
    ranked = sorted(
        cleaned,
        key=lambda label: (
            _label_rank(label)[0],
            -len(normalize_entity_key(label) or label),
            -len(label),
            label.casefold(),
            label,
        ),
    )
    return ranked[0]


def _stamp_document(item: dict[str, Any], document_title: str | None) -> dict[str, Any]:
    row = dict(item)
    title = str(document_title or row.get("document") or "").strip()
    if title:
        row["document"] = title
    return row


def _dedupe_aliases(canonical_name: str, aliases: list[Any]) -> list[dict[str, Any]]:
    seen: set[tuple[str, str]] = set()
    cleaned: list[dict[str, Any]] = []
    canonical_key = _norm_label(canonical_name)
    for alias in aliases:
        if isinstance(alias, dict):
            name = str(alias.get("name") or "").strip()
            row = dict(alias)
        else:
            name = str(alias or "").strip()
            row = {"name": name, "context": "", "quote": ""}
        key_name = _norm_label(name)
        document = _norm_label(row.get("document") or "")
        if not name or key_name == canonical_key:
            continue
        key = (key_name, document)
        if key in seen:
            continue
        seen.add(key)
        row["name"] = name
        cleaned.append(row)
    return cleaned


def _dedupe_claims(claims: list[dict[str, Any]]) -> list[dict[str, Any]]:
    seen: set[tuple[str, str, str, str]] = set()
    cleaned: list[dict[str, Any]] = []
    for claim in claims:
        if not isinstance(claim, dict):
            continue
        key = (
            str(claim.get("topic") or "").casefold(),
            str(claim.get("fact") or "").casefold(),
            str(claim.get("quote") or "").casefold(),
            str(claim.get("document") or "").casefold(),
        )
        if key in seen:
            continue
        seen.add(key)
        cleaned.append(dict(claim))
    return cleaned


def _dedupe_relationships(relationships: list[dict[str, Any]]) -> list[dict[str, Any]]:
    seen: set[tuple[str, str, str, str]] = set()
    cleaned: list[dict[str, Any]] = []
    for relation in relationships:
        if not isinstance(relation, dict):
            continue
        key = (
            str(relation.get("target") or "").casefold(),
            str(relation.get("relation") or "").casefold(),
            str(relation.get("quote") or "").casefold(),
            str(relation.get("document") or "").casefold(),
        )
        if key in seen:
            continue
        seen.add(key)
        cleaned.append(dict(relation))
    return cleaned


def _canonical_keys(entity: dict[str, Any]) -> set[str]:
    from app.entity_cards.teacher_ground import entity_lookup_keys, normalize_entity_key

    keys: set[str] = set()
    name = str(entity.get("canonical_name") or "").strip()
    keys.update(entity_lookup_keys(name))
    primary = normalize_entity_key(name)
    if primary:
        keys.add(primary)
    keys.discard("")
    return keys


def _cluster_entities(entities: list[dict[str, Any]]) -> list[list[dict[str, Any]]]:
    """Cluster entities across documents without collapsing distinct same-document entities.

    Enforces two corpus-agnostic invariants:
    1. Same-document cannot-link: entities extracted separately within the same document
       are never merged together (directly or transitively).
    2. Ambiguous-alias suppression: any alias/key shared by >=2 distinct entities within
       the same document is excluded from cross-document alias bridging; for person
       entities, cross-document alias bridging additionally requires one entity's
       canonical name to match an unambiguous alias of the other.
    """
    from app.entity_cards.teacher_ground import normalize_entity_key

    # Track keys that collide across >=2 distinct entities within the same source document.
    per_doc_key_counts: dict[tuple[str, str, str], int] = {}
    for entity in entities:
        e_cls = str(entity.get("entity_class") or "").strip()
        src_doc = str(entity.get("_source_document") or "").strip()
        if not src_doc:
            continue
        for key in _identity_keys(entity):
            k = (e_cls, src_doc, key)
            per_doc_key_counts[k] = per_doc_key_counts.get(k, 0) + 1

    ambiguous_by_class: dict[str, set[str]] = {}
    for (e_cls, _src_doc, key), count in per_doc_key_counts.items():
        if count >= 2:
            ambiguous_by_class.setdefault(e_cls, set()).add(key)

    # Pass 1: exact canonical-name clustering across disjoint documents.
    p1_clusters: list[dict[str, Any]] = []
    for entity in entities:
        e_cls = str(entity.get("entity_class") or "").strip()
        src_doc = str(entity.get("_source_document") or "").strip()
        primary = normalize_entity_key(str(entity.get("canonical_name") or "").strip())
        c_keys = _canonical_keys(entity)
        all_keys = _identity_keys(entity)
        match_idx = None
        if primary:
            for idx, cl in enumerate(p1_clusters):
                if cl["entity_class"] != e_cls:
                    continue
                if src_doc and src_doc in cl["docs"]:
                    continue
                if primary in cl["primary_keys"]:
                    match_idx = idx
                    break
        if match_idx is None:
            p1_clusters.append({
                "entity_class": e_cls,
                "items": [entity],
                "docs": {src_doc} if src_doc else set(),
                "primary_keys": {primary} if primary else set(),
                "canon_keys": set(c_keys),
                "all_keys": set(all_keys),
            })
        else:
            cl = p1_clusters[match_idx]
            cl["items"].append(entity)
            if src_doc:
                cl["docs"].add(src_doc)
            if primary:
                cl["primary_keys"].add(primary)
            cl["canon_keys"].update(c_keys)
            cl["all_keys"].update(all_keys)

    # Pass 2: cross-document alias bridging strictly between disjoint-document clusters.
    merged: list[dict[str, Any]] = []
    for cand in p1_clusters:
        e_cls = cand["entity_class"]
        amb = ambiguous_by_class.get(e_cls, set())
        cand_safe = cand["all_keys"] - amb
        cand_canon = cand["canon_keys"] - amb
        match_idx = None
        for idx, existing in enumerate(merged):
            if existing["entity_class"] != e_cls:
                continue
            if cand["docs"] and existing["docs"] and not cand["docs"].isdisjoint(existing["docs"]):
                continue
            ex_safe = existing["all_keys"] - amb
            ex_canon = existing["canon_keys"] - amb
            if e_cls == "person":
                matched = bool(cand_canon & ex_safe) or bool(ex_canon & cand_safe)
            else:
                matched = bool(cand_safe & ex_safe)
            if matched:
                match_idx = idx
                break
        if match_idx is None:
            merged.append(cand)
        else:
            ex = merged[match_idx]
            ex["items"].extend(cand["items"])
            ex["docs"].update(cand["docs"])
            ex["primary_keys"].update(cand["primary_keys"])
            ex["canon_keys"].update(cand["canon_keys"])
            ex["all_keys"].update(cand["all_keys"])

    return [cl["items"] for cl in merged]


def merge_per_document_cards(
    documents: list[dict[str, Any]],
) -> dict[str, Any]:
    """Merge per-document Pass 1 rosters and Pass 2 cards. Corpus-agnostic."""
    roster_rows: list[dict[str, Any]] = []
    card_rows: list[dict[str, Any]] = []
    document_titles: list[str] = []
    for block_idx, block in enumerate(documents):
        title = str(block.get("document_title") or block.get("title") or "").strip()
        source_doc = title or f"__doc_{block_idx}"
        if title:
            document_titles.append(title)
        for entity in block.get("roster") or []:
            row = dict(entity)
            row["_source_document"] = source_doc
            if title and title not in (row.get("documents") or []):
                row["documents"] = _unique_strings(list(row.get("documents") or []) + [title])
            roster_rows.append(row)
        for card in block.get("cards") or []:
            payload = _card_payload(card)
            payload["_source_document"] = source_doc
            if title:
                payload["aliases"] = [_stamp_document(alias, title) if isinstance(alias, dict) else alias for alias in (payload.get("aliases") or [])]
                payload["claims"] = [_stamp_document(claim, claim.get("document") or title) for claim in (payload.get("claims") or []) if isinstance(claim, dict)]
                payload["relationships"] = [
                    _stamp_document(relation, relation.get("document") or title)
                    for relation in (payload.get("relationships") or [])
                    if isinstance(relation, dict)
                ]
            card_rows.append(payload)

    roster_before = len(roster_rows)
    merged_roster: list[dict[str, Any]] = []
    for cluster in _cluster_entities(roster_rows):
        names = [str(row.get("canonical_name") or "") for row in cluster]
        canonical = _choose_canonical_name(names)
        aliases: list[str] = []
        documents_seen: list[str] = []
        disambiguation = ""
        entity_class = str(cluster[0].get("entity_class") or "")
        for row in cluster:
            aliases.extend(row.get("aliases") or [])
            aliases.append(row.get("canonical_name") or "")
            documents_seen.extend(row.get("documents") or [])
            if not disambiguation and str(row.get("disambiguation") or "").strip():
                disambiguation = str(row.get("disambiguation") or "").strip()
        merged_roster.append({
            "canonical_name": canonical,
            "entity_class": entity_class,
            "aliases": _clean_aliases(canonical, aliases),
            "disambiguation": disambiguation,
            "documents": _unique_strings(documents_seen),
        })

    cards_before = len(card_rows)
    merged_cards: list[dict[str, Any]] = []
    alias_before = claim_before = relationship_before = 0
    for cluster in _cluster_entities(card_rows):
        names = [str(row.get("canonical_name") or "") for row in cluster]
        canonical = _choose_canonical_name(names)
        entity_class = str(cluster[0].get("entity_class") or "")
        aliases: list[Any] = []
        claims: list[dict[str, Any]] = []
        relationships: list[dict[str, Any]] = []
        for row in cluster:
            aliases.extend(row.get("aliases") or [])
            if _norm_label(row.get("canonical_name") or "") != _norm_label(canonical):
                aliases.append({
                    "name": row.get("canonical_name"),
                    "context": "merged canonical name",
                    "quote": "",
                    "document": (row.get("claims") or [{}])[0].get("document") if row.get("claims") else "",
                })
            claims.extend(row.get("claims") or [])
            relationships.extend(row.get("relationships") or [])
        alias_before += len(aliases)
        claim_before += len(claims)
        relationship_before += len(relationships)
        merged_aliases = [alias for alias in _dedupe_aliases(canonical, aliases) if str(alias.get("quote") or "").strip()]
        merged_claims = _dedupe_claims(claims)
        merged_relationships = _dedupe_relationships(relationships)
        merged_cards.append({
            "canonical_name": canonical,
            "entity_class": entity_class,
            "aliases": merged_aliases,
            "claims": merged_claims,
            "relationships": merged_relationships,
        })

    alias_after = sum(len(card.get("aliases") or []) for card in merged_cards)
    claim_after = sum(len(card.get("claims") or []) for card in merged_cards)
    relationship_after = sum(len(card.get("relationships") or []) for card in merged_cards)
    return {
        "documents": document_titles,
        "roster": merged_roster,
        "cards": merged_cards,
        "dedup": {
            "roster_before": roster_before,
            "roster_after": len(merged_roster),
            "cards_before": cards_before,
            "cards_after": len(merged_cards),
            "aliases_before": alias_before,
            "aliases_after": alias_after,
            "claims_before": claim_before,
            "claims_after": claim_after,
            "relationships_before": relationship_before,
            "relationships_after": relationship_after,
        },
    }


def load_per_document_block(path: Path) -> dict[str, Any]:
    path = Path(path)
    if path.is_dir():
        roster_path = path / "roster.json"
        cards_path = path / "cards.json"
        roster_payload = json.loads(roster_path.read_text(encoding="utf-8")) if roster_path.exists() else {}
        cards_payload = json.loads(cards_path.read_text(encoding="utf-8")) if cards_path.exists() else {}
        title = ""
        if isinstance(roster_payload, dict):
            title = str((roster_payload.get("corpus") or {}).get("document_title") or roster_payload.get("document_title") or "")
        if not title and isinstance(cards_payload, dict):
            title = str((cards_payload.get("corpus") or {}).get("document_title") or cards_payload.get("document_title") or "")
        roster = roster_payload.get("roster") if isinstance(roster_payload, dict) else roster_payload
        cards = cards_payload.get("cards") if isinstance(cards_payload, dict) else cards_payload
        return {
            "document_title": title,
            "roster": list(roster or []),
            "cards": list(cards or []),
        }
    payload = json.loads(path.read_text(encoding="utf-8"))
    if isinstance(payload, dict):
        return {
            "document_title": str(payload.get("document_title") or (payload.get("corpus") or {}).get("document_title") or ""),
            "roster": list(payload.get("roster") or []),
            "cards": list(payload.get("cards") or []),
        }
    raise ValueError(f"cannot load per-document cards from {path}")


def _validate_quote(quote: str, field: str, *, bounded: bool, quote_word_max: int | None = None) -> str:
    text = _require_str(quote, field)
    if bounded:
        count = word_count(text)
        ceiling = QUOTE_WORD_MAX if quote_word_max is None else int(quote_word_max)
        if count < QUOTE_WORD_MIN or count > ceiling:
            raise IncompleteWindow(f"{field} must be an exact {QUOTE_WORD_MIN}-{ceiling} word quote")
    return text


def validate_pass2_payload(
    payload: dict[str, Any],
    canonical_name: str,
    entity_class: str,
    aliases=None,
    *,
    source_text: str | None = None,
    per_document: bool = False,
    document_title: str | None = None,
    quote_word_max: int | None = None,
) -> dict[str, Any]:
    if not isinstance(payload, dict):
        raise IncompleteWindow("pass 2 payload must be an object")
    requested_name = canonical_name.strip()
    name = _require_str(payload.get("canonical_name"), "canonical_name").strip()
    if not _canonical_name_matches(name, requested_name, aliases):
        raise IncompleteWindow("pass 2 canonical_name mismatch")
    returned_class = payload.get("entity_class")
    if entity_class == "unknown":
        if returned_class not in CLASSES:
            raise IncompleteWindow("pass 2 entity_class mismatch")
    elif returned_class != entity_class:
        raise IncompleteWindow("pass 2 entity_class mismatch")
    aliases = payload.get("aliases")
    claims = payload.get("claims")
    relationships = payload.get("relationships")
    if not isinstance(aliases, list) or not isinstance(claims, list) or not isinstance(relationships, list):
        raise IncompleteWindow("aliases, claims, and relationships must be arrays")
    ceiling = ENTITY_QUOTE_WORD_MAX if per_document else QUOTE_WORD_MAX
    if quote_word_max is not None:
        ceiling = int(quote_word_max)
    stamped_title = str(document_title or "").strip()

    def _item_document(raw_document, field: str) -> str:
        if per_document and stamped_title:
            return stamped_title
        return _require_str(raw_document, field).strip()

    clean_aliases = []
    seen_aliases: set[str] = set()
    for index, alias in enumerate(aliases):
        if not isinstance(alias, dict):
            raise IncompleteWindow(f"aliases[{index}] must be an object")
        alias_name = _require_str(alias.get("name"), f"aliases[{index}].name").strip()
        alias_key = _norm_label(alias_name)
        if alias_key in seen_aliases or alias_key == _norm_label(requested_name):
            continue
        seen_aliases.add(alias_key)
        alias_quote = _optional_quote(alias.get("quote"))
        if alias_quote is None:
            continue
        cleaned_alias = {
            "name": alias_name,
            "context": _require_str(alias.get("context"), f"aliases[{index}].context", allow_empty=True),
            "quote": _validate_quote(alias_quote, f"aliases[{index}].quote", bounded=False),
        }
        if per_document and stamped_title:
            cleaned_alias["document"] = stamped_title
        elif alias.get("document"):
            cleaned_alias["document"] = _require_str(alias.get("document"), f"aliases[{index}].document").strip()
        clean_aliases.append(cleaned_alias)
    clean_claims = []
    seen_claims: set[tuple[str, str, str, str]] = set()
    for index, claim in enumerate(claims):
        if not isinstance(claim, dict):
            raise IncompleteWindow(f"claims[{index}] must be an object")
        topic = _require_str(claim.get("topic"), f"claims[{index}].topic")
        if topic not in CLAIM_TOPICS:
            raise IncompleteWindow(f"claims[{index}].topic is not a known topic")
        status = _require_str(claim.get("epistemic_status"), f"claims[{index}].epistemic_status")
        if status not in EPISTEMIC_STATUSES:
            raise IncompleteWindow(f"claims[{index}].epistemic_status is invalid")
        quote = _optional_quote(claim.get("quote"))
        if quote is None or not _quote_in_bounds(quote, quote_word_max=ceiling):
            continue
        resolution_quote = claim.get("resolution_quote") or ""
        if resolution_quote:
            resolution_quote = _require_str(resolution_quote, f"claims[{index}].resolution_quote")
            if not _quote_in_bounds(resolution_quote, quote_word_max=ceiling):
                resolution_quote = ""
        cleaned_claim = {
            "topic": topic,
            "fact": _require_str(claim.get("fact"), f"claims[{index}].fact").strip(),
            "epistemic_status": status,
            "held_by": _require_str(claim.get("held_by"), f"claims[{index}].held_by", allow_empty=True),
            "resolution": _require_str(claim.get("resolution"), f"claims[{index}].resolution", allow_empty=True),
            "document": _item_document(claim.get("document"), f"claims[{index}].document"),
            "quote": quote,
            "resolution_quote": resolution_quote,
        }
        claim_key = (
            cleaned_claim["topic"].casefold(),
            cleaned_claim["fact"].casefold(),
            cleaned_claim["quote"].casefold(),
            cleaned_claim["document"].casefold(),
        )
        if claim_key in seen_claims:
            continue
        seen_claims.add(claim_key)
        clean_claims.append(cleaned_claim)
    clean_relationships = []
    seen_relationships: set[tuple[str, str, str, str]] = set()
    for index, relation in enumerate(relationships):
        if not isinstance(relation, dict):
            raise IncompleteWindow(f"relationships[{index}] must be an object")
        quote = _optional_quote(relation.get("quote"))
        if quote is None or not _quote_in_bounds(quote, quote_word_max=ceiling):
            continue
        cleaned_relation = {
            "target": _require_str(relation.get("target"), f"relationships[{index}].target").strip(),
            "relation": _require_str(relation.get("relation"), f"relationships[{index}].relation").strip(),
            "qualification": _require_str(relation.get("qualification"), f"relationships[{index}].qualification", allow_empty=True),
            "document": _item_document(relation.get("document"), f"relationships[{index}].document"),
            "quote": quote,
        }
        relation_key = (
            cleaned_relation["target"].casefold(),
            cleaned_relation["relation"].casefold(),
            cleaned_relation["quote"].casefold(),
            cleaned_relation["document"].casefold(),
        )
        if relation_key in seen_relationships:
            continue
        seen_relationships.add(relation_key)
        clean_relationships.append(cleaned_relation)
    if not clean_aliases and not clean_claims and not clean_relationships and (aliases or claims or relationships):
        raise IncompleteWindow("pass 2 card is empty after dropping out-of-bounds quotes")
    result = {
        "canonical_name": requested_name,
        "entity_class": entity_class,
        "aliases": clean_aliases,
        "claims": clean_claims,
        "relationships": clean_relationships,
    }
    _assert_no_stray_scripts(result, source_text, field="pass 2 card")
    return result


def parse_teacher_json(content: str) -> dict[str, Any]:
    payload = parse_response(extract_json_text(content))
    if not isinstance(payload, dict):
        raise IncompleteWindow("teacher response must be a JSON object")
    return payload


def normalize_think(think: Any) -> Any:
    if isinstance(think, str):
        return think.strip().casefold()
    return think


def frozen_prefix_think_compatible(think: Any) -> bool:
    """Return True when think/enable_thinking keeps the no-thinking freeze prefix."""
    value = normalize_think(think)
    if isinstance(value, bool):
        return value is False
    return value in (None, "", "default", "freeze", "off", "false", "0", "none")


def assert_frozen_kv_payload(payload: dict[str, Any]) -> None:
    """Require request fields that match qwen4exp's frozen no-thinking system prefix."""
    if not payload.get("cache_prompt"):
        raise ValueError("frozen KV reuse requires cache_prompt=true")
    if "think" in payload:
        raise ValueError(
            "frozen KV reuse must not include a top-level think key; "
            "use chat_template_kwargs={'enable_thinking': False}"
        )
    kwargs = payload.get("chat_template_kwargs")
    if (
        not isinstance(kwargs, dict)
        or kwargs != {"enable_thinking": False}
        or kwargs.get("enable_thinking") is not False
    ):
        raise ValueError(
            "frozen KV reuse requires chat_template_kwargs={'enable_thinking': False} "
            "to match the no-thinking reasoning-effort prefix"
        )


def reasoning_effort_for_think(think: Any) -> str | None:
    value = normalize_think(think)
    if value in {"low", "medium", "high", "xhigh"}:
        return str(value)
    return None


def llama_server_payload(
    messages: list[dict[str, str]],
    *,
    model: str,
    temperature: float | None,
    think: Any = "off",
    id_slot: int = 0,
    cache_prompt: bool = True,
    frozen_prefix: bool = True,
    stream: bool = True,
    max_tokens: int | None = None,
    repeat_penalty: float | None = None,
    top_p: float | None = None,
    top_k: int | None = None,
) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "model": model,
        "messages": messages,
        "stream": bool(stream),
        "cache_prompt": bool(cache_prompt),
        "id_slot": int(id_slot),
    }
    if temperature is not None:
        payload["temperature"] = float(temperature)
    if max_tokens is not None:
        payload["max_tokens"] = int(max_tokens)
    if repeat_penalty is not None:
        payload["repeat_penalty"] = float(repeat_penalty)
    if top_p is not None:
        payload["top_p"] = float(top_p)
    if top_k is not None:
        payload["top_k"] = int(top_k)
    if frozen_prefix_think_compatible(think):
        # Match freeze_qwen4_kv.py THINKING = {"enable_thinking": False} and
        # never emit a top-level "think" key.
        payload["chat_template_kwargs"] = {"enable_thinking": False}
    elif frozen_prefix:
        raise ValueError(
            "frozen qwen4 KV reuse requires the no-thinking freeze template; "
            "think must be off/false/0/default/freeze/None"
        )
    else:
        payload["chat_template_kwargs"] = {"enable_thinking": True}
        effort = reasoning_effort_for_think(think)
        if effort:
            payload["reasoning_effort"] = effort
    if frozen_prefix:
        assert_frozen_kv_payload(payload)
    return payload


def message_content(response: dict[str, Any]) -> str:
    choices = response.get("choices")
    if isinstance(choices, list) and choices:
        message = choices[0].get("message") if isinstance(choices[0], dict) else None
        if isinstance(message, dict):
            content = message.get("content")
            if isinstance(content, str):
                return content
            if isinstance(content, list):
                parts = []
                for item in content:
                    if isinstance(item, str):
                        parts.append(item)
                    elif isinstance(item, dict) and isinstance(item.get("text"), str):
                        parts.append(item["text"])
                return "".join(parts)
    message = response.get("message")
    if isinstance(message, dict) and isinstance(message.get("content"), str):
        return message["content"]
    raise IncompleteWindow("missing response content")


def message_reasoning_content(response: dict[str, Any]) -> str:
    choices = response.get("choices")
    if isinstance(choices, list) and choices:
        message = choices[0].get("message") if isinstance(choices[0], dict) else None
        if isinstance(message, dict) and isinstance(message.get("reasoning_content"), str):
            return message["reasoning_content"]
    message = response.get("message")
    if isinstance(message, dict) and isinstance(message.get("reasoning_content"), str):
        return message["reasoning_content"]
    return ""


def safe_target_filename(target_key: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "_", str(target_key)).strip("_")
    return cleaned or "target"


def _accepts_kwarg(func: Callable[..., Any], name: str) -> bool:
    try:
        sig = inspect.signature(func)
    except (TypeError, ValueError):
        return True
    for param in sig.parameters.values():
        if param.kind == inspect.Parameter.VAR_KEYWORD or param.name == name:
            return True
    return False


def _parse_sse_stream(
    response: Any,
    *,
    live_path: Path | None = None,
    on_chunk: Callable[[str, str], None] | None = None,
) -> dict[str, Any]:
    content_parts: list[str] = []
    reasoning_parts: list[str] = []
    raw_lines: list[str] = []
    saw_sse = False
    usage: Any = None
    timings: Any = None
    wrote_reasoning = False
    wrote_content = False
    pending_line = ""
    last_normalized = ""
    repeat_run = 0

    def _note_line(line: str) -> None:
        nonlocal last_normalized, repeat_run
        normalized = " ".join(line.split())
        if len(normalized) < 40:
            last_normalized = ""
            repeat_run = 0
            return
        if normalized == last_normalized:
            repeat_run += 1
        else:
            last_normalized = normalized
            repeat_run = 1
        if repeat_run >= 4:
            raise IncompleteWindow("repetition loop detected in SSE stream")

    def _note_content(chunk: str) -> None:
        nonlocal pending_line
        pending_line += chunk
        while "\n" in pending_line:
            line, pending_line = pending_line.split("\n", 1)
            _note_line(line)

    live_handle = None
    if live_path is not None:
        live_file = Path(live_path)
        live_file.parent.mkdir(parents=True, exist_ok=True)
        live_handle = live_file.open("a", encoding="utf-8")

    try:
        try:
            lines = response.iter_lines(decode_unicode=False)
        except TypeError:
            lines = response.iter_lines()
        for raw_line in lines:
            if raw_line is None:
                continue
            line = raw_line.decode("utf-8", errors="replace") if isinstance(raw_line, (bytes, bytearray)) else str(raw_line)
            stripped = line.strip()
            if not stripped or stripped.startswith(":"):
                continue
            raw_lines.append(stripped)
            if not stripped.startswith("data:"):
                continue
            saw_sse = True
            data = stripped[len("data:"):].strip()
            if data == "[DONE]":
                break
            try:
                event = json.loads(data)
            except ValueError as exc:
                raise IncompleteWindow("invalid JSON in llama-server SSE stream") from exc
            if not isinstance(event, dict):
                continue
            if event.get("usage") is not None:
                usage = event["usage"]
            if event.get("timings") is not None:
                timings = event["timings"]
            choices = event.get("choices")
            if isinstance(choices, list) and choices and isinstance(choices[0], dict):
                delta = choices[0].get("delta")
                if isinstance(delta, dict):
                    reasoning = delta.get("reasoning_content")
                    if isinstance(reasoning, str) and reasoning:
                        reasoning_parts.append(reasoning)
                        wrote_reasoning = True
                        if live_handle is not None:
                            live_handle.write(reasoning)
                            live_handle.flush()
                        if on_chunk is not None:
                            on_chunk("reasoning_content", reasoning)
                    content = delta.get("content")
                    if isinstance(content, str) and content:
                        if live_handle is not None and wrote_reasoning and not wrote_content:
                            live_handle.write("\n")
                            live_handle.flush()
                        content_parts.append(content)
                        wrote_content = True
                        # Repetition breaker watches JSON content only. Reasoning
                        # traces are logged separately and must not trip it.
                        _note_content(content)
                        if live_handle is not None:
                            live_handle.write(content)
                            live_handle.flush()
                        if on_chunk is not None:
                            on_chunk("content", content)
        if not saw_sse and raw_lines:
            try:
                parsed = json.loads("\n".join(raw_lines))
            except ValueError as exc:
                raise IncompleteWindow("non-JSON llama-server response") from exc
            if isinstance(parsed, dict):
                if live_handle is not None:
                    try:
                        text = message_content(parsed)
                    except IncompleteWindow:
                        text = ""
                    if text:
                        live_handle.write(text)
                        if not text.endswith("\n"):
                            live_handle.write("\n")
                        live_handle.flush()
                return parsed
            raise IncompleteWindow("non-object llama-server response")
        if pending_line:
            _note_line(pending_line)
        if live_handle is not None and (wrote_reasoning or wrote_content):
            last_text = content_parts[-1] if content_parts else reasoning_parts[-1]
            if not last_text.endswith("\n"):
                live_handle.write("\n")
                live_handle.flush()
    finally:
        if live_handle is not None:
            live_handle.close()
        close = getattr(response, "close", None)
        if callable(close):
            close()

    message: dict[str, Any] = {"content": "".join(content_parts)}
    if reasoning_parts:
        message["reasoning_content"] = "".join(reasoning_parts)
    result: dict[str, Any] = {"choices": [{"message": message}]}
    if usage is not None:
        result["usage"] = usage
    if timings is not None:
        result["timings"] = timings
    return result


class LlamaServerClient:
    """OpenAI-compatible llama-server client. Tests inject a fake complete()."""

    def __init__(
        self,
        base_url: str | None = None,
        *,
        model: str = DEFAULT_TEACHER_MODEL,
        temperature: float | None = 0,
        think: Any = "off",
        id_slot: int = 0,
        timeout: int | None = None,
        post: Callable[..., Any] | None = None,
        frozen_prefix: bool = True,
        slot_filename: str = DEFAULT_SLOT_FILENAME,
        stream: bool = True,
        stream_log_path: Path | None = None,
        max_tokens: int | None = None,
        repeat_penalty: float | None = None,
        top_p: float | None = None,
        top_k: int | None = None,
    ):
        self.base_url = (base_url or os.getenv("LLAMA_SERVER_URL") or DEFAULT_LLAMA_SERVER_URL).rstrip("/")
        self.model = model
        self.temperature = temperature
        self.think = think
        self.id_slot = id_slot
        self.timeout = None if timeout is None or timeout == 0 else timeout
        self.frozen_prefix = frozen_prefix
        self.slot_filename = slot_filename
        self.stream = bool(stream)
        self.stream_log_path = Path(stream_log_path) if stream_log_path is not None else None
        self.max_tokens = None if max_tokens is None else int(max_tokens)
        self.repeat_penalty = None if repeat_penalty is None else float(repeat_penalty)
        self.top_p = None if top_p is None else float(top_p)
        self.top_k = None if top_k is None else int(top_k)
        self._post = post or requests.post

    def restore_slot(self, filename: str | None = None) -> dict[str, Any]:
        """Restore llama-server slot 0 from the Stage 1 freeze file."""
        slot_name = filename or self.slot_filename
        response = self._post(
            f"{self.base_url}/slots/{int(self.id_slot)}?action=restore",
            json={"filename": slot_name},
            timeout=(10, 600),
        )
        response.raise_for_status()
        try:
            body = response.json()
        except ValueError as exc:
            raise IncompleteWindow("non-JSON llama-server restore response") from exc
        return body if isinstance(body, dict) else {"response": body}

    def complete(
        self,
        messages: list[dict[str, str]],
        *,
        live_path: Path | None = None,
        on_chunk: Callable[[str, str], None] | None = None,
    ) -> dict[str, Any]:
        payload = llama_server_payload(
            messages,
            model=self.model,
            temperature=self.temperature,
            think=self.think,
            id_slot=self.id_slot,
            frozen_prefix=self.frozen_prefix,
            stream=self.stream,
            max_tokens=self.max_tokens,
            repeat_penalty=self.repeat_penalty,
            top_p=self.top_p,
            top_k=self.top_k,
        )
        post_kwargs: dict[str, Any] = {
            "json": payload,
            "timeout": (10, self.timeout),
        }
        if _accepts_kwarg(self._post, "stream"):
            post_kwargs["stream"] = self.stream
        response = self._post(
            self.base_url + "/v1/chat/completions",
            **post_kwargs,
        )
        response.raise_for_status()
        target_live_path = live_path if live_path is not None else self.stream_log_path
        headers = getattr(response, "headers", None) or {}
        content_type = ""
        if hasattr(headers, "get"):
            content_type = str(headers.get("content-type") or headers.get("Content-Type") or "").casefold()
        if self.stream and hasattr(response, "iter_lines") and "application/json" not in content_type:
            return _parse_sse_stream(response, live_path=target_live_path, on_chunk=on_chunk)
        try:
            body = response.json()
        except ValueError as exc:
            raise IncompleteWindow("non-JSON llama-server response") from exc
        if target_live_path is not None and isinstance(body, dict):
            try:
                text = message_content(body)
            except IncompleteWindow:
                text = ""
            if text:
                live_file = Path(target_live_path)
                live_file.parent.mkdir(parents=True, exist_ok=True)
                with live_file.open("a", encoding="utf-8") as fh:
                    fh.write(text)
                    if not text.endswith("\n"):
                        fh.write("\n")
                    fh.flush()
        return body


def run_ledger_call(
    *,
    ledger_path: Path,
    target_key: str,
    system_prompt: str,
    user_prompt: str,
    client,
    validator: Callable[[dict[str, Any]], dict[str, Any]],
    max_attempts: int = MAX_ATTEMPTS,
    raw_dir: Path | None = None,
    live_path: Path | None = None,
    retry_context: dict[str, Any] | None = None,
    parser: Callable[[str], dict[str, Any]] | None = None,
) -> dict[str, Any]:
    prompt_digest = sha256_text(user_prompt)
    key = ledger_key(target_key, prompt_digest)
    done = completed_ledger_rows(ledger_path)
    if key in done:
        return done[key]
    resolved_live_path = Path(live_path) if live_path is not None else Path(ledger_path).parent / "live-stream.txt"
    resolved_raw_dir = Path(raw_dir) if raw_dir is not None else Path(ledger_path).parent / "raw"
    last_error = None
    prior = [row for row in read_rows(ledger_path) if ledger_key(row.get("target_key"), row.get("prompt_sha256")) == key]
    start = (prior[-1].get("attempt") or 0) + 1 if prior else 1
    if prior and prior[-1].get("status") == "failed":
        last_error = prior[-1].get("error")
    complete_accepts_live = _accepts_kwarg(client.complete, "live_path")
    for attempt in range(start, max_attempts + 1):
        messages = teacher_messages(
            system_prompt,
            user_prompt,
            last_error if attempt > 1 else None,
            retry_context=retry_context,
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
        resolved_live_path.parent.mkdir(parents=True, exist_ok=True)
        with resolved_live_path.open("a", encoding="utf-8") as fh:
            fh.write(f"=== {target_key} attempt {attempt} ===\n")
            fh.flush()
        raw_file: Path | None = None
        try:
            if complete_accepts_live:
                response = client.complete(messages, live_path=resolved_live_path)
            else:
                response = client.complete(messages)
            raw_content = message_content(response)
            resolved_raw_dir.mkdir(parents=True, exist_ok=True)
            raw_file = resolved_raw_dir / f"{safe_target_filename(target_key)}-attempt{attempt}.txt"
            raw_file.write_text(raw_content, encoding="utf-8")
            raw_reasoning = message_reasoning_content(response)
            if raw_reasoning:
                reasoning_file = resolved_raw_dir / f"{safe_target_filename(target_key)}-attempt{attempt}.reasoning.txt"
                reasoning_file.write_text(raw_reasoning, encoding="utf-8")
            payload = validator((parser or parse_teacher_json)(raw_content))
            row = {
                "target_key": target_key,
                "prompt_sha256": prompt_digest,
                "system_prompt_sha256": prefix_sha256(system_prompt),
                "attempt": attempt,
                "status": "success",
                "payload": payload,
                "raw_path": str(raw_file),
            }
            append(ledger_path, row)
            return row
        except (IncompleteWindow, ValueError, requests.RequestException, KeyError, TypeError) as exc:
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
    raise IncompleteWindow(f"{target_key} exhausted retries: {last_error}")


def pass1_target_key(entity_class: str) -> str:
    return f"pass1:{entity_class}"


def pass2_target_key(canonical_name: str, entity_class: str) -> str:
    return f"pass2:{entity_class}:{canonical_name}"


def _resolve_extraction_prefix(
    corpus_dir: Path,
    *,
    system_instruction: str | None = None,
    document_title: str | None = None,
    document_index: int | None = None,
    per_document: bool = False,
) -> tuple[str, dict[str, Any], str | None, str | None]:
    enabled = per_document_mode_enabled(
        document_title=document_title,
        document_index=document_index,
        per_document=per_document,
    )
    if not enabled:
        system_prompt, summary = corpus_system_prefix(corpus_dir, system_instruction=system_instruction)
        source_text = "\n".join(document["text"] for document in load_corpus_document_texts(corpus_dir))
        return system_prompt, summary, None, source_text
    documents = load_corpus_document_texts(corpus_dir)
    selected = resolve_document_selection(
        documents,
        document_title=document_title,
        document_index=document_index,
    )
    if len(selected) != 1:
        raise ValueError("per-document extraction requires exactly one document")
    title = selected[0]["title"]
    system_prompt, summary = single_document_system_prefix(
        corpus_dir,
        title,
        system_instruction=system_instruction,
    )
    return system_prompt, summary, title, selected[0]["text"]


def run_pass1(
    *,
    corpus_dir: Path,
    ledger_path: Path,
    client,
    system_instruction: str | None = None,
    document_title: str | None = None,
    document_index: int | None = None,
    per_document: bool = False,
    max_attempts: int = MAX_ATTEMPTS,
) -> dict[str, Any]:
    system_prompt, summary, selected_title, source_text = _resolve_extraction_prefix(
        corpus_dir,
        system_instruction=system_instruction,
        document_title=document_title,
        document_index=document_index,
        per_document=per_document,
    )
    roster = []
    class_rows = []
    for entity_class in CLASSES:
        user_prompt = pass1_user_prompt(
            entity_class,
            per_document=bool(selected_title),
            document_title=selected_title,
        )
        row = run_ledger_call(
            ledger_path=ledger_path,
            target_key=pass1_target_key(entity_class),
            system_prompt=system_prompt,
            user_prompt=user_prompt,
            client=client,
            validator=lambda payload, entity_class=entity_class: validate_pass1_payload(
                payload,
                entity_class,
                source_text=source_text,
                per_document=bool(selected_title),
                document_title=selected_title,
            ),
            max_attempts=max_attempts,
        )
        class_rows.append(row)
        roster.extend(row["payload"]["entities"])
    roster = deduplicate_roster(roster)
    return {
        "system_prompt_sha256": summary["system_prompt_sha256"],
        "corpus": summary,
        "classes": class_rows,
        "roster": roster,
        "per_document": bool(selected_title),
        "document_title": selected_title,
    }


def select_pilot_entities(roster: list[dict[str, Any]], pilot_count: int | None) -> list[dict[str, Any]]:
    if pilot_count is None:
        return list(roster)
    if type(pilot_count) is not int or pilot_count <= 0:
        raise ValueError("pilot_count must be a positive integer")
    buckets = {entity_class: [] for entity_class in CLASSES}
    for entity in roster:
        buckets.setdefault(entity["entity_class"], []).append(entity)
    selected: list[dict[str, Any]] = []
    while len(selected) < pilot_count:
        progressed = False
        for entity_class in CLASSES:
            if buckets.get(entity_class) and len(selected) < pilot_count:
                selected.append(buckets[entity_class].pop(0))
                progressed = True
        if not progressed:
            break
    return selected


def run_pass2(
    *,
    corpus_dir: Path,
    ledger_path: Path,
    client,
    roster: list[dict[str, Any]],
    pilot_count: int | None = None,
    system_instruction: str | None = None,
    max_attempts: int = MAX_ATTEMPTS,
    document_title: str | None = None,
    document_index: int | None = None,
    per_document: bool = False,
) -> dict[str, Any]:
    system_prompt, summary, selected_title, source_text = _resolve_extraction_prefix(
        corpus_dir,
        system_instruction=system_instruction,
        document_title=document_title,
        document_index=document_index,
        per_document=per_document,
    )
    selected = select_pilot_entities(roster, pilot_count)
    cards = []
    for entity in selected:
        user_prompt = pass2_user_prompt(
            entity["canonical_name"],
            entity["entity_class"],
            entity.get("aliases") or [],
            per_document=bool(selected_title),
            document_title=selected_title,
        )
        row = run_ledger_call(
            ledger_path=ledger_path,
            target_key=pass2_target_key(entity["canonical_name"], entity["entity_class"]),
            system_prompt=system_prompt,
            user_prompt=user_prompt,
            client=client,
            validator=lambda payload, entity=entity: validate_pass2_payload(
                payload,
                entity["canonical_name"],
                entity["entity_class"],
                entity.get("aliases") or [],
                source_text=source_text,
                per_document=bool(selected_title),
                document_title=selected_title,
            ),
            max_attempts=max_attempts,
            retry_context={
                "canonical_name": entity["canonical_name"],
                "entity_class": entity["entity_class"],
                "disambiguation": entity.get("disambiguation") or "",
            },
        )
        cards.append(row)
    return {
        "system_prompt_sha256": summary["system_prompt_sha256"],
        "corpus": summary,
        "selected": selected,
        "cards": cards,
        "per_document": bool(selected_title),
        "document_title": selected_title,
    }


def write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(canonical_json(value) + "\n", encoding="utf-8")


def cli(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Teacher Pass 1/2 extractor (llama-server).")
    parser.add_argument("--corpus-dir", type=Path)
    parser.add_argument("--ledger-dir", type=Path)
    parser.add_argument("--pass", dest="pass_name", choices=("1", "2", "both"), default="both")
    parser.add_argument("--pilot-count", type=int)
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
        help="Use a single-document system prefix for Pass 1 and Pass 2",
    )
    parser.add_argument("--output-dir", type=Path, help="Optional directory for roster.json and cards.json")
    parser.add_argument(
        "--merge-inputs",
        nargs="+",
        type=Path,
        help="Merge per-document roster/cards outputs without a teacher call",
    )
    parser.add_argument(
        "--stream",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="Stream SSE tokens from llama-server to live-stream.txt (use --no-stream to disable)",
    )
    parser.add_argument("--restore-slot", action="store_true", help="POST /slots/0?action=restore before extraction")
    parser.add_argument("--roster", type=Path, help="Pass 1 roster JSON for Pass 2")
    parser.add_argument("--max-attempts", type=int, default=MAX_ATTEMPTS)
    parser.add_argument("--confirm-inference", action="store_true")
    args = parser.parse_args(argv)
    if args.merge_inputs:
        merged = merge_per_document_cards([load_per_document_block(path) for path in args.merge_inputs])
        output_dir = args.output_dir or args.ledger_dir
        if output_dir is None:
            parser.error("--output-dir or --ledger-dir is required for --merge-inputs")
        output_dir.mkdir(parents=True, exist_ok=True)
        write_json(output_dir / "roster.json", {"roster": merged["roster"], "documents": merged["documents"], "dedup": merged["dedup"]})
        write_json(output_dir / "cards.json", {
            "cards": merged["cards"],
            "roster": merged["roster"],
            "documents": merged["documents"],
            "dedup": merged["dedup"],
        })
        print(json.dumps({
            "merged": True,
            "entities": len(merged["cards"]),
            "roster": len(merged["roster"]),
            "dedup": merged["dedup"],
        }))
        return 0
    if not args.confirm_inference:
        parser.error("live extraction requires --confirm-inference")
    if args.corpus_dir is None or args.ledger_dir is None:
        parser.error("--corpus-dir and --ledger-dir are required for live extraction")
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
        max_tokens=args.max_tokens,
        repeat_penalty=args.repeat_penalty,
        top_p=args.top_p,
        top_k=args.top_k,
        frozen_prefix=frozen_prefix,
    )
    if args.restore_slot:
        client.restore_slot(args.slot_filename)
    args.ledger_dir.mkdir(parents=True, exist_ok=True)
    output_dir = args.output_dir or args.ledger_dir
    output_dir.mkdir(parents=True, exist_ok=True)
    roster = None
    extract_kwargs = {
        "document_title": args.document,
        "document_index": args.document_index,
        "per_document": per_document,
        "max_attempts": args.max_attempts,
    }
    if args.pass_name in {"1", "both"}:
        result = run_pass1(
            corpus_dir=args.corpus_dir,
            ledger_path=args.ledger_dir / "pass1.jsonl",
            client=client,
            **extract_kwargs,
        )
        write_json(args.ledger_dir / "roster.json", result)
        write_json(output_dir / "roster.json", result)
        roster = result["roster"]
        print(json.dumps({
            "pass": 1,
            "entities": len(roster),
            "system_prompt_sha256": result["system_prompt_sha256"],
            "per_document": result.get("per_document"),
            "document_title": result.get("document_title"),
        }))
    if args.pass_name in {"2", "both"}:
        if roster is None:
            roster_path = args.roster or (args.ledger_dir / "roster.json")
            loaded = json.loads(roster_path.read_text())
            roster = loaded["roster"] if isinstance(loaded, dict) and "roster" in loaded else loaded
        result = run_pass2(
            corpus_dir=args.corpus_dir,
            ledger_path=args.ledger_dir / "pass2.jsonl",
            client=client,
            roster=roster,
            pilot_count=args.pilot_count,
            **extract_kwargs,
        )
        write_json(args.ledger_dir / "cards.json", result)
        write_json(output_dir / "cards.json", result)
        print(json.dumps({
            "pass": 2,
            "cards": len(result["cards"]),
            "system_prompt_sha256": result["system_prompt_sha256"],
            "per_document": result.get("per_document"),
            "document_title": result.get("document_title"),
        }))
    return 0


if __name__ == "__main__":
    raise SystemExit(cli())
