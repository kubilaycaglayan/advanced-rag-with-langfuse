"""Pass 3: deterministic quote-to-passage grounding and entity-claims-v2 artifacts."""
from __future__ import annotations

import argparse
import json
import os
import re
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor
from multiprocessing import get_context
from pathlib import Path
from typing import Any

from app.corpus_config import corpus_id
from app.entity_cards.artifacts import checksum, load_artifact, resolve_artifact, verify_sources
from app.entity_cards.build import atomic_json
from app.entity_cards.contract import (
    MERGE_VERSION,
    SCHEMA_VERSION,
    TOPICS,
    VALIDATION_VERSION,
    VIEW_VERSION,
    digest,
    schema,
    stable_id,
)
from app.entity_cards.merge import merge_windows
from app.entity_cards.readers import project
from app.entity_cards.validation import TYPOGRAPHIC_QUOTES, source_inventory
from app.identity import canonical_json

AMBIGUOUS = "ambiguous quotation; need a longer unique quote"
MISMATCH = "quotation mismatch"
DOCUMENT_MISMATCH = "quotation document mismatch"
ATTRIBUTION_MISMATCH = "entity attribution mismatch; asserted names not supported by matched passage context"
PRONOUN_ORPHAN = "pronoun-only quote; speaker cannot be confirmed as the card owner"
PARALLEL_QUOTE_THRESHOLD = 32
TARGET_RESOLUTION_VERSION = "normalized-v1"
CONTEXT_WINDOW_PARAGRAPHS = 2  # Include ±2 paragraphs around the matched quote for attribution checks
_TITLE_PREFIXES = (
    "detective superintendent",
    "superintendent",
    "commissioner",
    "inspector",
    "detective",
    "professor",
    "director",
    "minister",
    "captain",
    "sergeant",
    "doctor",
    "judge",
    "chief",
    "prof.",
    "mrs.",
    "ms.",
    "mr.",
    "dr.",
)
_TRAILING_PAREN = re.compile(r"\s*\(([^)]*)\)\s*$")
_INNER_PAREN = re.compile(r"\(([^)]*)\)")
_DOTTED_INITIAL_SPACE = re.compile(r"\b([A-Za-z])\.\s+(?=[A-Za-z]\.)")
_LEADING_ARTICLE = re.compile(r"^(the|a|an)\s+")
_GROUND_INVENTORY: dict[str, dict[str, Any]] | None = None


def _document_title(row: dict[str, Any]) -> str:
    return str(row.get("book") or row.get("document") or "").strip()


def _norm_title(value: str | None) -> str:
    return " ".join(str(value or "").casefold().split())


def _fold_quotes(value: str) -> str:
    return str(value).translate(TYPOGRAPHIC_QUOTES)


def collapse_ws(value: str | None) -> str:
    return " ".join(str(value or "").split())


def normalize_initials(value: str) -> str:
    text = value
    previous = None
    while previous != text:
        previous = text
        text = _DOTTED_INITIAL_SPACE.sub(r"\1.", text)
    return text


def strip_title_prefixes(value: str) -> str:
    text = value
    changed = True
    while changed and text:
        changed = False
        for title in _TITLE_PREFIXES:
            if text == title:
                return text
            spaced = title + " "
            if text.startswith(spaced):
                text = text[len(spaced):].strip()
                changed = True
                break
            if title.endswith(".") and text.startswith(title) and len(text) > len(title) and text[len(title)].isalpha():
                text = text[len(title):].strip()
                changed = True
                break
    return text


def normalize_entity_key(value: str | None) -> str:
    """Corpus-agnostic identity key: case, articles, titles, initials, trailing qualifiers."""
    text = collapse_ws(value).casefold()
    if not text:
        return ""
    text = strip_title_prefixes(text)
    text = normalize_initials(text)
    text = _LEADING_ARTICLE.sub("", text).strip()
    text = _TRAILING_PAREN.sub("", text).strip()
    text = strip_title_prefixes(text)
    text = _LEADING_ARTICLE.sub("", text).strip()
    return text


def entity_lookup_keys(value: str | None) -> list[str]:
    raw = collapse_ws(value)
    keys: list[str] = []
    primary = normalize_entity_key(raw)
    if primary:
        keys.append(primary)
    for inner in _INNER_PAREN.findall(raw):
        inner_key = normalize_entity_key(inner)
        if inner_key and inner_key not in keys:
            keys.append(inner_key)
    return keys


def _label_rank(label: str) -> tuple:
    raw = collapse_ws(label)
    folded = raw.casefold()
    noise = 0
    if _LEADING_ARTICLE.match(folded):
        noise += 1
    if _TRAILING_PAREN.search(raw):
        noise += 1
    if strip_title_prefixes(folded) != folded:
        noise += 1
    if normalize_initials(raw) != raw:
        noise += 1
    return (noise, len(raw), folded, raw)


def _alias_names(entity: dict[str, Any]) -> list[str]:
    names = []
    for alias in entity.get("aliases") or []:
        if isinstance(alias, dict):
            text = str(alias.get("name") or "").strip()
        else:
            text = str(alias or "").strip()
        if text:
            names.append(text)
    return names


class EntityResolver:
    """Resolve relationship targets onto cards/roster without joining ambiguous names."""

    def __init__(self, cards: list[dict[str, Any]], roster: list[dict[str, Any]] | None = None):
        self.canonical: dict[str, set[tuple[str, str]]] = defaultdict(set)
        self.aliases: dict[str, set[tuple[str, str]]] = defaultdict(set)
        seen: set[tuple[str, str]] = set()
        for entity in list(cards) + list(roster or []):
            name = str(entity.get("canonical_name") or "").strip()
            entity_class = str(entity.get("entity_class") or "").strip()
            if not name or not entity_class:
                continue
            identity = (name, entity_class)
            if identity not in seen:
                seen.add(identity)
                for key in entity_lookup_keys(name):
                    self.canonical[key].add(identity)
            for alias in _alias_names(entity):
                for key in entity_lookup_keys(alias):
                    self.aliases[key].add(identity)

    def resolve(self, target: str | None) -> tuple[str, str] | None:
        keys = entity_lookup_keys(target)
        if not keys:
            return None
        canon_hits: set[tuple[str, str]] = set()
        for key in keys:
            canon_hits.update(self.canonical.get(key) or ())
        if len(canon_hits) == 1:
            return next(iter(canon_hits))
        if len(canon_hits) > 1:
            return None
        alias_hits: set[tuple[str, str]] = set()
        for key in keys:
            alias_hits.update(self.aliases.get(key) or ())
        if len(alias_hits) == 1:
            return next(iter(alias_hits))
        return None


def prepare_inventory(
    sources: dict[str, dict[str, Any]],
    document_texts: dict[str, str] | None = None,
) -> dict[str, dict[str, Any]]:
    prepared = {}
    texts = document_texts or {}
    for passage_id, row in sources.items():
        item = dict(row)
        folded = _fold_quotes(item["text"])
        item["_folded"] = folded
        title = _document_title(item)
        if title and title in texts:
            item["_document_text"] = texts[title]
        elif item.get("document_text") and "_document_text" not in item:
            item["_document_text"] = item["document_text"]
        if item.get("_document_text"):
            folded_dropcap, index_map = _fold_safe_dropcaps(folded, item["_document_text"])
            if folded_dropcap is not None:
                item["_dropcap_folded"] = folded_dropcap
                item["_dropcap_map"] = index_map
        prepared[passage_id] = item
    return prepared


def _ensure_prepared(sources: dict[str, dict[str, Any]]) -> dict[str, dict[str, Any]]:
    sample = next(iter(sources.values()), None)
    if sample is not None and "_folded" in sample:
        if (sample.get("document_text") or sample.get("_document_text")) and "_document_text" not in sample:
            return prepare_inventory(sources)
        return sources
    return prepare_inventory(sources)


def occurrence_starts(text: str, quote: str) -> tuple[list[int], str | None]:
    """All exact offsets, else all typographic-equivalent offsets. No fuzzy matching."""
    return _occurrence_starts(text, quote, _fold_quotes(text), _fold_quotes(quote))


