"""Pass 3: deterministic quote-to-passage grounding and entity-claims-v2 artifacts."""
from __future__ import annotations

import argparse
import json
import re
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
from app.entity_cards.validation import TYPOGRAPHIC_QUOTES, locate, source_inventory
from app.identity import canonical_json

AMBIGUOUS = "ambiguous quotation; need a longer unique quote"
MISMATCH = "quotation mismatch"


def _document_title(row: dict[str, Any]) -> str:
    return str(row.get("book") or row.get("document") or "").strip()


def _norm_title(value: str | None) -> str:
    return " ".join(str(value or "").casefold().split())


def occurrence_starts(text: str, quote: str) -> tuple[list[int], str | None]:
    """All exact offsets, else all typographic-equivalent offsets. No fuzzy matching."""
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
    folded = quote.translate(TYPOGRAPHIC_QUOTES)
    source = text.translate(TYPOGRAPHIC_QUOTES)
    pos = 0
    while True:
        found = source.find(folded, pos)
        if found < 0:
            break
        starts.append(found)
        pos = found + 1
    if starts:
        return starts, "unicode_quotes"
    return [], MISMATCH


def _fold_quotes(value: str) -> str:
    return str(value).translate(TYPOGRAPHIC_QUOTES)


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


def _collect_quote_hits(
    sources: dict[str, dict[str, Any]],
    quote: str,
    span_finder,
) -> list[dict[str, Any]]:
    hits = []
    for passage_id, row in sources.items():
        for start, end, normalization in span_finder(row["text"], quote):
            hits.append({
                "passage_id": passage_id,
                "start": start,
                "end": end,
                "document": _document_title(row),
                "normalization": normalization,
            })
    return hits


def _exact_or_unicode_spans(text: str, quote: str) -> list[tuple[int, int, str | None]]:
    start, error = locate(text, quote)
    starts, normalization = occurrence_starts(text, quote)
    if error is None:
        return [(start, start + len(quote), None if text[start:start + len(quote)] == quote else "unicode_quotes")]
    if error == AMBIGUOUS or len(starts) > 1:
        return [(item, item + len(quote), normalization) for item in starts]
    return []


def _fallback_spans(finder, normalization: str):
    def _find(text: str, quote: str) -> list[tuple[int, int, str | None]]:
        return [(start, end, normalization) for start, end in finder(text, quote)]
    return _find


def ground_quote(quote: str, sources: dict[str, dict[str, Any]], document: str | None = None) -> dict[str, Any]:
    """Match one verbatim quote. Never invents spans."""
    if not isinstance(quote, str) or not quote:
        return {"status": "mismatched", "error": MISMATCH, "quote": quote, "candidates": []}
    hits = _collect_quote_hits(sources, quote, _exact_or_unicode_spans)
    if not hits:
        hits = _collect_quote_hits(sources, quote, _fallback_spans(whitespace_spans, "whitespace"))
    if not hits:
        hits = _collect_quote_hits(sources, quote, _fallback_spans(casefold_spans, "casefold"))
    if not hits:
        hits = _collect_quote_hits(sources, quote, _fallback_spans(token_spans, "punctuation"))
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
        filtered = matched_docs or hits

    chosen = None
    candidate_count = len(filtered)
    if len(filtered) == 1:
        chosen = filtered[0]
    elif 2 <= len(filtered) <= 3 and len(quote.split()) >= 4:
        chosen = min(filtered, key=lambda item: (item["passage_id"], item["start"]))
    if chosen is not None:
        row = sources[chosen["passage_id"]]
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


