"""Corpus-agnostic surgical evidence-grounded repair for teacher index artifacts."""
from __future__ import annotations

import argparse
import copy
import json
import os
from pathlib import Path
from typing import Any

import requests

from app.entity_cards.build import append, read_rows
from app.entity_cards.teacher_extract import extract_json_text, sha256_text, write_json
from app.entity_cards.teacher_ground import load_passages_file
from app.entity_cards.validation import IncompleteWindow, parse_response
from app.identity import canonical_json
from app.indexing.teacher_timeline import assert_no_stray_scripts
from app.indexing.teacher_verify import (
    DEFAULT_OLLAMA_URL,
    DEFAULT_VERIFY_MODEL,
    DocumentEvidenceIndex,
    OllamaVerifyClient,
    _complete_verify,
    format_passage_window,
    message_content_from_ollama,
)

REPAIR_NUM_CTX = 16384
REPAIR_LEDGER_NAME = "repair.jsonl"
REPAIR_REPORT_NAME = "repair-report.json"

REPAIR_SYSTEM_PROMPT = (
    "You perform surgical factual repairs on index summaries, timeline events, and entity-card entries "
    "using ONLY the provided source passages. Do not use outside knowledge. Return valid JSON and nothing else."
)

REPAIR_TEXT_PROMPT = """Surgically repair the text below so that every factual assertion strictly matches the provided source passages.
Return valid JSON matching this schema and nothing else:
{{
  "action": "rewrite|drop",
  "repaired_text": "corrected text grounded strictly in the passages (empty string only if action is drop)",
  "reason": "concise explanation of what was fixed"
}}
Rules:
- Fix ONLY the contradicted or unsupported factual errors identified in the audit findings below. Keep all already-accurate facts and overall conciseness intact.
- Never literalize similes or figurative comparisons (e.g., "could have been X" or "like X" is NOT literal X).
- Verify exact kinship, legal/professional roles, gender/pronouns, causal agency (who acted vs who was affected; suicide vs homicide), borrowed identities/aliases, and numbers/dates/durations strictly from the source passages.
- Use "action": "drop" ONLY when {allow_drop_rule}.
- Do not introduce any new claim that is not directly supported by the passages.
- Keep wording corpus-agnostic and in the same script/language as the source passages.

Node ID: {node_id}
Field: {field_name}
Document: {document}

Original text:
{original_text}

Audit findings to fix:
{findings}

Source passages:
{passages}
"""

REPAIR_RELATIONSHIP_PROMPT = """Surgically repair or drop the entity-card relationship below using ONLY the provided source passages.
Return valid JSON matching this schema and nothing else:
{{
  "action": "rewrite|drop",
  "target": "corrected target entity name (must differ from owner entity; empty if drop)",
  "relation": "corrected short relation label (empty if drop)",
  "qualification": "corrected brief context/timeframe (empty if drop or none)",
  "reason": "concise explanation of what was fixed or why the relationship was dropped"
}}
Rules:
- Preserve exact directionality: the relationship sits on the owner's card and describes how the target relates to the owner.
- Target entity MUST NOT equal the owner entity (no self-referential relationships). If the original target mistakenly duplicated the owner, either fix target to the true named entity clearly established by the passages or use "action": "drop".
- Never literalize similes ("could have been X" is NOT literal X) and never invert subject/object (who acted vs who was affected).
- Use "action": "drop" if the relationship attributes an action/role to the wrong entity, relies on a borrowed identity/alias owned by someone else, or is directly contradicted by the passages without a clean faithful correction.
- Do not use outside knowledge. Keep wording concise and grounded strictly in the passages.

Owner entity: {owner_name}
Target entity: {target_name}
Document: {document}
Original relation: {original_relation}
Original qualification: {original_qualification}

Audit findings to fix:
{findings}

Source passages:
{passages}
"""


