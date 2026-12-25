"""Corpus-agnostic fact-vs-passage entailment gate for teacher index artifacts."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
from typing import Any, Callable

import requests

from app.entity_cards.build import append, read_rows
from app.entity_cards.teacher_extract import extract_json_text, sha256_text, write_json
from app.entity_cards.teacher_ground import (
    _document_title,
    _norm_title,
    build_document_neighborhood,
    load_passages_file,
)
from app.entity_cards.validation import IncompleteWindow, parse_response
from app.identity import canonical_json

DEFAULT_OLLAMA_URL = "http://127.0.0.1:11434"
DEFAULT_VERIFY_MODEL = "qwen3:8b"
VERIFY_NUM_CTX = 8192
VERIFY_TEMPERATURE = 0
NEIGHBOR_RADIUS = 3
VERDICTS = ("supported", "contradicted", "unsupported")
LOCAL_SPAN_KINDS = ("timeline_event", "scene", "entity_claim", "entity_relationship")
LEDGER_NAME = "verify.jsonl"
SUMMARY_NAME = "verify-summary.json"

ENTAILMENT_SYSTEM_PROMPT = (
    "You verify whether a factual claim is supported by the provided passages. "
    "Use only the passages. Do not use outside knowledge. "
    "Return valid JSON and nothing else."
)

ENTAILMENT_USER_PROMPT = """Verify the claim against the matched passage and its immediate neighbor passages.
Return valid JSON matching this schema and nothing else:
{{
  "verdict": "supported|contradicted|unsupported",
  "reason": "concise explanation"
}}
Rules:
- supported: the passages state or clearly entail the claim.
- contradicted: the passages state the opposite of the claim.
- unsupported: the passages neither support nor contradict the claim.
- Judge the claim against the passages, not against the quote alone.
- Keep the reason concise and corpus-agnostic.

Claim:
{claim}

Quoted span:
{quote}

Document:
{document}

