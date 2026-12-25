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
NEIGHBOR_RADIUS = 2
VERDICTS = ("supported", "contradicted", "unsupported")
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


def collect_entity_claim_items(payload: dict[str, Any] | list[Any]) -> list[dict[str, Any]]:
    cards = payload.get("cards") if isinstance(payload, dict) else payload
    items: list[dict[str, Any]] = []
    if not isinstance(cards, list):
        return items
    for card_index, card in enumerate(cards):
        row = card.get("payload") if isinstance(card, dict) and isinstance(card.get("payload"), dict) else card
        if not isinstance(row, dict):
            continue
        owner = str(row.get("canonical_name") or f"card-{card_index}").strip()
        for claim_index, claim in enumerate(row.get("claims") or []):
            if not isinstance(claim, dict):
                continue
            members = claim.get("members") or claim.get("support") or []
            passage_id = None
            if isinstance(members, list) and members:
                first = members[0]
                passage_id = first.get("passage_id") if isinstance(first, dict) else str(first)
            item = _claim_item(
                item_id=f"entity:{owner}:claim:{claim_index}",
                kind="entity_claim",
                claim=claim.get("fact") or "",
                quote=claim.get("quote") or "",
                document=claim.get("document"),
                passage_id=passage_id,
            )
            if item:
                items.append(item)
    return items


def completed_verify_rows(path: Path) -> dict[str, dict[str, Any]]:
    done: dict[str, dict[str, Any]] = {}
    for row in read_rows(path):
        if row.get("status") == "success" and row.get("item_id"):
            done[str(row["item_id"])] = row
    return done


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

    def complete(self, messages: list[dict[str, str]]) -> dict[str, Any]:
        payload = {
            "model": self.model,
            "messages": messages,
            "stream": False,
            "think": False,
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


def verify_item(
    item: dict[str, Any],
    sources: dict[str, dict[str, Any]],
    client,
    *,
    neighborhood: dict[str, list[str]] | None = None,
    max_attempts: int = 3,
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
    window = neighbor_passages(str(passage_id), sources, neighborhood)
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
            response = client.complete(messages)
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
    for row in rows:
        verdict = row.get("verdict") if row.get("verdict") in VERDICTS else "unsupported"
        counts[verdict] += 1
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
    }


def run_verify(
    *,
    items: list[dict[str, Any]],
    sources: dict[str, dict[str, Any]],
    client,
    ledger_path: Path,
    max_attempts: int = 3,
) -> dict[str, Any]:
    neighborhood = build_document_neighborhood(sources, neighbor_count=NEIGHBOR_RADIUS)
    done = completed_verify_rows(ledger_path)
    rows = []
    for item in items:
        cached = done.get(item["item_id"])
        if cached:
            rows.append(cached)
            continue
        append(ledger_path, {
            "item_id": item["item_id"],
            "kind": item.get("kind"),
            "status": "dispatched",
        })
        row = verify_item(
            item,
            sources,
            client,
            neighborhood=neighborhood,
            max_attempts=max_attempts,
        )
        append(ledger_path, row)
        rows.append(row)
    summary = summarize_verdicts(rows)
    summary["items"] = rows
    return summary


def load_json(path: Path) -> Any:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def collect_items_from_paths(
    *,
    timeline_path: Path | None = None,
    hierarchy_path: Path | None = None,
    cards_path: Path | None = None,
) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    if timeline_path is not None:
        items.extend(collect_timeline_items(load_json(timeline_path)))
    if hierarchy_path is not None:
        items.extend(collect_hierarchy_items(load_json(hierarchy_path)))
    if cards_path is not None:
        items.extend(collect_entity_claim_items(load_json(cards_path)))
    if not items:
        raise ValueError("no verifiable items found")
    return items


def cli(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Fact-vs-passage entailment verifier.")
    parser.add_argument("--passages", type=Path, required=True, help="Read-only passage inventory JSON")
    parser.add_argument("--timeline", type=Path, help="Grounded timeline JSON")
    parser.add_argument("--hierarchy", type=Path, help="Grounded hierarchy JSON")
    parser.add_argument("--cards", type=Path, help="Optional entity-card JSON")
    parser.add_argument("--ledger-dir", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--ollama-url", default=os.getenv("OLLAMA_URL", DEFAULT_OLLAMA_URL))
    parser.add_argument("--model", default=DEFAULT_VERIFY_MODEL)
    parser.add_argument("--num-ctx", type=int, default=VERIFY_NUM_CTX)
    parser.add_argument("--temperature", type=float, default=VERIFY_TEMPERATURE)
    parser.add_argument("--timeout", type=int, default=None)
    parser.add_argument("--max-attempts", type=int, default=3)
    parser.add_argument("--confirm-inference", action="store_true")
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
    )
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
    }))
    return 0


if __name__ == "__main__":
    raise SystemExit(cli())