def extract_scene_records(hierarchy: dict[str, Any]) -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    for doc in hierarchy.get("documents") or []:
        if not isinstance(doc, dict):
            continue
        doc_title = str(doc.get("title") or "").strip()
        for chapter in doc.get("chapters") or []:
            if not isinstance(chapter, dict):
                continue
            ch_title = str(chapter.get("title") or "").strip()
            for scene in chapter.get("scenes") or []:
                if not isinstance(scene, dict):
                    continue
                members = list(scene.get("members") or [])
                if not members:
                    continue
                records.append({
                    "id": str(scene.get("id") or ""),
                    "document": doc_title,
                    "chapter": ch_title,
                    "title": str(scene.get("title") or ""),
                    "summary": str(scene.get("summary") or ""),
                    "quote": str(scene.get("quote") or ""),
                    "members": members,
                })
    return records


def base_node_id(item_id: str) -> str:
    text = str(item_id or "")
    marker = "::atom:"
    if marker in text:
        return text.split(marker, 1)[0]
    return text


def group_flagged_findings(
    verify_summary: dict[str, Any],
    *,
    verdicts: tuple[str, ...] = ("contradicted",),
) -> dict[str, list[dict[str, Any]]]:
    allowed = {v.casefold() for v in verdicts}
    grouped: dict[str, list[dict[str, Any]]] = {}
    rows = verify_summary.get("flagged")
    if not isinstance(rows, list):
        rows = verify_summary.get("items") or []
    for row in rows:
        if not isinstance(row, dict):
            continue
        verdict = str(row.get("verdict") or "").casefold()
        if verdict not in allowed:
            continue
        parent = str(row.get("parent_item_id") or base_node_id(str(row.get("item_id") or ""))).strip()
        if not parent:
            continue
        grouped.setdefault(parent, []).append(row)
    return grouped


def parse_text_repair_payload(content: str, *, allow_drop: bool = False) -> dict[str, str]:
    payload = parse_response(extract_json_text(content))
    if not isinstance(payload, dict):
        raise IncompleteWindow("repair response must be a JSON object")
    action = str(payload.get("action") or "").strip().casefold()
    if action not in {"rewrite", "drop"}:
        raise IncompleteWindow("repair action must be rewrite or drop")
    if action == "drop" and not allow_drop:
        raise IncompleteWindow("drop action is not permitted for this node kind")
    repaired = str(payload.get("repaired_text") or "").strip()
    if action == "rewrite" and not repaired:
        raise IncompleteWindow("repaired_text must be non-empty when action is rewrite")
    reason = str(payload.get("reason") or "").strip()
    if not reason:
        raise IncompleteWindow("repair reason must be non-empty")
    return {"action": action, "repaired_text": repaired, "reason": reason}


def parse_relationship_repair_payload(
    content: str,
    *,
    owner_name: str = "",
    default_target: str = "",
) -> dict[str, str]:
    payload = parse_response(extract_json_text(content))
    if not isinstance(payload, dict):
        raise IncompleteWindow("relationship repair response must be a JSON object")
    action = str(payload.get("action") or "").strip().casefold()
    if action not in {"rewrite", "drop"}:
        raise IncompleteWindow("repair action must be rewrite or drop")
    target = str(payload.get("target") or default_target or "").strip()
    relation = str(payload.get("relation") or "").strip()
    qualification = str(payload.get("qualification") or "").strip()
    if action == "rewrite":
        if not relation:
            raise IncompleteWindow("relation must be non-empty when action is rewrite")
        if owner_name and target and target.casefold() == owner_name.strip().casefold():
            raise IncompleteWindow("repaired relationship target cannot equal owner entity")
    reason = str(payload.get("reason") or "").strip()
    if not reason:
        raise IncompleteWindow("repair reason must be non-empty")
    return {
        "action": action,
        "target": target,
        "relation": relation,
        "qualification": qualification,
        "reason": reason,
    }