def _occurrence_starts(text: str, quote: str, folded_text: str, folded_quote: str) -> tuple[list[int], str | None]:
    starts = []
    pos = 0
    while True:
        found = text.find(quote, pos)
        if found < 0:
            break
        starts.append(found)
        pos = found + 1
    if starts:
        return starts, None
    pos = 0
    while True:
        found = folded_text.find(folded_quote, pos)
        if found < 0:
            break
        starts.append(found)
        pos = found + 1
    if starts:
        return starts, "unicode_quotes"
    return [], MISMATCH


def whitespace_spans(text: str, quote: str) -> list[tuple[int, int]]:
    """Contiguous matches that allow only whitespace-run differences.

    Typographic quotes are folded before matching. Offsets stay on the original
    text because the quote fold is a 1:1 character mapping.
    """
    parts = _fold_quotes(quote).split()
    if not parts:
        return []
    pattern = r"\s+".join(re.escape(part) for part in parts)
    return [(match.start(), match.end()) for match in re.finditer(pattern, _fold_quotes(text))]


def casefold_spans(text: str, quote: str) -> list[tuple[int, int]]:
    """Case-insensitive exact substring matches on the original passage text."""
    if not quote:
        return []
    pattern = re.escape(_fold_quotes(quote))
    return [
        (match.start(), match.end())
        for match in re.finditer(pattern, _fold_quotes(text), flags=re.IGNORECASE)
    ]


def token_spans(text: str, quote: str) -> list[tuple[int, int]]:
    """Exact word-sequence matches that tolerate short punctuation gaps."""
    words = re.findall(r"\w+", _fold_quotes(quote))
    if len(words) < 3:
        return []
    pattern = r"[^\w]{1,20}".join(re.escape(word) for word in words)
    return [(match.start(), match.end()) for match in re.finditer(pattern, _fold_quotes(text))]


_DROPCAP_SPLIT = re.compile(r"(^|\n)([A-Z]) ([a-z]+)")
_DROPCAP_DOC_CACHE: dict[tuple[int, str, str], bool] = {}
_FOLDED_DOC_CACHE: dict[int, str] = {}


def _folded_document(document_text: str) -> str:
    key = id(document_text)
    cached = _FOLDED_DOC_CACHE.get(key)
    if cached is None:
        cached = _fold_quotes(document_text)
        _FOLDED_DOC_CACHE[key] = cached
    return cached


def _word_present(haystack: str, needle: str) -> bool:
    if not needle:
        return False
    pattern = rf"(?<!\w){re.escape(needle)}(?!\w)"
    return re.search(pattern, haystack) is not None


def _dropcap_should_fold(letter: str, rest: str, quote: str, document_text: str | None) -> bool:
    joined = letter + rest
    spaced = f"{letter} {rest}"
    folded_quote = _fold_quotes(quote)
    if document_text:
        cache_key = (id(document_text), letter, rest)
        cached = _DROPCAP_DOC_CACHE.get(cache_key)
        if cached is not None:
            return cached
        folded_document = _folded_document(document_text)
        allowed = _word_present(folded_document, joined) and not _word_present(folded_document, spaced)
        _DROPCAP_DOC_CACHE[cache_key] = allowed
        return allowed
    return _word_present(folded_quote, joined) and not _word_present(folded_quote, spaced)


def _fold_safe_dropcaps(
    folded_text: str,
    document_text: str | None,
    quote: str | None = None,
) -> tuple[str, list[int]] | tuple[None, None]:
    pieces: list[str] = []
    index_map: list[int] = []
    last = 0
    changed = False
    for match in _DROPCAP_SPLIT.finditer(folded_text):
        if not _dropcap_should_fold(match.group(2), match.group(3), quote or "", document_text):
            continue
        space_at = match.start() + len(match.group(1)) + 1
        for index in range(last, space_at):
            pieces.append(folded_text[index])
            index_map.append(index)
        last = space_at + 1
        changed = True
    if not changed:
        return None, None
    for index in range(last, len(folded_text)):
        pieces.append(folded_text[index])
        index_map.append(index)
    return "".join(pieces), index_map


def _spans_from_dropcap_fold(haystack: str, index_map: list[int], quote: str) -> list[tuple[int, int]]:
    folded_quote = _fold_quotes(quote)
    spans: list[tuple[int, int]] = []
    pos = 0
    while True:
        found = haystack.find(folded_quote, pos)
        if found < 0:
            break
        start = index_map[found]
        end = index_map[found + len(folded_quote) - 1] + 1
        spans.append((start, end))
        pos = found + 1
    if spans:
        return spans
    haystack_cf = haystack.casefold()
    needle_cf = folded_quote.casefold()
    pos = 0
    while True:
        found = haystack_cf.find(needle_cf, pos)
        if found < 0:
            break
        start = index_map[found]
        end = index_map[found + len(needle_cf) - 1] + 1
        spans.append((start, end))
        pos = found + 1
    return spans


def dropcap_spans(
    text: str,
    quote: str,
    document_text: str | None = None,
    folded_dropcap: str | None = None,
    index_map: list[int] | None = None,
) -> list[tuple[int, int]]:
    """Match quotes against line-start drop-cap spaces such as 'T rue'.

    Passage extraction can insert a space after a decorative initial. Fold a
    split only when the joined form is the attested wording, so ordinary line
    starts such as 'I puzzled' stay unchanged. Offsets stay on the original
    passage text.
    """
    if not quote:
        return []
    if folded_dropcap is not None and index_map is not None:
        return _spans_from_dropcap_fold(folded_dropcap, index_map, quote)
    haystack, mapped = _fold_safe_dropcaps(_fold_quotes(text), document_text, quote)
    if haystack is None or mapped is None:
        return []
    return _spans_from_dropcap_fold(haystack, mapped, quote)


def _compile_quote_patterns(quote: str) -> dict[str, Any]:
    folded = _fold_quotes(quote)
    parts = folded.split()
    words = re.findall(r"\w+", folded)
    return {
        "folded": folded,
        "whitespace": re.compile(r"\s+".join(re.escape(part) for part in parts)) if parts else None,
        "casefold": re.compile(re.escape(folded), flags=re.IGNORECASE) if quote else None,
        "token": re.compile(r"[^\w]{1,20}".join(re.escape(word) for word in words)) if len(words) >= 3 else None,
    }


def _locate_prepared(row: dict[str, Any], quote: str, folded_quote: str) -> tuple[int, str | None]:
    text = row["text"]
    start = text.find(quote)
    if start >= 0:
        if text.find(quote, start + 1) >= 0:
            return -1, AMBIGUOUS
        return start, None
    source = row["_folded"]
    start = source.find(folded_quote)
    if start < 0:
        return -1, MISMATCH
    if source.find(folded_quote, start + 1) >= 0:
        return -1, AMBIGUOUS
    return start, None


def _collect_prepared_hits(
    sources: dict[str, dict[str, Any]],
    quote: str,
    span_finder,
) -> list[dict[str, Any]]:
    hits = []
    for passage_id, row in sources.items():
        for start, end, normalization in span_finder(row, quote):
            hits.append({
                "passage_id": passage_id,
                "start": start,
                "end": end,
                "document": _document_title(row),
                "normalization": normalization,
            })
    return hits