def collect_card_quotes(card: dict[str, Any]) -> list[dict[str, Any]]:
    quotes = []
    owner = f"{card['entity_class']}:{card['canonical_name']}"
    for index, alias in enumerate(card.get("aliases") or []):
        quotes.append({
            "owner": owner,
            "kind": "alias",
            "index": index,
            "quote": alias["quote"],
            "document": None,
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


def ground_cards(cards: list[dict[str, Any]], sources: dict[str, dict[str, Any]]) -> dict[str, Any]:
    inventory = source_inventory(sources.values() if isinstance(sources, dict) else sources)
    results = []
    for card in cards:
        for item in collect_card_quotes(card):
            grounded = ground_quote(item["quote"], inventory, item.get("document"))
            results.append({**item, **grounded})
    matched = [row for row in results if row["status"] == "matched"]
    ambiguous = [row for row in results if row["status"] == "ambiguous"]
    mismatched = [row for row in results if row["status"] == "mismatched"]
    return {
        "sources": inventory,
        "quotes": results,
        "total_quotes": len(results),
        "matched_quotes": len(matched),
        "ambiguous_quotes": len(ambiguous),
        "mismatched_quotes": len(mismatched),
        "quote_match_rate": (len(matched) / len(results)) if results else 0.0,
    }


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
    roster_by_name = {}
    for entity in roster or []:
        roster_by_name.setdefault(entity["canonical_name"].casefold(), entity)
    known_entities = {}
    for card in cards:
        known_entities[card["canonical_name"].casefold()] = {
            "canonical_name": card["canonical_name"],
            "entity_class": card["entity_class"],
        }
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
            record = _evidence_record(row["span"], window_id)
            evidence[record["id"]] = record
            return record["id"]

        for index, alias in enumerate(card.get("aliases") or []):
            eid = _accept("alias", index)
            if eid:
                mention.append(eid)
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
            row = _lookup_grounding(grounding_index, owner, "alias", index)
            if not row or row["status"] != "matched":
                continue
            support_id = stable_id("evidence", row["span"])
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
            target_meta = known_entities.get(target_name.casefold()) or roster_by_name.get(target_name.casefold())
            target_class = (target_meta or {}).get("entity_class") or "unknown"
            target_id = _entity_id(target_name, target_class)
            extra_entities[target_id] = {
                "id": target_id,
                "label": target_name,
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
            "claims": claims,
            "evidence": list(evidence.values()),
            "invalid": [],
            "context": list(sources),
        })
    return windows, dropped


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
    grounding = ground_cards(cards, inventory)
    windows, dropped = cards_to_windows(cards, grounding, roster)
    if not windows:
        raise ValueError("no grounded teacher entities")
    data = merge_windows(windows)
    data["failed_windows"] = []
    data["sources"] = inventory
    data["teacher_grounding"] = {
        "total_quotes": grounding["total_quotes"],
        "matched_quotes": grounding["matched_quotes"],
        "ambiguous_quotes": grounding["ambiguous_quotes"],
        "mismatched_quotes": grounding["mismatched_quotes"],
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
        "teacher": extra_contract or {"kind": "teacher-generated-entity-cards"},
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
    grounding = ground_cards(cards, inventory["sources"])
    if args.dry_run:
        print(canonical_json({
            "total_quotes": grounding["total_quotes"],
            "matched_quotes": grounding["matched_quotes"],
            "ambiguous_quotes": grounding["ambiguous_quotes"],
            "mismatched_quotes": grounding["mismatched_quotes"],
            "quote_match_rate": grounding["quote_match_rate"],
        }))
        return 0
    roster = None
    if args.roster:
        roster_payload = json.loads(args.roster.read_text())
        roster = roster_payload["roster"] if isinstance(roster_payload, dict) and "roster" in roster_payload else roster_payload
    built = build_teacher_artifact(
        cards=cards,
        sources=inventory["sources"],
        root=args.root,
        collection=args.collection or inventory["collection"],
        corpus=inventory.get("corpus"),
        corpus_checksum=args.corpus_checksum or inventory["corpus_checksum"],
        roster=roster,
    )
    print(canonical_json({
        "artifact_id": built["manifest"]["artifact_id"],
        "quote_match_rate": built["grounding"]["quote_match_rate"],
        "matched_quotes": built["grounding"]["matched_quotes"],
        "total_quotes": built["grounding"]["total_quotes"],
    }))
    return 0


if __name__ == "__main__":
    raise SystemExit(cli())