def _collect_passages_for_findings(
    findings: list[dict[str, Any]],
    sources: dict[str, dict[str, Any]],
    evidence_index: DocumentEvidenceIndex,
    *,
    document: str | None = None,
    original_text: str = "",
    max_passages: int = 16,
) -> list[dict[str, Any]]:
    ordered_ids: list[str] = []
    seen: set[str] = set()
    for row in findings:
        for field in ("passage_id",):
            pid = row.get(field)
            if pid and str(pid) in sources and str(pid) not in seen:
                ordered_ids.append(str(pid))
                seen.add(str(pid))
        for field in ("retrieved_ids", "neighbor_ids"):
            for pid in row.get(field) or []:
                spid = str(pid)
                if spid in sources and spid not in seen:
                    ordered_ids.append(spid)
                    seen.add(spid)
    if len(ordered_ids) < 6:
        query = " ".join([original_text] + [str(r.get("claim") or "") for r in findings])
        extra = evidence_index.retrieve(
            query,
            document=document,
            exclude_ids=seen,
            top_k=6,
            intro_limit=2,
        )
        for row in extra:
            spid = str(row.get("id"))
            if spid not in seen:
                ordered_ids.append(spid)
                seen.add(spid)
    return [sources[pid] for pid in ordered_ids[:max_passages] if pid in sources]


def _format_findings(findings: list[dict[str, Any]]) -> str:
    lines = []
    for i, row in enumerate(findings, start=1):
        verdict = row.get("verdict") or "contradicted"
        claim = row.get("claim") or ""
        reason = row.get("reason") or ""
        lines.append(f"{i}. [{verdict}] Claim: {claim}\n   Reason: {reason}")
    return "\n".join(lines)


def _locate_hierarchy_target(payload: dict[str, Any], node_id: str) -> tuple[dict[str, Any], str, str | None] | None:
    if node_id == "corpus:main" and isinstance(payload.get("corpus_main_plotline"), dict):
        return payload["corpus_main_plotline"], "summary", None
    if node_id.startswith("corpus:subplot:"):
        idx = int(node_id.split(":")[-1])
        subplots = payload.get("corpus_subplots") or []
        if 0 <= idx < len(subplots) and isinstance(subplots[idx], dict):
            return subplots[idx], "summary", None
        return None
    if node_id.startswith("corpus:reversal:"):
        parts = node_id.split(":")
        idx = int(parts[2])
        slot = parts[3] if len(parts) > 3 else "resolution"
        reversals = payload.get("corpus_reversals") or []
        if 0 <= idx < len(reversals) and isinstance(reversals[idx], dict):
            field = "premise" if slot == "premise" else "reality"
            return reversals[idx], field, None
        return None
    for doc in payload.get("documents") or []:
        if not isinstance(doc, dict):
            continue
        title = str(doc.get("title") or "").strip()
        doc_id = str(doc.get("id") or title or "document")
        if node_id == f"document:{doc_id}":
            return doc, "summary", title
        if node_id == f"document:{doc_id}:main" and isinstance(doc.get("main_plotline"), dict):
            return doc["main_plotline"], "summary", title
        if node_id.startswith(f"document:{doc_id}:subplot:"):
            idx = int(node_id.split(":")[-1])
            subplots = doc.get("subplots") or []
            if 0 <= idx < len(subplots) and isinstance(subplots[idx], dict):
                return subplots[idx], "summary", title
        if node_id.startswith(f"document:{doc_id}:reversal:"):
            suffix = node_id[len(f"document:{doc_id}:reversal:"):]
            parts = suffix.split(":")
            idx = int(parts[0])
            slot = parts[1] if len(parts) > 1 else "resolution"
            reversals = doc.get("reversals") or []
            if 0 <= idx < len(reversals) and isinstance(reversals[idx], dict):
                field = "premise" if slot == "premise" else "reality"
                return reversals[idx], field, title
        for chapter in doc.get("chapters") or []:
            if not isinstance(chapter, dict):
                continue
            ch_id = str(chapter.get("id") or chapter.get("title") or "chapter")
            if node_id == f"chapter:{ch_id}":
                return chapter, "summary", title
            for scene in chapter.get("scenes") or []:
                if not isinstance(scene, dict):
                    continue
                sc_id = str(scene.get("id") or scene.get("title") or "scene")
                if node_id == f"scene:{sc_id}":
                    return scene, "summary", title
    return None