def ground_quote(quote: str, sources: dict[str, dict[str, Any]], document: str | None = None) -> dict[str, Any]:
    """Match one verbatim quote. Never invents spans."""
    if not isinstance(quote, str) or not quote:
        return {"status": "mismatched", "error": MISMATCH, "quote": quote, "candidates": []}
    inventory = _ensure_prepared(sources)
    patterns = _compile_quote_patterns(quote)

    def exact_finder(row, _quote):
        start, error = _locate_prepared(row, quote, patterns["folded"])
        starts, normalization = _occurrence_starts(row["text"], quote, row["_folded"], patterns["folded"])
        if error is None:
            matched = row["text"][start:start + len(quote)]
            return [(start, start + len(quote), None if matched == quote else "unicode_quotes")]
        if error == AMBIGUOUS or len(starts) > 1:
            return [(item, item + len(quote), normalization) for item in starts]
        return []

    def whitespace_finder(row, _quote):
        pattern = patterns["whitespace"]
        if pattern is None:
            return []
        return [(match.start(), match.end(), "whitespace") for match in pattern.finditer(row["_folded"])]

    def casefold_finder(row, _quote):
        pattern = patterns["casefold"]
        if pattern is None:
            return []
        return [(match.start(), match.end(), "casefold") for match in pattern.finditer(row["_folded"])]

    def token_finder(row, _quote):
        pattern = patterns["token"]
        if pattern is None:
            return []
        return [(match.start(), match.end(), "punctuation") for match in pattern.finditer(row["_folded"])]

    def dropcap_finder(row, _quote):
        return [
            (start, end, "dropcap")
            for start, end in dropcap_spans(
                row["text"],
                quote,
                row.get("_document_text"),
                row.get("_dropcap_folded"),
                row.get("_dropcap_map"),
            )
        ]

    hits = _collect_prepared_hits(inventory, quote, exact_finder)
    if not hits:
        hits = _collect_prepared_hits(inventory, quote, whitespace_finder)
    if not hits:
        hits = _collect_prepared_hits(inventory, quote, casefold_finder)
    if not hits:
        hits = _collect_prepared_hits(inventory, quote, token_finder)
    if not hits:
        hits = _collect_prepared_hits(inventory, quote, dropcap_finder)
    candidates = [
        {
            "passage_id": item["passage_id"],
            "start": item["start"],
            "end": item["end"],
            "document": item["document"],
        }
        for item in hits
    ]
    if not hits:
        return {"status": "mismatched", "error": MISMATCH, "quote": quote, "document": document, "candidates": []}

    filtered = hits
    if document:
        wanted = _norm_title(document)
        matched_docs = [row for row in hits if _norm_title(row.get("document")) == wanted]
        if not matched_docs:
            return {
                "status": "mismatched",
                "error": DOCUMENT_MISMATCH,
                "quote": quote,
                "document": document,
                "candidates": candidates,
            }
        filtered = matched_docs

    chosen = None
    candidate_count = len(filtered)
    if len(filtered) == 1:
        chosen = filtered[0]
    elif 2 <= len(filtered) <= 3 and len(quote.split()) >= 4:
        chosen = min(filtered, key=lambda item: (item["passage_id"], item["start"]))
    if chosen is not None:
        row = inventory[chosen["passage_id"]]
        exact = row["text"][chosen["start"]:chosen["end"]]
        span = {
            "passage_id": row["id"],
            "source_id": row["source_id"],
            "quote": exact,
            "start": chosen["start"],
            "end": chosen["end"],
        }
        if exact != quote:
            span.update(normalization=chosen.get("normalization") or "unicode_quotes", extraction_quote=quote)
        result = {
            "status": "matched",
            "quote": quote,
            "document": document,
            "span": span,
            "candidates": candidates,
        }
        if candidate_count > 1:
            result["candidate_count"] = candidate_count
        return result
    return {
        "status": "ambiguous",
        "error": AMBIGUOUS,
        "quote": quote,
        "document": document,
        "candidates": candidates,
    }


def _passage_context(row: dict[str, Any], start: int, end: int, window_chars: int = 2000) -> str:
    """Extract surrounding context around a matched quote span for attribution checks."""
    text = row["text"]
    ctx_start = max(0, start - window_chars)
    ctx_end = min(len(text), end + window_chars)
    return text[ctx_start:ctx_end]


def build_entity_registry(
    cards: list[dict[str, Any]],
    roster: list[dict[str, Any]] | None = None,
) -> dict[str, dict[str, Any]]:
    """Build a corpus-agnostic registry mapping FULL name/alias variants to canonical entities.

    Only registers full multi-word names and distinctive single-word names (len >= 4).
    Does NOT register individual first/last name parts (too ambiguous).
    Returns a dict mapping normalized name keys to entity identities.
    """
    # Common English words that should NOT be registered as entity name variants
    STOPWORDS = {
        "the", "a", "an", "of", "and", "or", "but", "in", "on", "at", "to", "for",
        "with", "by", "from", "as", "is", "was", "are", "were", "be", "been", "being",
        "have", "has", "had", "do", "does", "did", "will", "would", "could", "should",
        "may", "might", "must", "can", "this", "that", "these", "those", "i", "you",
        "he", "she", "it", "we", "they", "me", "him", "her", "us", "them", "my", "your",
        "his", "its", "our", "their", "mine", "yours", "hers", "ours", "theirs",
        "am", "case", "affair", "club", "assignment", "event", "death", "attack",
        "trial", "debate",
    }
    
    registry: dict[str, dict[str, Any]] = {}
    
    def _is_meaningful_variant(variant: str) -> bool:
        """Check if a variant is distinctive enough to be an entity name.
        Only full names (multi-word) or very distinctive single words (len >= 4)."""
        v = variant.strip()
        if len(v) < 2:
            return False
        if v.casefold() in STOPWORDS:
            return False
        # Multi-word full names are meaningful
        if len(v.split()) >= 2:
            return True
        # Single words must be quite distinctive (len >= 4, not stopwords)
        return len(v) >= 4
    
    def _register_entity(entity: dict[str, Any]):
        canonical_name = str(entity.get("canonical_name") or "").strip()
        entity_class = str(entity.get("entity_class") or "").strip()
        if not canonical_name or not entity_class:
            return
        
        # Collect FULL name variants + last names + distinctive aliases
        # Do NOT register first names (too common/ambiguous)
        variants = {canonical_name}
        parts = canonical_name.split()
        if len(parts) >= 2:
            # Register last name if distinctive (len >= 4, not stopword)
            last = parts[-1]
            if _is_meaningful_variant(last):
                variants.add(last)
        normalized = normalize_entity_key(canonical_name)
        if normalized and _is_meaningful_variant(normalized):
            variants.add(normalized)
        
        # Add FULL aliases + last names of aliases (no first names)
        for alias in entity.get("aliases") or []:
            if isinstance(alias, dict):
                alias_name = str(alias.get("name") or "").strip()
            else:
                alias_name = str(alias or "").strip()
            if alias_name and _is_meaningful_variant(alias_name):
                variants.add(alias_name)
                alias_parts = alias_name.split()
                if len(alias_parts) >= 2:
                    # Register last name of alias if distinctive
                    last = alias_parts[-1]
                    if _is_meaningful_variant(last):
                        variants.add(last)
                alias_norm = normalize_entity_key(alias_name)
                if alias_norm and _is_meaningful_variant(alias_norm):
                    variants.add(alias_norm)
        
        # Filter to meaningful variants
        variants = {v for v in variants if _is_meaningful_variant(v)}
        if not variants:
            return
        
        identity = (canonical_name, entity_class)
        for variant in variants:
            key = variant.casefold()
            if key not in registry:
                registry[key] = {
                    "canonical_name": canonical_name,
                    "entity_class": entity_class,
                    "variants": set(),
                    "identities": set(),
                }
            registry[key]["variants"].add(variant)
            registry[key]["identities"].add(identity)
    
    for card in cards:
        _register_entity(card)
    for entity in roster or []:
        _register_entity(entity)
    
    return registry


def build_document_neighborhood(
    sources: dict[str, dict[str, Any]],
    neighbor_count: int = 2,
) -> dict[str, list[str]]:
    """Build a mapping from passage_id to neighboring passage_ids in the same document.

    Passages are ordered by their position in the sources dict (which preserves
    document/paragraph ordering). Neighbors are ±neighbor_count passages within
    the same document (same 'book' field).
    """
    # Group passage IDs by document, preserving order
    doc_passages: dict[str, list[str]] = defaultdict(list)
    for passage_id, row in sources.items():
        doc = _document_title(row)
        doc_passages[doc].append(passage_id)
    
    # Build neighborhood mapping
    neighborhood: dict[str, list[str]] = {}
    for doc, pids in doc_passages.items():
        for idx, pid in enumerate(pids):
            start = max(0, idx - neighbor_count)
            end = min(len(pids), idx + neighbor_count + 1)
            neighborhood[pid] = pids[start:end]
    
    return neighborhood