Passages:
{passages}
"""


def entailment_user_prompt(
    *,
    claim: str,
    quote: str,
    document: str,
    passages: str,
) -> str:
    return ENTAILMENT_USER_PROMPT.format(
        claim=str(claim or "").strip(),
        quote=str(quote or "").strip(),
        document=str(document or "").strip() or "(document unspecified)",
        passages=str(passages or "").strip() or "(no passages)",
    )


def parse_verdict_payload(content: str) -> dict[str, str]:
    payload = parse_response(extract_json_text(content))
    if not isinstance(payload, dict):
        raise IncompleteWindow("entailment response must be a JSON object")
    verdict = str(payload.get("verdict") or "").strip().casefold()
    if verdict not in VERDICTS:
        raise IncompleteWindow("verdict must be supported, contradicted, or unsupported")
    reason = payload.get("reason")
    if not isinstance(reason, str) or not reason.strip():
        raise IncompleteWindow("reason must be a non-empty string")
    return {"verdict": verdict, "reason": reason.strip()}


def format_passage_window(passages: list[dict[str, Any]]) -> str:
    blocks = []
    for row in passages:
        passage_id = str(row.get("id") or "").strip()
        text = str(row.get("text") or "").strip()
        header = f"[{passage_id}]" if passage_id else "[passage]"
        blocks.append(f"{header}\n{text}")
    return "\n\n".join(blocks)


def neighbor_passages(
    passage_id: str,
    sources: dict[str, dict[str, Any]],
    neighborhood: dict[str, list[str]] | None = None,
    *,
    neighbor_count: int = NEIGHBOR_RADIUS,
) -> list[dict[str, Any]]:
    mapping = neighborhood if neighborhood is not None else build_document_neighborhood(
        sources, neighbor_count=neighbor_count
    )
    neighbor_ids = mapping.get(passage_id) or ([passage_id] if passage_id in sources else [])
    return [sources[item] for item in neighbor_ids if item in sources]


def _passage_id_from_item(item: dict[str, Any]) -> str | None:
    members = item.get("members") or []
    if isinstance(members, list) and members:
        return str(members[0])
    span = item.get("span") if isinstance(item.get("span"), dict) else None
    if span and span.get("passage_id"):
        return str(span["passage_id"])
    return None


def _claim_item(
    *,
    item_id: str,
    kind: str,
    claim: str,
    quote: str,
    document: str | None,
    passage_id: str | None,
) -> dict[str, Any] | None:
    text = str(claim or "").strip()
    quoted = str(quote or "").strip()
    if not text or not quoted:
        return None
    return {
        "item_id": item_id,
        "kind": kind,
        "claim": text,
        "quote": quoted,
        "document": str(document or "").strip(),
        "passage_id": passage_id,
    }


def collect_timeline_items(payload: dict[str, Any]) -> list[dict[str, Any]]:
    items = []
    for index, event in enumerate(payload.get("events") or []):
        if not isinstance(event, dict):
            continue
        if event.get("status") and event.get("status") != "matched":
            continue
        item = _claim_item(
            item_id=f"timeline:{index}:{event.get('order') or index + 1}",
            kind="timeline_event",
            claim=event.get("fact") or "",
            quote=event.get("quote") or "",
            document=event.get("document"),
            passage_id=_passage_id_from_item(event),
        )
        if item:
            items.append(item)
    return items


def _collect_quote_node(
    items: list[dict[str, Any]],
    *,
    item_id: str,
    kind: str,
    node: dict[str, Any] | None,
    document: str | None,
    claim_fields: tuple[str, ...] = ("summary", "title"),
) -> None:
    if not isinstance(node, dict):
        return
    claim_parts = [str(node.get(field) or "").strip() for field in claim_fields]
    claim = " ".join(part for part in claim_parts if part)
    item = _claim_item(
        item_id=item_id,
        kind=kind,
        claim=claim,
        quote=node.get("quote") or "",
        document=document,
        passage_id=_passage_id_from_item(node),
    )
    if item:
        items.append(item)


def _collect_reversal(
    items: list[dict[str, Any]],
    *,
    item_id: str,
    node: dict[str, Any],
    document: str | None,
) -> None:
    premise_claim = " ".join(
        part for part in (
            str(node.get("title") or "").strip(),
            str(node.get("premise") or "").strip(),
        ) if part
    )
    resolution_claim = " ".join(
        part for part in (
            str(node.get("title") or "").strip(),
            str(node.get("reality") or "").strip(),
        ) if part
    )
    premise = _claim_item(
        item_id=f"{item_id}:premise",
        kind="reversal",
        claim=premise_claim,
        quote=node.get("premise_quote") or "",
        document=document,
        passage_id=(node.get("premise_members") or [None])[0] if node.get("premise_members") else _passage_id_from_item(node),
    )
    resolution = _claim_item(
        item_id=f"{item_id}:resolution",
        kind="reversal",
        claim=resolution_claim,
        quote=node.get("resolution_quote") or "",
        document=document,
        passage_id=(node.get("resolution_members") or [None])[0] if node.get("resolution_members") else None,
    )
    if premise:
        items.append(premise)
    if resolution:
        items.append(resolution)


def collect_hierarchy_items(payload: dict[str, Any]) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    _collect_quote_node(
        items,
        item_id="corpus:main",
        kind="plotline",
        node=payload.get("corpus_main_plotline"),
        document=None,
    )
    for index, subplot in enumerate(payload.get("corpus_subplots") or []):
        _collect_quote_node(
            items,
            item_id=f"corpus:subplot:{index}",
            kind="subplot",
            node=subplot,
            document=None,
        )
    for index, reversal in enumerate(payload.get("corpus_reversals") or []):
        if isinstance(reversal, dict):
            _collect_reversal(items, item_id=f"corpus:reversal:{index}", node=reversal, document=None)
    for document in payload.get("documents") or []:
        if not isinstance(document, dict):
            continue
        title = str(document.get("title") or "").strip()
        document_id = str(document.get("id") or title or "document")
        item = _claim_item(
            item_id=f"document:{document_id}",
            kind="document",
            claim=str(document.get("summary") or "").strip(),
            quote=document.get("quote") or "",
            document=title,
            passage_id=_passage_id_from_item(document),
        )
        if item:
            items.append(item)
        _collect_quote_node(
            items,
            item_id=f"document:{document_id}:main",
            kind="plotline",
            node=document.get("main_plotline"),
            document=title,
        )
        for index, subplot in enumerate(document.get("subplots") or []):
            _collect_quote_node(
                items,
                item_id=f"document:{document_id}:subplot:{index}",
                kind="subplot",
                node=subplot,
                document=title,
            )
        for index, reversal in enumerate(document.get("reversals") or []):
            if isinstance(reversal, dict):
                _collect_reversal(
                    items,
                    item_id=f"document:{document_id}:reversal:{index}",
                    node=reversal,
                    document=title,
                )
        for chapter in document.get("chapters") or []:
            if not isinstance(chapter, dict):
                continue
            chapter_id = str(chapter.get("id") or chapter.get("title") or "chapter")
            _collect_quote_node(
                items,
                item_id=f"chapter:{chapter_id}",
                kind="chapter",
                node=chapter,
                document=title,
            )
            for scene in chapter.get("scenes") or []:
                if not isinstance(scene, dict):
                    continue
                scene_id = str(scene.get("id") or scene.get("title") or "scene")
                _collect_quote_node(
                    items,
                    item_id=f"scene:{scene_id}",
                    kind="scene",
                    node=scene,
                    document=title,
                )
    return items


def _grounding_index(grounding: dict[str, Any] | None) -> dict[tuple[str, str, int], dict[str, Any]]:
    index: dict[tuple[str, str, int], dict[str, Any]] = {}
    if not isinstance(grounding, dict):
        return index
    for row in grounding.get("quotes") or []:
        if not isinstance(row, dict):
            continue
        owner = str(row.get("owner") or "")
        kind = str(row.get("kind") or "")
        try:
            item_index = int(row.get("index"))
        except (TypeError, ValueError):
            continue
        index[(owner, kind, item_index)] = row
    return index


def _passage_id_from_grounding(row: dict[str, Any] | None) -> str | None:
    if not isinstance(row, dict) or row.get("status") != "matched":
        return None
    span = row.get("span") if isinstance(row.get("span"), dict) else None
    if span and span.get("passage_id"):
        return str(span["passage_id"])
    return _passage_id_from_item(row)


def collect_entity_claim_items(
    payload: dict[str, Any] | list[Any],
    grounding: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    cards = payload.get("cards") if isinstance(payload, dict) else payload
    items: list[dict[str, Any]] = []
    if not isinstance(cards, list):
        if isinstance(payload, dict) and isinstance(payload.get("entities"), list):
            cards = payload.get("entities")
        else:
            return items
    grounded = _grounding_index(grounding if grounding is not None else (payload.get("teacher_grounding") if isinstance(payload, dict) else None))
    for card_index, card in enumerate(cards):
        row = card.get("payload") if isinstance(card, dict) and isinstance(card.get("payload"), dict) else card
        if not isinstance(row, dict):
            continue
        owner_name = str(row.get("canonical_name") or row.get("label") or f"card-{card_index}").strip()
        entity_class = str(row.get("entity_class") or row.get("class") or "").strip()
        owner_key = f"{entity_class}:{owner_name}" if entity_class else owner_name
        for claim_index, claim in enumerate(row.get("claims") or []):
            if not isinstance(claim, dict):
                continue
            if claim.get("kind") in {"relationship", "property"} and not claim.get("fact") and not claim.get("quote"):
                continue
            members = claim.get("members") or claim.get("support") or []
            passage_id = None
            if isinstance(members, list) and members:
                first = members[0]
                passage_id = first.get("passage_id") if isinstance(first, dict) else str(first)
            ground_row = grounded.get((owner_key, "claim", claim_index))
            if ground_row is not None:
                if ground_row.get("status") != "matched":
                    continue
                passage_id = _passage_id_from_grounding(ground_row) or passage_id
            item = _claim_item(
                item_id=f"entity:{owner_name}:claim:{claim_index}",
                kind="entity_claim",
                claim=claim.get("fact") or claim.get("value") or "",
                quote=claim.get("quote") or "",
                document=claim.get("document"),
                passage_id=passage_id,
            )
            if item:
                items.append(item)
        for rel_index, relationship in enumerate(row.get("relationships") or []):
            if not isinstance(relationship, dict):
                continue
            members = relationship.get("members") or relationship.get("support") or []
            passage_id = None
            if isinstance(members, list) and members:
                first = members[0]
                passage_id = first.get("passage_id") if isinstance(first, dict) else str(first)
            ground_row = grounded.get((owner_key, "relationship", rel_index))
            if ground_row is not None:
                if ground_row.get("status") != "matched":
                    continue
                passage_id = _passage_id_from_grounding(ground_row) or passage_id
            target = str(relationship.get("target") or relationship.get("name") or "").strip()
            relation = str(relationship.get("relation") or relationship.get("fact") or "").strip()
            claim_text = " ".join(part for part in (owner_name, relation, target) if part)
            item = _claim_item(
                item_id=f"entity:{owner_name}:relationship:{rel_index}",
                kind="entity_relationship",
                claim=claim_text,
                quote=relationship.get("quote") or "",
                document=relationship.get("document"),
                passage_id=passage_id,
            )
            if item:
                items.append(item)
    return items


def is_local_span_item(item: dict[str, Any]) -> bool:
    return str(item.get("kind") or "") in LOCAL_SPAN_KINDS


def filter_local_span_items(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [item for item in items if is_local_span_item(item)]


def verify_row_complete(row: dict[str, Any]) -> bool:
    if row.get("status") != "success" or not row.get("item_id"):
        return False
    if row.get("needs_adjudication") and not row.get("adjudicated"):
        return False
    return True


def completed_verify_rows(path: Path) -> dict[str, dict[str, Any]]:
    done: dict[str, dict[str, Any]] = {}
    for row in read_rows(path):
        if verify_row_complete(row):
            done[str(row["item_id"])] = row
    return done


def pending_adjudication_rows(path: Path) -> dict[str, dict[str, Any]]:
    pending: dict[str, dict[str, Any]] = {}
    for row in read_rows(path):
        item_id = row.get("item_id")
        if not item_id:
            continue
        key = str(item_id)
        if verify_row_complete(row):
            pending.pop(key, None)
            continue
        if row.get("status") == "success" and row.get("needs_adjudication"):
            pending[key] = row
    return pending


class OllamaVerifyClient:
    """Local Ollama chat client for the entailment gate. Tests inject complete()."""

    def __init__(
        self,
        base_url: str | None = None,
        *,
        model: str = DEFAULT_VERIFY_MODEL,
        num_ctx: int = VERIFY_NUM_CTX,
        temperature: float = VERIFY_TEMPERATURE,
        timeout: int | None = None,
        post: Callable[..., Any] | None = None,
    ):
        self.base_url = (base_url or os.getenv("OLLAMA_URL") or DEFAULT_OLLAMA_URL).rstrip("/")
        self.model = model
        self.num_ctx = int(num_ctx)
        self.temperature = float(temperature)
        self.timeout = None if timeout is None or timeout == 0 else timeout
        self._post = post or requests.post

    def complete(self, messages: list[dict[str, str]], think: bool = False) -> dict[str, Any]:
        payload = {
            "model": self.model,
            "messages": messages,
            "stream": False,
            "think": bool(think),
            "options": {
                "num_ctx": self.num_ctx,
                "temperature": self.temperature,
            },
        }
        response = self._post(
            self.base_url + "/api/chat",
            json=payload,
            timeout=(10, self.timeout),
        )
        response.raise_for_status()
        try:
            body = response.json()
        except ValueError as exc:
            raise IncompleteWindow("non-JSON Ollama verify response") from exc
        return body if isinstance(body, dict) else {"response": body}


def message_content_from_ollama(response: dict[str, Any]) -> str:
    message = response.get("message")
    if isinstance(message, dict) and isinstance(message.get("content"), str):
        return message["content"]
    raise IncompleteWindow("missing Ollama response content")


def _complete_verify(client, messages: list[dict[str, str]], *, think: bool) -> dict[str, Any]:
    complete = client.complete
    try:
        import inspect
        signature = inspect.signature(complete)
        if "think" in signature.parameters or any(
            param.kind == inspect.Parameter.VAR_KEYWORD for param in signature.parameters.values()
        ):
            return complete(messages, think=think)
    except (TypeError, ValueError):
        pass
    return complete(messages)


def verify_item(
    item: dict[str, Any],
    sources: dict[str, dict[str, Any]],
    client,
    *,
    neighborhood: dict[str, list[str]] | None = None,
    max_attempts: int = 3,
    think: bool = False,
    neighbor_count: int = NEIGHBOR_RADIUS,
) -> dict[str, Any]:
    passage_id = item.get("passage_id")
    if not passage_id or passage_id not in sources:
        return {
            "item_id": item["item_id"],
            "kind": item.get("kind"),
            "claim": item.get("claim"),
            "quote": item.get("quote"),
            "document": item.get("document"),
            "passage_id": passage_id,
            "status": "success",
            "verdict": "unsupported",
            "reason": "matched passage is missing from the inventory",
            "neighbor_ids": [],
        }
    window = neighbor_passages(
        str(passage_id),
        sources,
        neighborhood,
        neighbor_count=neighbor_count,
    )
    neighbor_ids = [str(row.get("id")) for row in window]
    prompt = entailment_user_prompt(
        claim=item["claim"],
        quote=item["quote"],
        document=item.get("document") or _document_title(sources[str(passage_id)]),
        passages=format_passage_window(window),
    )
    messages = [
        {"role": "system", "content": ENTAILMENT_SYSTEM_PROMPT},
        {"role": "user", "content": prompt},
    ]
    last_error = None
    for attempt in range(1, max_attempts + 1):
        try:
            response = _complete_verify(client, messages, think=think)
            parsed = parse_verdict_payload(message_content_from_ollama(response))
            return {
                "item_id": item["item_id"],
                "kind": item.get("kind"),
                "claim": item.get("claim"),
                "quote": item.get("quote"),
                "document": item.get("document"),
                "passage_id": passage_id,
                "neighbor_ids": neighbor_ids,
                "prompt_sha256": sha256_text(prompt),
                "attempt": attempt,
                "status": "success",
                "verdict": parsed["verdict"],
                "reason": parsed["reason"],
                "think": bool(think),
            }
        except (IncompleteWindow, ValueError, requests.RequestException, KeyError, TypeError) as exc:
            last_error = str(exc)
    return {
        "item_id": item["item_id"],
        "kind": item.get("kind"),
        "claim": item.get("claim"),
        "quote": item.get("quote"),
        "document": item.get("document"),
        "passage_id": passage_id,
        "neighbor_ids": neighbor_ids,
        "status": "failed",
        "verdict": "unsupported",
        "reason": last_error or "entailment verification failed",
    }


def summarize_verdicts(rows: list[dict[str, Any]]) -> dict[str, Any]:
    counts = {verdict: 0 for verdict in VERDICTS}
    flagged = []
    stage1_contradicted = 0
    stage2_adjudicated = 0
    stage2_overturned = 0
    for row in rows:
        verdict = row.get("verdict") if row.get("verdict") in VERDICTS else "unsupported"
        counts[verdict] += 1
        if row.get("stage1_verdict") == "contradicted":
            stage1_contradicted += 1
        if row.get("adjudicated"):
            stage2_adjudicated += 1
            if row.get("stage2_verdict") and row.get("stage2_verdict") != "contradicted":
                stage2_overturned += 1
        if verdict != "supported":
            flagged.append({
                "item_id": row.get("item_id"),
                "kind": row.get("kind"),
                "claim": row.get("claim"),
                "quote": row.get("quote"),
                "document": row.get("document"),
                "passage_id": row.get("passage_id"),
                "verdict": verdict,
                "reason": row.get("reason"),
                "stage1_verdict": row.get("stage1_verdict"),
                "stage1_reason": row.get("stage1_reason"),
                "stage2_verdict": row.get("stage2_verdict"),
                "stage2_reason": row.get("stage2_reason"),
            })
    total = len(rows)
    rates = {
        f"{verdict}_rate": (counts[verdict] / total) if total else 0.0
        for verdict in VERDICTS
    }
    return {
        "total": total,
        **counts,
        **rates,
        "flagged": flagged,
        "flagged_count": len(flagged),
        "stage1_contradicted": stage1_contradicted,
        "stage2_adjudicated": stage2_adjudicated,
        "stage2_overturned": stage2_overturned,
        "neighbor_radius": NEIGHBOR_RADIUS,
        "local_span_kinds": list(LOCAL_SPAN_KINDS),
    }


def _finalize_verify_row(
    stage1: dict[str, Any],
    stage2: dict[str, Any] | None = None,
) -> dict[str, Any]:
    row = dict(stage1)
    row["stage1_verdict"] = stage1.get("verdict")
    row["stage1_reason"] = stage1.get("reason")
    row["stage1_think"] = False
    row["needs_adjudication"] = False
    if stage2 is None:
        row["adjudicated"] = False
        row["stage2_verdict"] = None
        row["stage2_reason"] = None
        row["stage2_think"] = None
        row["think"] = False
        return row
    row["adjudicated"] = True
    row["stage2_verdict"] = stage2.get("verdict")
    row["stage2_reason"] = stage2.get("reason")
    row["stage2_think"] = True
    row["think"] = True
    if stage2.get("status") == "success" and stage2.get("verdict") in VERDICTS:
        row["verdict"] = stage2["verdict"]
        row["reason"] = stage2.get("reason")
        row["status"] = "success"
    else:
        row["verdict"] = stage1.get("verdict")
        row["reason"] = stage1.get("reason")
        row["stage2_status"] = stage2.get("status") or "failed"
        row["stage2_error"] = stage2.get("reason")
    return row


def run_verify(
    *,
    items: list[dict[str, Any]],
    sources: dict[str, dict[str, Any]],
    client,
    ledger_path: Path,
    max_attempts: int = 3,
    local_span_only: bool = True,
) -> dict[str, Any]:
    selected = filter_local_span_items(items) if local_span_only else list(items)
    if not selected:
        raise ValueError("no verifiable items found")
    neighborhood = build_document_neighborhood(sources, neighbor_count=NEIGHBOR_RADIUS)
    done = completed_verify_rows(ledger_path)
    pending = pending_adjudication_rows(ledger_path)
    rows = []
    for item in selected:
        cached = done.get(item["item_id"])
        if cached:
            rows.append(cached)
            continue
        stage1 = pending.get(item["item_id"])
        if stage1 is None:
            append(ledger_path, {
                "item_id": item["item_id"],
                "kind": item.get("kind"),
                "status": "dispatched",
                "stage": 1,
                "think": False,
            })
            stage1 = verify_item(
                item,
                sources,
                client,
                neighborhood=neighborhood,
                max_attempts=max_attempts,
                think=False,
                neighbor_count=NEIGHBOR_RADIUS,
            )
            stage1["stage"] = 1
            stage1["stage1_verdict"] = stage1.get("verdict")
            stage1["stage1_reason"] = stage1.get("reason")
            stage1["stage1_think"] = False
            if stage1.get("status") == "success" and stage1.get("verdict") == "contradicted":
                stage1["needs_adjudication"] = True
                stage1["adjudicated"] = False
                append(ledger_path, stage1)
            else:
                final = _finalize_verify_row(stage1)
                append(ledger_path, final)
                rows.append(final)
                continue
        append(ledger_path, {
            "item_id": item["item_id"],
            "kind": item.get("kind"),
            "status": "dispatched",
            "stage": 2,
            "think": True,
        })
        stage2 = verify_item(
            item,
            sources,
            client,
            neighborhood=neighborhood,
            max_attempts=max_attempts,
            think=True,
            neighbor_count=NEIGHBOR_RADIUS,
        )
        stage2["stage"] = 2
        final = _finalize_verify_row(stage1, stage2)
        append(ledger_path, final)
        rows.append(final)
    summary = summarize_verdicts(rows)
    summary["items"] = rows
    summary["local_span_only"] = bool(local_span_only)
    return summary


def load_json(path: Path) -> Any:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def collect_items_from_paths(
    *,
    timeline_path: Path | None = None,
    hierarchy_path: Path | None = None,
    cards_path: Path | None = None,
    grounding_path: Path | None = None,
) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    if timeline_path is not None:
        items.extend(collect_timeline_items(load_json(timeline_path)))
    if hierarchy_path is not None:
        items.extend(collect_hierarchy_items(load_json(hierarchy_path)))
    if cards_path is not None:
        grounding = load_json(grounding_path) if grounding_path is not None else None
        items.extend(collect_entity_claim_items(load_json(cards_path), grounding=grounding))
    if not items:
        raise ValueError("no verifiable items found")
    return items


def cli(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Fact-vs-passage entailment verifier.")
    parser.add_argument("--passages", type=Path, required=True, help="Read-only passage inventory JSON")
    parser.add_argument("--timeline", type=Path, help="Grounded timeline JSON")
    parser.add_argument("--hierarchy", type=Path, help="Grounded hierarchy JSON")
    parser.add_argument("--cards", type=Path, help="Optional entity-card JSON")
    parser.add_argument("--grounding", type=Path, help="Optional Pass 3 grounding report JSON")
    parser.add_argument("--ledger-dir", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--ollama-url", default=os.getenv("OLLAMA_URL", DEFAULT_OLLAMA_URL))
    parser.add_argument("--model", default=DEFAULT_VERIFY_MODEL)
    parser.add_argument("--num-ctx", type=int, default=VERIFY_NUM_CTX)
    parser.add_argument("--temperature", type=float, default=VERIFY_TEMPERATURE)
    parser.add_argument("--timeout", type=int, default=None)
    parser.add_argument("--max-attempts", type=int, default=3)
    parser.add_argument("--confirm-inference", action="store_true")
    parser.add_argument(
        "--include-macro",
        action="store_true",
        help="Also verify whole-document, plotline, subplot, chapter, and reversal items",
    )
    args = parser.parse_args(argv)
    if not args.confirm_inference:
        parser.error("live verification requires --confirm-inference")
    if not args.timeline and not args.hierarchy and not args.cards:
        parser.error("provide --timeline, --hierarchy, and/or --cards")
    args.ledger_dir.mkdir(parents=True, exist_ok=True)
    args.output_dir.mkdir(parents=True, exist_ok=True)
    inventory = load_passages_file(args.passages)
    items = collect_items_from_paths(
        timeline_path=args.timeline,
        hierarchy_path=args.hierarchy,
        cards_path=args.cards,
        grounding_path=args.grounding,
    )
    if not args.include_macro:
        items = filter_local_span_items(items)
        if not items:
            raise ValueError("no local-span items found")
    client = OllamaVerifyClient(
        args.ollama_url,
        model=args.model,
        num_ctx=args.num_ctx,
        temperature=args.temperature,
        timeout=args.timeout,
    )
    summary = run_verify(
        items=items,
        sources=inventory["sources"],
        client=client,
        ledger_path=args.ledger_dir / LEDGER_NAME,
        max_attempts=args.max_attempts,
        local_span_only=not args.include_macro,
    )
    write_json(args.output_dir / SUMMARY_NAME, summary)
    (args.output_dir / "verify.jsonl").write_text(
        "".join(canonical_json(row) + "\n" for row in summary["items"]),
        encoding="utf-8",
    )
    print(json.dumps({
        "total": summary["total"],
        "supported": summary["supported"],
        "contradicted": summary["contradicted"],
        "unsupported": summary["unsupported"],
        "flagged_count": summary["flagged_count"],
        "supported_rate": summary["supported_rate"],
        "stage1_contradicted": summary["stage1_contradicted"],
        "stage2_adjudicated": summary["stage2_adjudicated"],
        "stage2_overturned": summary["stage2_overturned"],
        "local_span_only": summary["local_span_only"],
    }))
    return 0


if __name__ == "__main__":
    raise SystemExit(cli())