def _request_text_repair(
    *,
    node_id: str,
    field_name: str,
    document: str | None,
    original_text: str,
    findings: list[dict[str, Any]],
    passages: list[dict[str, Any]],
    client,
    allow_drop: bool,
    max_attempts: int = 3,
) -> dict[str, str]:
    passages_text = format_passage_window(passages)
    allow_drop_rule = (
        "the entire claim/event is fabricated or belongs to a different entity and cannot be faithfully rewritten"
        if allow_drop
        else "NEVER — always use action 'rewrite' for summary/narrative nodes"
    )
    prompt = REPAIR_TEXT_PROMPT.format(
        node_id=node_id,
        field_name=field_name,
        document=str(document or "(corpus-wide)"),
        original_text=original_text,
        findings=_format_findings(findings),
        passages=passages_text,
        allow_drop_rule=allow_drop_rule,
    )
    messages = [
        {"role": "system", "content": REPAIR_SYSTEM_PROMPT},
        {"role": "user", "content": prompt},
    ]
    last_error = None
    for _attempt in range(1, max_attempts + 1):
        try:
            response = _complete_verify(client, messages, think=True)
            parsed = parse_text_repair_payload(message_content_from_ollama(response), allow_drop=allow_drop)
            if parsed["action"] == "rewrite":
                assert_no_stray_scripts(parsed["repaired_text"], passages_text, field=field_name)
            return parsed
        except (IncompleteWindow, ValueError, requests.RequestException, KeyError, TypeError) as exc:
            last_error = str(exc)
    raise IncompleteWindow(last_error or f"failed to repair {node_id}")


def _request_relationship_repair(
    *,
    owner_name: str,
    target_name: str,
    document: str | None,
    original_relation: str,
    original_qualification: str,
    findings: list[dict[str, Any]],
    passages: list[dict[str, Any]],
    client,
    max_attempts: int = 3,
) -> dict[str, str]:
    passages_text = format_passage_window(passages)
    prompt = REPAIR_RELATIONSHIP_PROMPT.format(
        owner_name=owner_name,
        target_name=target_name,
        document=str(document or "(unspecified)"),
        original_relation=original_relation,
        original_qualification=original_qualification or "(none)",
        findings=_format_findings(findings),
        passages=passages_text,
    )
    messages = [
        {"role": "system", "content": REPAIR_SYSTEM_PROMPT},
        {"role": "user", "content": prompt},
    ]
    last_error = None
    for _attempt in range(1, max_attempts + 1):
        try:
            response = _complete_verify(client, messages, think=True)
            parsed = parse_relationship_repair_payload(
                message_content_from_ollama(response),
                owner_name=owner_name,
                default_target=target_name,
            )
            if parsed["action"] == "rewrite":
                assert_no_stray_scripts(
                    [parsed["target"], parsed["relation"], parsed["qualification"]],
                    passages_text,
                    field="relationship",
                )
            return parsed
        except (IncompleteWindow, ValueError, requests.RequestException, KeyError, TypeError) as exc:
            last_error = str(exc)
    raise IncompleteWindow(last_error or f"failed to repair relationship {owner_name} -> {target_name}")


def _load_repair_cache(ledger_path: Path | None) -> dict[tuple[str, str], dict[str, Any]]:
    cache: dict[tuple[str, str], dict[str, Any]] = {}
    if ledger_path is None:
        return cache
    for row in read_rows(ledger_path):
        if row.get("status") == "success" and row.get("node_id") and row.get("input_sha256"):
            cache[(str(row["node_id"]), str(row["input_sha256"]))] = row
    return cache