def _name_variants(name: str) -> set[str]:
    """Generate corpus-agnostic name variants for matching."""
    variants = {name}
    parts = name.split()
    if len(parts) >= 2:
        variants.add(parts[0])  # first name
        variants.add(parts[-1])  # last name
    # Also add normalized version (lowercase, no articles)
    normalized = normalize_entity_key(name)
    if normalized:
        variants.add(normalized)
    return {v for v in variants if v and len(v) >= 2}


def _name_in_text(name: str, text: str) -> bool:
    """Check if any variant of a name appears in text (case-insensitive)."""
    text_lower = text.lower()
    for variant in _name_variants(name):
        if variant.lower() in text_lower:
            return True
    return False


def _registry_lookup(
    text: str,
    registry: dict[str, dict[str, Any]],
) -> set[tuple[str, str]]:
    """Find all registered entities whose name/alias variants appear in text.

    Returns a set of (canonical_name, entity_class) tuples.
    Handles cases where multiple entities share a variant key.
    """
    text_lower = text.lower()
    found = set()
    for key, entry in registry.items():
        # Check if any variant of this key appears in the text
        for variant in entry["variants"]:
            if variant.casefold() in text_lower:
                # Add all identities associated with this key
                for identity in entry.get("identities", {(entry["canonical_name"], entry["entity_class"])}):
                    found.add(identity)
                break
    return found


def _extract_asserted_entities(
    text: str,
    registry: dict[str, dict[str, Any]],
) -> set[tuple[str, str]]:
    """Extract which registered entities are mentioned in a text field.

    Uses the registry to match known entity names/aliases, avoiding false
    positives from sentence-initial words or months.
    """
    return _registry_lookup(text, registry)


def _is_pronoun_only_quote(quote: str) -> bool:
    """Detect quotes that are primarily first-person or third-person pronouns.

    A quote is considered pronoun-only if >= 20% of its words are pronouns
    (including common contractions) and it contains no obvious proper nouns
    (capitalized words in the middle of the quote that aren't pronouns).
    """
    words = quote.lower().split()
    if len(words) < 3:
        return False
    pronouns = {
        "i", "my", "me", "mine", "myself", "he", "she", "they", "him", "her", "them",
        "his", "hers", "their", "we", "our", "us", "i've", "i'm", "i'll", "i'd",
        "he's", "she's", "they're", "we're", "we've", "it's", "that", "this", "these",
        "those", "there", "here", "then", "than", "when", "where", "what", "which",
    }
    pronoun_count = sum(1 for w in words if w.strip(".,!?;:'\"") in pronouns)
    # Look for proper nouns: capitalized words in positions 1+ (not sentence-initial)
    # that are not pronouns/determiners
    quote_words = quote.split()
    for i, w in enumerate(quote_words):
        if i == 0:
            continue  # Skip sentence-initial word
        cleaned = w.strip(".,!?;:'\"")
        if len(cleaned) > 1 and cleaned[0].isupper() and cleaned.lower() not in pronouns:
            return False  # Has a proper noun, not pronoun-only
    return pronoun_count / len(words) >= 0.20


def build_document_entity_index(
    sources: dict[str, dict[str, Any]],
    registry: dict[str, dict[str, Any]],
) -> dict[str, set[tuple[str, str]]]:
    """Build an index mapping document titles to entities mentioned in that document.

    Returns {document_title: set of (canonical_name, entity_class)}.
    This allows checking if an entity appears ANYWHERE in a document,
    not just in a specific passage.
    """
    doc_entities: dict[str, set[tuple[str, str]]] = defaultdict(set)
    for passage_id, row in sources.items():
        doc = _document_title(row)
        text = row["text"]
        entities = _registry_lookup(text, registry)
        doc_entities[doc].update(entities)
    return dict(doc_entities)


def check_entity_attribution(
    card: dict[str, Any],
    grounding_row: dict[str, Any],
    asserted_entities: set[tuple[str, str]],
    sources: dict[str, Any],
    registry: dict[str, dict[str, Any]],
    neighborhood: dict[str, list[str]],
    doc_entity_index: dict[str, set[tuple[str, str]]] | None = None,
) -> dict[str, Any]:
    """Verify that asserted entities are supported by the matched passage neighborhood.

    Uses a registry of known entities/aliases and checks:
    1. The matched passage plus its ±2 neighbor passages in the same document
    2. Optionally, whether entities appear anywhere in the document

    Returns a dict with 'status' ('verified', 'attribution_mismatch', 'pronoun_orphan')
    and 'reason' describing the issue.
    """
    if grounding_row.get("status") != "matched":
        return {"status": "not_matched", "reason": grounding_row.get("error", "unknown")}
    
    span = grounding_row.get("span")
    if not span:
        return {"status": "not_matched", "reason": "no span"}
    
    passage_id = span.get("passage_id")
    if passage_id not in sources:
        return {"status": "not_matched", "reason": "passage not found"}
    
    # Build neighborhood context: matched passage + ±2 neighbors in same document
    neighbor_ids = neighborhood.get(passage_id, [passage_id])
    context_parts = []
    for nid in neighbor_ids:
        if nid in sources:
            nrow = sources[nid]
            if nid == passage_id:
                # Include full context around the quote in the matched passage
                context_parts.append(_passage_context(nrow, span.get("start", 0), span.get("end", 0)))
            else:
                context_parts.append(nrow["text"])
    context = "\n".join(context_parts)
    
    # Get the actual document of the matched passage
    matched_row = sources[passage_id]
    actual_doc = _document_title(matched_row)
    claimed_doc = grounding_row.get("document")
    
    canonical_name = card.get("canonical_name", "")
    canonical_class = card.get("entity_class", "")
    quote = grounding_row.get("quote", "")
    
    # Check 0: Document mismatch (claimed vs actual)
    doc_mismatch = False
    if claimed_doc and actual_doc:
        if _norm_title(claimed_doc) != _norm_title(actual_doc):
            doc_mismatch = True
    
    # Check 1: Pronoun-only quote where card owner is not identifiable in neighborhood
    # Only applies to person-class cards (organizations/events/publications don't appear as speakers)
    # Reject if: owner not found in neighborhood/document, OR there's a document mismatch
    # (a pronoun-only quote from a different document cannot be reliably attributed)
    if _is_pronoun_only_quote(quote) and canonical_class == "person":
        owner_entities = _registry_lookup(context, registry)
        owner_found = any(
            cn == canonical_name and ec == canonical_class
            for cn, ec in owner_entities
        )
        # Also check if owner appears anywhere in the document
        if not owner_found and doc_entity_index is not None:
            doc_entities = doc_entity_index.get(actual_doc, set())
            owner_found = any(
                cn == canonical_name and ec == canonical_class
                for cn, ec in doc_entities
            )
        
        if not owner_found or doc_mismatch:
            return {
                "status": "pronoun_orphan",
                "reason": PRONOUN_ORPHAN,
                "passage_id": passage_id,
                "neighbor_ids": neighbor_ids,
                "document": actual_doc,
                "claimed_document": claimed_doc,
                "doc_mismatch": doc_mismatch,
                "context_preview": context[:300],
                "entities_in_neighborhood": list(owner_entities)[:5],
            }
    
    # Check 2: Asserted entities (relationship targets) must appear in the passage neighborhood
    # For claims, we don't check fact-mentioned entities (facts naturally mention other entities)
    # The pronoun orphan check above handles claim attribution
    if asserted_entities:
        neighborhood_entities = _registry_lookup(context, registry)
        missing_from_neighborhood = asserted_entities - neighborhood_entities
        
        if missing_from_neighborhood:
            return {
                "status": "attribution_mismatch",
                "reason": ATTRIBUTION_MISMATCH,
                "missing_entities": [
                    {"canonical_name": cn, "entity_class": ec}
                    for cn, ec in missing_from_neighborhood
                ],
                "passage_id": passage_id,
                "neighbor_ids": neighbor_ids,
                "document": actual_doc,
                "claimed_document": claimed_doc,
                "doc_mismatch": doc_mismatch,
                "context_preview": context[:300],
                "entities_in_neighborhood": list(neighborhood_entities)[:5],
            }
    
    result = {"status": "verified", "passage_id": passage_id, "neighbor_ids": neighbor_ids}
    if doc_mismatch:
        result["doc_mismatch"] = True
        result["claimed_document"] = claimed_doc
        result["actual_document"] = actual_doc
    return result