def repair_hierarchy(
    hierarchy: dict[str, Any],
    verify_summary: dict[str, Any],
    sources: dict[str, dict[str, Any]],
    client,
    *,
    ledger_path: Path | None = None,
    verdicts: tuple[str, ...] = ("contradicted",),
    max_attempts: int = 3,
) -> tuple[dict[str, Any], dict[str, Any]]:
    repaired = copy.deepcopy(hierarchy)
    grouped = group_flagged_findings(verify_summary, verdicts=verdicts)
    evidence_index = DocumentEvidenceIndex(sources)
    cache = _load_repair_cache(ledger_path)
    changes: list[dict[str, Any]] = []
    skipped: list[str] = []

    for node_id, findings in grouped.items():
        located = _locate_hierarchy_target(repaired, node_id)
        if located is None:
            skipped.append(node_id)
            continue
        target_dict, field_name, document = located
        original_text = str(target_dict.get(field_name) or "").strip()
        if not original_text:
            skipped.append(node_id)
            continue
        passages = _collect_passages_for_findings(
            findings,
            sources,
            evidence_index,
            document=document,
            original_text=original_text,
        )
        input_sig = sha256_text(canonical_json({
            "node_id": node_id,
            "original_text": original_text,
            "findings": [r.get("claim") for r in findings],
        }))
        cached = cache.get((node_id, input_sig))
        if cached:
            result = cached["result"]
        else:
            result = _request_text_repair(
                node_id=node_id,
                field_name=field_name,
                document=document,
                original_text=original_text,
                findings=findings,
                passages=passages,
                client=client,
                allow_drop=False,
                max_attempts=max_attempts,
            )
            if ledger_path is not None:
                append(ledger_path, {
                    "node_id": node_id,
                    "input_sha256": input_sig,
                    "status": "success",
                    "result": result,
                })
        target_dict[field_name] = result["repaired_text"]
        changes.append({
            "node_id": node_id,
            "field": field_name,
            "document": document,
            "action": result["action"],
            "before": original_text,
            "after": result["repaired_text"],
            "reason": result["reason"],
            "evidence_passage_ids": [str(p.get("id")) for p in passages],
        })
    report = {
        "artifact_kind": "hierarchy",
        "targeted_nodes": len(grouped),
        "repaired_count": len(changes),
        "skipped_nodes": skipped,
        "changes": changes,
    }
    return repaired, report


def repair_timeline(
    timeline_payload: dict[str, Any] | list[Any],
    verify_summary: dict[str, Any],
    sources: dict[str, dict[str, Any]],
    client,
    *,
    ledger_path: Path | None = None,
    verdicts: tuple[str, ...] = ("contradicted",),
    max_attempts: int = 3,
) -> tuple[dict[str, Any] | list[Any], dict[str, Any]]:
    repaired = copy.deepcopy(timeline_payload)
    events = repaired if isinstance(repaired, list) else (repaired.get("events") or [])
    grouped = group_flagged_findings(verify_summary, verdicts=verdicts)
    evidence_index = DocumentEvidenceIndex(sources)
    cache = _load_repair_cache(ledger_path)
    changes: list[dict[str, Any]] = []
    drop_indices: list[int] = []
    skipped: list[str] = []

    for node_id, findings in grouped.items():
        if not node_id.startswith("timeline:"):
            skipped.append(node_id)
            continue
        parts = node_id.split(":")
        try:
            idx = int(parts[1])
        except (IndexError, ValueError):
            skipped.append(node_id)
            continue
        if not (0 <= idx < len(events)) or not isinstance(events[idx], dict):
            skipped.append(node_id)
            continue
        event = events[idx]
        original_text = str(event.get("fact") or "").strip()
        document = event.get("document")
        passages = _collect_passages_for_findings(
            findings,
            sources,
            evidence_index,
            document=document,
            original_text=original_text,
        )
        input_sig = sha256_text(canonical_json({
            "node_id": node_id,
            "original_text": original_text,
            "findings": [r.get("claim") for r in findings],
        }))
        cached = cache.get((node_id, input_sig))
        if cached:
            result = cached["result"]
        else:
            result = _request_text_repair(
                node_id=node_id,
                field_name="fact",
                document=document,
                original_text=original_text,
                findings=findings,
                passages=passages,
                client=client,
                allow_drop=True,
                max_attempts=max_attempts,
            )
            if ledger_path is not None:
                append(ledger_path, {
                    "node_id": node_id,
                    "input_sha256": input_sig,
                    "status": "success",
                    "result": result,
                })
        if result["action"] == "drop":
            drop_indices.append(idx)
        else:
            event["fact"] = result["repaired_text"]
        changes.append({
            "node_id": node_id,
            "field": "fact",
            "document": document,
            "action": result["action"],
            "before": original_text,
            "after": "" if result["action"] == "drop" else result["repaired_text"],
            "reason": result["reason"],
            "evidence_passage_ids": [str(p.get("id")) for p in passages],
        })
    for idx in sorted(set(drop_indices), reverse=True):
        events.pop(idx)
    report = {
        "artifact_kind": "timeline",
        "targeted_nodes": len(grouped),
        "repaired_count": sum(1 for c in changes if c["action"] == "rewrite"),
        "dropped_count": sum(1 for c in changes if c["action"] == "drop"),
        "skipped_nodes": skipped,
        "changes": changes,
    }
    return repaired, report


def repair_cards(
    cards_payload: dict[str, Any] | list[Any],
    verify_summary: dict[str, Any],
    sources: dict[str, dict[str, Any]],
    client,
    *,
    ledger_path: Path | None = None,
    verdicts: tuple[str, ...] = ("contradicted",),
    max_attempts: int = 3,
) -> tuple[dict[str, Any] | list[Any], dict[str, Any]]:
    repaired = copy.deepcopy(cards_payload)
    cards = repaired.get("cards") if isinstance(repaired, dict) else repaired
    if not isinstance(cards, list):
        raise ValueError("cards payload must contain a cards list")
    by_owner: dict[str, dict[str, Any]] = {}
    for card_index, card in enumerate(cards):
        row = card.get("payload") if isinstance(card, dict) and isinstance(card.get("payload"), dict) else card
        if not isinstance(row, dict):
            continue
        owner_name = str(row.get("canonical_name") or row.get("label") or f"card-{card_index}").strip()
        by_owner[owner_name] = row

    grouped = group_flagged_findings(verify_summary, verdicts=verdicts)
    evidence_index = DocumentEvidenceIndex(sources)
    cache = _load_repair_cache(ledger_path)
    changes: list[dict[str, Any]] = []
    skipped: list[str] = []
    drops_by_list: dict[tuple[str, str], list[int]] = {}

    for node_id, findings in grouped.items():
        if not node_id.startswith("entity:"):
            skipped.append(node_id)
            continue
        body = node_id[len("entity:"):]
        is_resolution = body.endswith(":resolution")
        if is_resolution:
            body = body[:-len(":resolution")]
        if ":claim:" in body:
            owner_name, idx_str = body.rsplit(":claim:", 1)
            kind = "claim"
        elif ":relationship:" in body:
            owner_name, idx_str = body.rsplit(":relationship:", 1)
            kind = "relationship"
        else:
            skipped.append(node_id)
            continue
        try:
            idx = int(idx_str)
        except ValueError:
            skipped.append(node_id)
            continue
        owner_row = by_owner.get(owner_name)
        if owner_row is None:
            skipped.append(node_id)
            continue

        if kind == "claim":
            claims = owner_row.get("claims") or []
            if not (0 <= idx < len(claims)) or not isinstance(claims[idx], dict):
                skipped.append(node_id)
                continue
            claim_obj = claims[idx]
            field_name = "resolution" if is_resolution else "fact"
            original_text = str(claim_obj.get(field_name) or "").strip()
            document = claim_obj.get("document")
            passages = _collect_passages_for_findings(
                findings,
                sources,
                evidence_index,
                document=document,
                original_text=original_text,
            )
            input_sig = sha256_text(canonical_json({
                "node_id": node_id,
                "original_text": original_text,
                "findings": [r.get("claim") for r in findings],
            }))
            cached = cache.get((node_id, input_sig))
            if cached:
                result = cached["result"]
            else:
                result = _request_text_repair(
                    node_id=node_id,
                    field_name=field_name,
                    document=document,
                    original_text=original_text,
                    findings=findings,
                    passages=passages,
                    client=client,
                    allow_drop=not is_resolution,
                    max_attempts=max_attempts,
                )
                if ledger_path is not None:
                    append(ledger_path, {
                        "node_id": node_id,
                        "input_sha256": input_sig,
                        "status": "success",
                        "result": result,
                    })
            if result["action"] == "drop" and not is_resolution:
                drops_by_list.setdefault((owner_name, "claims"), []).append(idx)
            else:
                claim_obj[field_name] = result["repaired_text"]
            changes.append({
                "node_id": node_id,
                "owner": owner_name,
                "field": field_name,
                "document": document,
                "action": result["action"],
                "before": original_text,
                "after": "" if result["action"] == "drop" else result["repaired_text"],
                "reason": result["reason"],
                "evidence_passage_ids": [str(p.get("id")) for p in passages],
            })
        else:
            rels = owner_row.get("relationships") or []
            if not (0 <= idx < len(rels)) or not isinstance(rels[idx], dict):
                skipped.append(node_id)
                continue
            rel_obj = rels[idx]
            target_name = str(rel_obj.get("target") or rel_obj.get("name") or "").strip()
            original_rel = str(rel_obj.get("relation") or "").strip()
            original_qual = str(rel_obj.get("qualification") or "").strip()
            document = rel_obj.get("document")
            passages = _collect_passages_for_findings(
                findings,
                sources,
                evidence_index,
                document=document,
                original_text=f"{owner_name} {original_rel} {target_name} {original_qual}",
            )
            input_sig = sha256_text(canonical_json({
                "node_id": node_id,
                "relation": original_rel,
                "qualification": original_qual,
                "findings": [r.get("claim") for r in findings],
            }))
            cached = cache.get((node_id, input_sig))
            if cached:
                result = cached["result"]
            else:
                result = _request_relationship_repair(
                    owner_name=owner_name,
                    target_name=target_name,
                    document=document,
                    original_relation=original_rel,
                    original_qualification=original_qual,
                    findings=findings,
                    passages=passages,
                    client=client,
                    max_attempts=max_attempts,
                )
                if ledger_path is not None:
                    append(ledger_path, {
                        "node_id": node_id,
                        "input_sha256": input_sig,
                        "status": "success",
                        "result": result,
                    })
            if result["action"] == "drop":
                drops_by_list.setdefault((owner_name, "relationships"), []).append(idx)
            else:
                if result.get("target"):
                    rel_obj["target"] = result["target"]
                rel_obj["relation"] = result["relation"]
                if "qualification" in rel_obj or result["qualification"]:
                    rel_obj["qualification"] = result["qualification"]
            changes.append({
                "node_id": node_id,
                "owner": owner_name,
                "target": target_name,
                "field": "relationship",
                "document": document,
                "action": result["action"],
                "before": {"target": target_name, "relation": original_rel, "qualification": original_qual},
                "after": None if result["action"] == "drop" else {
                    "target": result.get("target") or target_name,
                    "relation": result["relation"],
                    "qualification": result["qualification"],
                },
                "reason": result["reason"],
                "evidence_passage_ids": [str(p.get("id")) for p in passages],
            })

    for (owner_name, list_key), indices in drops_by_list.items():
        items_list = by_owner[owner_name].get(list_key)
        if isinstance(items_list, list):
            for idx in sorted(set(indices), reverse=True):
                if 0 <= idx < len(items_list):
                    items_list.pop(idx)

    report = {
        "artifact_kind": "cards",
        "targeted_nodes": len(grouped),
        "repaired_count": sum(1 for c in changes if c["action"] == "rewrite"),
        "dropped_count": sum(1 for c in changes if c["action"] == "drop"),
        "skipped_nodes": skipped,
        "changes": changes,
    }
    return repaired, report