def collect_card_quotes(card: dict[str, Any]) -> list[dict[str, Any]]:
    quotes = []
    owner = f"{card['entity_class']}:{card['canonical_name']}"
    for index, alias in enumerate(card.get("aliases") or []):
        quotes.append({
            "owner": owner,
            "kind": "alias",
            "index": index,
            "quote": alias["quote"],
            "document": alias.get("document"),
            "canonical_name": card["canonical_name"],
            "entity_class": card["entity_class"],
        })
    for index, claim in enumerate(card.get("claims") or []):
        quotes.append({
            "owner": owner,
            "kind": "claim",
            "index": index,
            "quote": claim["quote"],
            "document": claim.get("document"),
            "canonical_name": card["canonical_name"],
            "entity_class": card["entity_class"],
        })
        if claim.get("resolution_quote"):
            quotes.append({
                "owner": owner,
                "kind": "resolution_quote",
                "index": index,
                "quote": claim["resolution_quote"],
                "document": claim.get("document"),
                "canonical_name": card["canonical_name"],
                "entity_class": card["entity_class"],
            })
    for index, relation in enumerate(card.get("relationships") or []):
        quotes.append({
            "owner": owner,
            "kind": "relationship",
            "index": index,
            "quote": relation["quote"],
            "document": relation.get("document"),
            "canonical_name": card["canonical_name"],
            "entity_class": card["entity_class"],
        })
    return quotes


def _init_ground_worker(inventory: dict[str, dict[str, Any]]) -> None:
    global _GROUND_INVENTORY
    _GROUND_INVENTORY = inventory


def _ground_quote_item(item: dict[str, Any]) -> dict[str, Any]:
    inventory = _GROUND_INVENTORY
    if inventory is None:
        raise RuntimeError("grounding worker inventory is not initialized")
    grounded = ground_quote(item["quote"], inventory, item.get("document"))
    return {**item, **grounded}