def cli(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Surgical evidence-grounded repair for teacher index artifacts.")
    parser.add_argument("--artifact-kind", choices=("hierarchy", "timeline", "cards"), required=True)
    parser.add_argument("--artifact", type=Path, required=True)
    parser.add_argument("--verify-summary", type=Path, required=True)
    parser.add_argument("--passages", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--scenes-output", type=Path, help="Optional regenerated scenes.jsonl when repairing hierarchy")
    parser.add_argument("--ledger-dir", type=Path, required=True)
    parser.add_argument("--report-output", type=Path)
    parser.add_argument("--repair-unsupported", action="store_true")
    parser.add_argument("--ollama-url", default=os.getenv("OLLAMA_URL", DEFAULT_OLLAMA_URL))
    parser.add_argument("--model", default=DEFAULT_VERIFY_MODEL)
    parser.add_argument("--num-ctx", type=int, default=REPAIR_NUM_CTX)
    parser.add_argument("--temperature", type=float, default=0.0)
    parser.add_argument("--timeout", type=int, default=None)
    parser.add_argument("--max-attempts", type=int, default=3)
    parser.add_argument("--confirm-inference", action="store_true")
    args = parser.parse_args(argv)
    if not args.confirm_inference:
        parser.error("live repair requires --confirm-inference")

    args.ledger_dir.mkdir(parents=True, exist_ok=True)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    inventory = load_passages_file(args.passages)
    artifact = json.loads(args.artifact.read_text(encoding="utf-8"))
    verify_summary = json.loads(args.verify_summary.read_text(encoding="utf-8"))
    verdicts = ("contradicted", "unsupported") if args.repair_unsupported else ("contradicted",)
    client = OllamaVerifyClient(
        args.ollama_url,
        model=args.model,
        num_ctx=args.num_ctx,
        temperature=args.temperature,
        timeout=args.timeout,
    )
    ledger_path = args.ledger_dir / REPAIR_LEDGER_NAME
    if args.artifact_kind == "hierarchy":
        repaired, report = repair_hierarchy(
            artifact,
            verify_summary,
            inventory["sources"],
            client,
            ledger_path=ledger_path,
            verdicts=verdicts,
            max_attempts=args.max_attempts,
        )
        if args.scenes_output:
            args.scenes_output.parent.mkdir(parents=True, exist_ok=True)
            records = extract_scene_records(repaired)
            args.scenes_output.write_text(
                "".join(canonical_json(row) + "\n" for row in records),
                encoding="utf-8",
            )
    elif args.artifact_kind == "timeline":
        repaired, report = repair_timeline(
            artifact,
            verify_summary,
            inventory["sources"],
            client,
            ledger_path=ledger_path,
            verdicts=verdicts,
            max_attempts=args.max_attempts,
        )
    else:
        repaired, report = repair_cards(
            artifact,
            verify_summary,
            inventory["sources"],
            client,
            ledger_path=ledger_path,
            verdicts=verdicts,
            max_attempts=args.max_attempts,
        )
    write_json(args.output, repaired)
    report_path = args.report_output or (args.ledger_dir / REPAIR_REPORT_NAME)
    write_json(report_path, report)
    print(json.dumps({
        "artifact_kind": report["artifact_kind"],
        "targeted_nodes": report["targeted_nodes"],
        "repaired_count": report["repaired_count"],
        "dropped_count": report.get("dropped_count", 0),
        "skipped_nodes": len(report["skipped_nodes"]),
    }))
    return 0


if __name__ == "__main__":
    raise SystemExit(cli())