def _ground_quote_items(
    items: list[dict[str, Any]],
    inventory: dict[str, dict[str, Any]],
    workers: int | None = None,
) -> list[dict[str, Any]]:
    if not items:
        return []
    cpu = os.cpu_count() or 1
    worker_count = cpu if workers is None else max(1, workers)
    use_pool = worker_count > 1 and (workers is not None or len(items) >= PARALLEL_QUOTE_THRESHOLD)
    if not use_pool:
        return [{**item, **ground_quote(item["quote"], inventory, item.get("document"))} for item in items]
    worker_count = min(worker_count, len(items))
    try:
        with ProcessPoolExecutor(
            max_workers=worker_count,
            initializer=_init_ground_worker,
            initargs=(inventory,),
            mp_context=get_context("fork"),
        ) as pool:
            return list(pool.map(_ground_quote_item, items, chunksize=max(1, len(items) // (worker_count * 4))))
    except Exception:
        return [{**item, **ground_quote(item["quote"], inventory, item.get("document"))} for item in items]


def ground_cards(
    cards: list[dict[str, Any]],
    sources: dict[str, dict[str, Any]],
    *,
    workers: int | None = None,
    check_attribution: bool = True,
    roster: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    inventory = prepare_inventory(source_inventory(sources.values() if isinstance(sources, dict) else sources))
    items = []
    card_by_owner = {}
    for card in cards:
        owner = f"{card['entity_class']}:{card['canonical_name']}"
        card_by_owner[owner] = card
        items.extend(collect_card_quotes(card))
    results = _ground_quote_items(items, inventory, workers=workers)
    
    # Perform entity-attribution checks on matched quotes
    if check_attribution:
        # Build entity registry, document neighborhood, and document entity index
        registry = build_entity_registry(cards, roster)
        neighborhood = build_document_neighborhood(inventory, neighbor_count=2)
        doc_entity_index = build_document_entity_index(inventory, registry)
        
        for row in results:
            if row.get("status") != "matched":
                continue
            owner = row.get("owner")
            card = card_by_owner.get(owner)
            if not card:
                continue
            kind = row.get("kind")
            index = row.get("index")
            canonical_name = card.get("canonical_name", "")
            
            # Extract asserted entities using the registry (not naive regex)
            # For relationships: check target entity appears in neighborhood
            # For claims: don't extract from fact (facts naturally mention other entities)
            #   - pronoun orphan check handles claim attribution
            # For aliases: check alias name appears in quote
            asserted_entities: set[tuple[str, str]] = set()
            if kind == "relationship":
                relationships = card.get("relationships") or []
                if index < len(relationships):
                    rel = relationships[index]
                    target = rel.get("target", "")
                    if target:
                        asserted_entities |= _extract_asserted_entities(target, registry)
            elif kind == "alias":
                aliases = card.get("aliases") or []
                if index < len(aliases):
                    alias = aliases[index]
                    alias_name = alias.get("name", "")
                    if alias_name:
                        asserted_entities = _extract_asserted_entities(alias_name, registry)
            # For claims: no asserted entities extracted (pronoun orphan check handles it)
            
            # Remove the card owner from asserted entities (we check OTHER entities)
            asserted_entities = {
                (cn, ec) for cn, ec in asserted_entities
                if not (cn == canonical_name and ec == card.get("entity_class"))
            }
            
            # Always run attribution check for matched quotes
            attribution = check_entity_attribution(
                card, row, asserted_entities, inventory, registry, neighborhood, doc_entity_index
            )
            row["attribution"] = attribution
    
    matched = [row for row in results if row["status"] == "matched"]
    ambiguous = [row for row in results if row["status"] == "ambiguous"]
    mismatched = [row for row in results if row["status"] == "mismatched"]
    attribution_issues = [row for row in results if row.get("attribution", {}).get("status") in ("attribution_mismatch", "pronoun_orphan")]
    public_sources = {
        passage_id: {key: value for key, value in row.items() if not key.startswith("_")}
        for passage_id, row in inventory.items()
    }
    return {
        "sources": public_sources,
        "quotes": results,
        "total_quotes": len(results),
        "matched_quotes": len(matched),
        "ambiguous_quotes": len(ambiguous),
        "mismatched_quotes": len(mismatched),
        "attribution_issues": len(attribution_issues),
        "quote_match_rate": (len(matched) / len(results)) if results else 0.0,
    }


def _claim_dedup_key(claim: dict[str, Any]) -> tuple:
    value = claim.get("value")
    if isinstance(value, str):
        value = " ".join(value.casefold().split())
    return (
        claim.get("subject"),
        claim.get("kind"),
        claim.get("predicate"),
        claim.get("object"),
        claim.get("property"),
        value,
        bool(claim.get("negated")),
    )


def _merge_claim_support(kept: dict[str, Any], extra: dict[str, Any]) -> None:
    for field in ("support", "extraction_context", "context_passage_ids", "previous_relationships"):
        if field in kept or field in extra:
            kept[field] = sorted(set((kept.get(field) or []) + (extra.get(field) or [])))
    kept["provenance"] = list(kept.get("provenance") or []) + list(extra.get("provenance") or [])


def dedupe_claims(claims: list[dict[str, Any]]) -> list[dict[str, Any]]:
    kept: dict[tuple, dict[str, Any]] = {}
    order: list[tuple] = []
    for claim in claims:
        key = _claim_dedup_key(claim)
        if key not in kept:
            kept[key] = claim
            order.append(key)
        else:
            _merge_claim_support(kept[key], claim)
    return [kept[key] for key in order]


def dedupe_merged_claims(data: dict[str, Any]) -> dict[str, Any]:
    """Collapse identical claims after target resolution, keeping the first claim id."""
    kept: dict[tuple, dict[str, Any]] = {}
    order: list[tuple] = []
    redirects = dict(data.get("redirects") or {})
    for claim in data.get("claims") or []:
        key = _claim_dedup_key(claim)
        if key not in kept:
            kept[key] = claim
            order.append(key)
            continue
        winner = kept[key]
        _merge_claim_support(winner, claim)
        if claim.get("id") and winner.get("id") and claim["id"] != winner["id"]:
            redirects[claim["id"]] = winner["id"]
    data["claims"] = [kept[key] for key in order]
    id_map = {old: new for old, new in redirects.items()}
    claim_ids = {claim["id"] for claim in data["claims"] if claim.get("id")}
    relationships = []
    for relation in data.get("relationships") or []:
        mapped = []
        for cid in relation.get("claims") or []:
            mapped.append(id_map.get(cid, cid))
        relation["claims"] = [cid for cid in dict.fromkeys(mapped) if cid in claim_ids]
        if relation["claims"]:
            relationships.append(relation)
    data["relationships"] = relationships
    names = []
    for name in data.get("names") or []:
        claim_id = id_map.get(name.get("claim_id"), name.get("claim_id"))
        if claim_id in claim_ids:
            names.append({**name, "claim_id": claim_id})
    data["names"] = names
    for view in (data.get("views") or {}).values():
        for topic in view.get("topics") or []:
            topic["claims"] = [id_map.get(cid, cid) for cid in topic.get("claims") or [] if id_map.get(cid, cid) in claim_ids]
            rel_ids = {relation["id"] for relation in relationships}
            topic["relationships"] = [rid for rid in topic.get("relationships") or [] if rid in rel_ids]
    data["redirects"] = redirects
    return data


def collapse_unknown_entities(windows: list[dict[str, Any]], reserved_ids: set[str]) -> list[dict[str, Any]]:
    clusters: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for window in windows:
        for entity in window["entities"]:
            if entity.get("class") == "unknown" and entity["id"] not in reserved_ids:
                clusters[normalize_entity_key(entity["label"]) or collapse_ws(entity["label"]).casefold()].append(entity)
    remap: dict[str, tuple[str, str]] = {}
    for members in clusters.values():
        label = min((member["label"] for member in members), key=_label_rank)
        new_id = _entity_id(label, "unknown")
        for member in members:
            remap[member["id"]] = (new_id, label)
    if not remap:
        return windows
    rewritten = []
    for window in windows:
        entities = []
        seen = {}
        for entity in window["entities"]:
            new_id, label = remap.get(entity["id"], (entity["id"], entity["label"]))
            current = seen.get(new_id)
            if current is None:
                stored = dict(entity)
                stored["id"] = new_id
                stored["label"] = label if entity["id"] in remap else entity["label"]
                seen[new_id] = stored
                entities.append(stored)
            else:
                current["mention_evidence"] = sorted(set(current["mention_evidence"] + entity["mention_evidence"]))
        claims = []
        for claim in window["claims"]:
            updated = dict(claim)
            if updated.get("object") in remap:
                updated["object"] = remap[updated["object"]][0]
            if updated.get("subject") in remap:
                updated["subject"] = remap[updated["subject"]][0]
            claims.append(updated)
        rewritten.append({**window, "entities": entities, "claims": dedupe_claims(claims)})
    return rewritten


def _slug(value: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "_", value.casefold()).strip("_")
    return slug or "related"


def _entity_id(canonical_name: str, entity_class: str) -> str:
    return stable_id("entity", {"canonical_name": canonical_name, "class": entity_class})


def _topic_for(claim_topic: str, entity_class: str) -> str:
    allowed = TOPICS[entity_class]
    return claim_topic if claim_topic in allowed else "Other"


def _attribution(status: str) -> dict[str, Any]:
    mode = "allegation" if status == "alleged_unverified" else "narration"
    return {
        "mode": mode,
        "asserted_by": None,
        "apparent_author": None,
        "established_author": None,
        "forgery": "not_applicable",
    }


def _evidence_record(span: dict[str, Any], window_id: str) -> dict[str, Any]:
    eid = stable_id("evidence", span)
    record = dict(id=eid, **span, validation="source_valid", manual_review="unreviewed", extraction_windows=[window_id])
    return record


def _lookup_grounding(grounding_index, owner, kind, index):
    return grounding_index.get((owner, kind, index))


def cards_to_windows(cards: list[dict[str, Any]], grounding: dict[str, Any], roster: list[dict[str, Any]] | None = None):
    sources = grounding["sources"]
    grounding_index = {(row["owner"], row["kind"], row["index"]): row for row in grounding["quotes"]}
    resolver = EntityResolver(cards, roster)
    reserved_ids = {_entity_id(card["canonical_name"], card["entity_class"]) for card in cards}
    windows = []
    dropped = []
    for card in cards:
        owner = f"{card['entity_class']}:{card['canonical_name']}"
        window_id = stable_id("teacher_window", {"canonical_name": card["canonical_name"], "class": card["entity_class"]})
        entity_id = _entity_id(card["canonical_name"], card["entity_class"])
        evidence = {}
        mention = []
        claims = []
        extra_entities = {}

        def _accept(kind, index):
            row = _lookup_grounding(grounding_index, owner, kind, index)
            if not row or row["status"] != "matched":
                dropped.append(row or {"owner": owner, "kind": kind, "index": index, "status": "missing"})
                return None
            # Check entity-attribution status
            attribution = row.get("attribution")
            if attribution and attribution.get("status") in ("attribution_mismatch", "pronoun_orphan"):
                dropped.append({
                    "owner": owner,
                    "kind": kind,
                    "index": index,
                    "status": "attribution_rejected",
                    "reason": attribution.get("reason"),
                    "missing_entities": attribution.get("missing_entities"),
                    "neighbor_ids": attribution.get("neighbor_ids"),
                    "entities_in_neighborhood": attribution.get("entities_in_neighborhood"),
                })
                return None
            record = _evidence_record(row["span"], window_id)
            evidence[record["id"]] = record
            return record["id"]

        accepted_alias_eids: dict[int, str] = {}
        for index, alias in enumerate(card.get("aliases") or []):
            eid = _accept("alias", index)
            if eid:
                mention.append(eid)
                accepted_alias_eids[index] = eid
        for index, claim in enumerate(card.get("claims") or []):
            support = []
            eid = _accept("claim", index)
            if eid:
                support.append(eid)
            if claim.get("resolution_quote"):
                rid = _accept("resolution_quote", index)
                if rid:
                    support.append(rid)
            if not support:
                continue
            mention.extend(support)
            status = claim["epistemic_status"]
            claims.append({
                "kind": "property",
                "subject": entity_id,
                "predicate": "has_property",
                "object": None,
                "property": _slug(claim["topic"]),
                "value": claim["fact"],
                "unit": None,
                "time": None,
                "modality": "asserted",
                "negated": status == "false_premise_disproven",
                "attribution": _attribution(status),
                "support_assessment": {
                    "status": "supported" if status != "alleged_unverified" else "uncertain",
                    "reason": claim.get("resolution") or claim.get("held_by") or "",
                },
                "support": support,
                "validation": "source_valid",
                "accepted": True,
                "manual_review": "unreviewed",
                "context_passage_ids": [],
                "extraction_context": [row["span"]["passage_id"] for row in grounding["quotes"] if row.get("owner") == owner and row["status"] == "matched"],
                "provenance": [{"window_id": window_id, "claim_index": len(claims), "topic": _topic_for(claim["topic"], card["entity_class"])}],
            })
        for index, alias in enumerate(card.get("aliases") or []):
            support_id = accepted_alias_eids.get(index)
            if not support_id:
                continue
            row = _lookup_grounding(grounding_index, owner, "alias", index)
            if not row or row["status"] != "matched":
                continue
            claims.append({
                "kind": "property",
                "subject": entity_id,
                "predicate": "has_property",
                "object": None,
                "property": "nickname",
                "value": alias["name"],
                "unit": None,
                "time": None,
                "modality": "asserted",
                "negated": False,
                "attribution": _attribution("verified_fact"),
                "support_assessment": {"status": "supported", "reason": alias.get("context") or ""},
                "support": [support_id],
                "validation": "source_valid",
                "accepted": True,
                "manual_review": "unreviewed",
                "context_passage_ids": [],
                "extraction_context": [row["span"]["passage_id"]],
                "provenance": [{"window_id": window_id, "claim_index": len(claims)}],
            })
        for index, relation in enumerate(card.get("relationships") or []):
            eid = _accept("relationship", index)
            if not eid:
                continue
            mention.append(eid)
            target_name = relation["target"]
            resolved = resolver.resolve(target_name)
            if resolved:
                target_label, target_class = resolved
            else:
                target_label, target_class = target_name, "unknown"
            target_id = _entity_id(target_label, target_class)
            extra_entities[target_id] = {
                "id": target_id,
                "label": target_label,
                "class": target_class,
                "mention_evidence": [eid],
                "identity_match": None,
            }
            claims.append({
                "kind": "relationship",
                "subject": entity_id,
                "predicate": _slug(relation["relation"]),
                "object": target_id,
                "property": "role",
                "value": relation["relation"],
                "unit": None,
                "time": {"text": relation["qualification"], "certainty": "explicit"} if relation.get("qualification") else None,
                "modality": "asserted",
                "negated": False,
                "attribution": _attribution("verified_fact"),
                "support_assessment": {"status": "supported", "reason": ""},
                "support": [eid],
                "validation": "source_valid",
                "accepted": True,
                "manual_review": "unreviewed",
                "context_passage_ids": [],
                "extraction_context": [grounding_index[(owner, "relationship", index)]["span"]["passage_id"]],
                "provenance": [{"window_id": window_id, "claim_index": len(claims)}],
            })
        mention = list(dict.fromkeys(mention))
        if not mention:
            dropped.append({"owner": owner, "status": "ungrounded_entity"})
            continue
        entities = [{
            "id": entity_id,
            "label": card["canonical_name"],
            "class": card["entity_class"],
            "mention_evidence": mention,
            "identity_match": None,
        }]
        for extra in extra_entities.values():
            if extra["id"] != entity_id:
                entities.append(extra)
        windows.append({
            "window_id": window_id,
            "entities": entities,
            "references": [],
            "claims": dedupe_claims(claims),
            "evidence": list(evidence.values()),
            "invalid": [],
            "context": list(sources),
        })
    return collapse_unknown_entities(windows, reserved_ids), dropped


def build_teacher_artifact(
    *,
    cards: list[dict[str, Any]],
    sources,
    root: Path,
    collection: str,
    corpus: str | None = None,
    corpus_checksum: str,
    roster: list[dict[str, Any]] | None = None,
    model: dict[str, Any] | None = None,
    extra_contract: dict[str, Any] | None = None,
) -> dict[str, Any]:
    inventory = source_inventory(sources.values() if isinstance(sources, dict) else sources)
    grounding = ground_cards(cards, inventory, roster=roster)
    windows, dropped = cards_to_windows(cards, grounding, roster)
    if not windows:
        raise ValueError("no grounded teacher entities")
    data = merge_windows(windows)
    data = dedupe_merged_claims(data)
    data["failed_windows"] = []
    data["sources"] = inventory
    data["teacher_grounding"] = {
        "total_quotes": grounding["total_quotes"],
        "matched_quotes": grounding["matched_quotes"],
        "ambiguous_quotes": grounding["ambiguous_quotes"],
        "mismatched_quotes": grounding["mismatched_quotes"],
        "attribution_issues": grounding.get("attribution_issues", 0),
        "quote_match_rate": grounding["quote_match_rate"],
        "dropped": dropped,
        "quotes": grounding["quotes"],
    }
    contract = {
        "schema": SCHEMA_VERSION,
        "schema_hash": digest(schema()),
        "validation": VALIDATION_VERSION,
        "merge": MERGE_VERSION,
        "views": VIEW_VERSION,
        "topics": TOPICS,
        "teacher": {
            **(extra_contract or {"kind": "teacher-generated-entity-cards"}),
            "target_resolution": TARGET_RESOLUTION_VERSION,
        },
        "model": model or {"provider": "llama-server", "name": "teacher"},
        "collection": collection,
        "corpus": corpus or corpus_id(),
        "corpus_checksum": corpus_checksum,
        "sources": digest(list(inventory.values())),
        "cards": digest(cards),
    }
    build_id = digest(contract)
    artifact_id = "ec2_" + build_id
    directory = Path(root) / "entity-card-artifacts" / "builds" / build_id
    directory.mkdir(parents=True, exist_ok=True)
    if (directory / "manifest.json").exists():
        manifest = resolve_artifact(artifact_id, root=root, collection=collection, corpus_checksum=corpus_checksum)
        loaded_manifest, loaded = load_artifact(artifact_id, root=root, collection=collection, corpus_checksum=corpus_checksum)
        return {"manifest": loaded_manifest, "data": loaded, "grounding": grounding, "dropped": dropped, "reused": True}
    for claim in data["claims"] + data["rejected"]:
        for origin in claim["provenance"]:
            origin["build_id"] = build_id
    atomic_json(directory / "cards.json", data)
    atomic_json(directory / "contract.json", contract)
    filenames = ["cards.json", "contract.json"]
    manifest = {
        "artifact_id": artifact_id,
        "state": "complete",
        "build_id": build_id,
        "contract": contract,
        "schema": SCHEMA_VERSION,
        "views_version": VIEW_VERSION,
        "collection": collection,
        "corpus": corpus or corpus_id(),
        "corpus_checksum": corpus_checksum,
        "windows": len(windows),
        "windows_completed": len(windows),
        "failed_windows": [],
        "outputs": {name: checksum(directory / name) for name in filenames},
    }
    if manifest["build_id"] != digest(manifest["contract"]) or artifact_id != "ec2_" + manifest["build_id"]:
        raise ValueError("entity artifact build contract mismatch")
    atomic_json(directory / "manifest.json", manifest)
    resolved = resolve_artifact(artifact_id, root=root, collection=collection, corpus_checksum=corpus_checksum)
    loaded_manifest, loaded = load_artifact(artifact_id, root=root, collection=collection, corpus_checksum=corpus_checksum)
    verify_sources(loaded, inventory)
    projected = project(loaded_manifest, loaded)
    if projected.get("format") != "entity-claims-v2":
        raise ValueError("projected artifact format mismatch")
    return {
        "manifest": resolved,
        "data": loaded,
        "projection": projected,
        "grounding": grounding,
        "dropped": dropped,
        "reused": False,
    }


def load_pass1_roster(path: Path) -> list[dict[str, Any]]:
    """Read Pass 1 roster entities from roster.json or a pass1.jsonl ledger."""
    path = Path(path)
    if path.suffix == ".jsonl":
        from app.entity_cards.build import read_rows
        latest: dict[str, dict[str, Any]] = {}
        for row in read_rows(path):
            if row.get("status") == "success" and isinstance(row.get("payload"), dict):
                latest[str(row.get("target_key") or "")] = row["payload"]
        roster: list[dict[str, Any]] = []
        for payload in latest.values():
            roster.extend(payload.get("entities") or [])
        return roster
    payload = json.loads(path.read_text(encoding="utf-8"))
    if isinstance(payload, dict) and "roster" in payload:
        return list(payload["roster"])
    if isinstance(payload, dict) and "entities" in payload:
        return list(payload["entities"])
    return list(payload)


def roster_to_windows(roster: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Build preview entity-claims-v2 windows from a Pass 1 roster before Pass 2 grounding."""
    windows = []
    reason = "Pass 1 roster preview (pending Pass 2 quote grounding)"
    for entity in roster:
        name = str(entity["canonical_name"]).strip()
        entity_class = str(entity["entity_class"]).strip()
        window_id = stable_id("teacher_roster_window", {"canonical_name": name, "class": entity_class})
        entity_id = _entity_id(name, entity_class)
        claims = []
        for alias in entity.get("aliases") or []:
            text = str(alias).strip()
            if not text:
                continue
            claims.append({
                "kind": "property",
                "subject": entity_id,
                "predicate": "has_property",
                "object": None,
                "property": "adopted_alias",
                "value": text,
                "unit": None,
                "time": None,
                "modality": "asserted",
                "negated": False,
                "attribution": _attribution("verified_fact"),
                "support_assessment": {"status": "supported", "reason": reason},
                "support": [],
                "validation": "source_valid",
                "accepted": True,
                "manual_review": "unreviewed",
                "context_passage_ids": [],
                "extraction_context": [],
                "provenance": [{"window_id": window_id, "claim_index": len(claims)}],
            })
        disambiguation = str(entity.get("disambiguation") or "").strip()
        if disambiguation:
            claims.append({
                "kind": "property",
                "subject": entity_id,
                "predicate": "has_property",
                "object": None,
                "property": "disambiguation",
                "value": disambiguation,
                "unit": None,
                "time": None,
                "modality": "asserted",
                "negated": False,
                "attribution": _attribution("verified_fact"),
                "support_assessment": {"status": "uncertain", "reason": reason},
                "support": [],
                "validation": "source_valid",
                "accepted": True,
                "manual_review": "unreviewed",
                "context_passage_ids": [],
                "extraction_context": [],
                "provenance": [{"window_id": window_id, "claim_index": len(claims)}],
            })
        documents = [str(doc).strip() for doc in (entity.get("documents") or []) if str(doc).strip()]
        if documents:
            claims.append({
                "kind": "property",
                "subject": entity_id,
                "predicate": "has_property",
                "object": None,
                "property": "documents",
                "value": ", ".join(documents),
                "unit": None,
                "time": None,
                "modality": "asserted",
                "negated": False,
                "attribution": _attribution("verified_fact"),
                "support_assessment": {"status": "uncertain", "reason": reason},
                "support": [],
                "validation": "source_valid",
                "accepted": True,
                "manual_review": "unreviewed",
                "context_passage_ids": [],
                "extraction_context": [],
                "provenance": [{"window_id": window_id, "claim_index": len(claims)}],
            })
        windows.append({
            "window_id": window_id,
            "entities": [{
                "id": entity_id,
                "label": name,
                "class": entity_class,
                "mention_evidence": [],
                "identity_match": None,
            }],
            "references": [],
            "claims": claims,
            "evidence": [],
            "invalid": [],
            "context": [],
        })
    return windows


def build_roster_preview_artifact(
    *,
    roster: list[dict[str, Any]],
    root: Path,
    collection: str,
    corpus: str | None = None,
    corpus_checksum: str,
    model: dict[str, Any] | None = None,
    extra_contract: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Package a Pass 1 roster into an immutable preview entity-claims-v2 artifact for immediate UI review."""
    windows = roster_to_windows(roster)
    if not windows:
        raise ValueError("no roster entities to package")
    data = merge_windows(windows)
    data["failed_windows"] = []
    data["sources"] = {}
    data["teacher_preview"] = {"stage": "pass1_roster", "entity_count": len(windows)}
    contract = {
        "schema": SCHEMA_VERSION,
        "schema_hash": digest(schema()),
        "validation": VALIDATION_VERSION,
        "merge": MERGE_VERSION,
        "views": VIEW_VERSION,
        "topics": TOPICS,
        "teacher": extra_contract or {"kind": "teacher-pass1-roster-preview"},
        "model": model or {"provider": "llama-server", "name": "teacher"},
        "collection": collection,
        "corpus": corpus or corpus_id(),
        "corpus_checksum": corpus_checksum,
        "roster": digest(roster),
    }
    build_id = digest(contract)
    artifact_id = "ec2_" + build_id
    directory = Path(root) / "entity-card-artifacts" / "builds" / build_id
    directory.mkdir(parents=True, exist_ok=True)
    if (directory / "manifest.json").exists():
        loaded_manifest, loaded = load_artifact(artifact_id, root=root, collection=collection, corpus_checksum=corpus_checksum)
        return {"manifest": loaded_manifest, "data": loaded, "projection": project(loaded_manifest, loaded), "reused": True}
    for claim in data["claims"] + data["rejected"]:
        for origin in claim["provenance"]:
            origin["build_id"] = build_id
    atomic_json(directory / "cards.json", data)
    atomic_json(directory / "contract.json", contract)
    filenames = ["cards.json", "contract.json"]
    manifest = {
        "artifact_id": artifact_id,
        "state": "complete",
        "build_id": build_id,
        "contract": contract,
        "schema": SCHEMA_VERSION,
        "views_version": VIEW_VERSION,
        "collection": collection,
        "corpus": corpus or corpus_id(),
        "corpus_checksum": corpus_checksum,
        "windows": len(windows),
        "windows_completed": len(windows),
        "failed_windows": [],
        "outputs": {name: checksum(directory / name) for name in filenames},
    }
    if manifest["build_id"] != digest(manifest["contract"]) or artifact_id != "ec2_" + manifest["build_id"]:
        raise ValueError("entity artifact build contract mismatch")
    atomic_json(directory / "manifest.json", manifest)
    resolved = resolve_artifact(artifact_id, root=root, collection=collection, corpus_checksum=corpus_checksum)
    loaded_manifest, loaded = load_artifact(artifact_id, root=root, collection=collection, corpus_checksum=corpus_checksum)
    verify_sources(loaded, {})
    projected = project(loaded_manifest, loaded)
    if projected.get("format") != "entity-claims-v2":
        raise ValueError("projected artifact format mismatch")
    return {"manifest": resolved, "data": loaded, "projection": projected, "reused": False}


def load_readonly_passages(pipeline: str = "v2.34") -> dict[str, Any]:
    """Read existing Qdrant passages. Never writes collections or snapshots."""
    from app.entity_cards.inventory import live_inventory
    inventory = live_inventory(pipeline)
    return inventory


def load_passages_file(path: Path) -> dict[str, Any]:
    payload = json.loads(Path(path).read_text())
    passages = payload["passages"] if isinstance(payload, dict) and "passages" in payload else payload
    sources = source_inventory(passages)
    meta = payload if isinstance(payload, dict) else {}
    return {
        "corpus": meta.get("corpus") or corpus_id(),
        "corpus_checksum": meta.get("corpus_checksum") or digest(list(sources.values())),
        "collection": meta.get("collection") or "fixture",
        "passages": list(sources.values()),
        "sources": sources,
    }


def cli(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Pass 3 quote grounding and artifact build.")
    parser.add_argument("--cards", type=Path, required=True)
    parser.add_argument("--passages", type=Path, help="Read-only passage inventory JSON")
    parser.add_argument("--pipeline", default="v2.34")
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--collection")
    parser.add_argument("--corpus-checksum")
    parser.add_argument("--roster", type=Path)
    parser.add_argument("--report", type=Path, help="Optional grounding report JSON path")
    parser.add_argument("--dry-run", action="store_true", help="Ground quotes only; do not write an artifact")
    args = parser.parse_args(argv)
    loaded = json.loads(args.cards.read_text())
    cards = loaded["cards"] if isinstance(loaded, dict) and "cards" in loaded else loaded
    if cards and isinstance(cards[0], dict) and "payload" in cards[0]:
        cards = [row["payload"] for row in cards]
    if args.passages:
        inventory = load_passages_file(args.passages)
    else:
        inventory = load_readonly_passages(args.pipeline)
        inventory["sources"] = source_inventory(inventory["passages"])
    roster = load_pass1_roster(args.roster) if args.roster else None
    if args.dry_run:
        grounding = ground_cards(cards, inventory["sources"], roster=roster)
        if args.report:
            atomic_json(args.report, grounding)
        print(canonical_json({
            "total_quotes": grounding["total_quotes"],
            "matched_quotes": grounding["matched_quotes"],
            "ambiguous_quotes": grounding["ambiguous_quotes"],
            "mismatched_quotes": grounding["mismatched_quotes"],
            "attribution_issues": grounding.get("attribution_issues", 0),
            "quote_match_rate": grounding["quote_match_rate"],
        }))
        return 0
    built = build_teacher_artifact(
        cards=cards,
        sources=inventory["sources"],
        root=args.root,
        collection=args.collection or inventory["collection"],
        corpus=inventory.get("corpus"),
        corpus_checksum=args.corpus_checksum or inventory["corpus_checksum"],
        roster=roster,
    )
    if args.report:
        atomic_json(args.report, built["grounding"])
    print(canonical_json({
        "artifact_id": built["manifest"]["artifact_id"],
        "quote_match_rate": built["grounding"]["quote_match_rate"],
        "matched_quotes": built["grounding"]["matched_quotes"],
        "total_quotes": built["grounding"]["total_quotes"],
        "attribution_issues": built["grounding"].get("attribution_issues", 0),
    }))
    return 0


if __name__ == "__main__":
    raise SystemExit(cli())
