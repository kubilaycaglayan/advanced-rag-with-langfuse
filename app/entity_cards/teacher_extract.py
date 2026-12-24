"""Pass 1/2 teacher extractor with a frozen corpus prefix and resumable JSONL ledgers."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
from typing import Any, Callable

import requests

from app.entity_cards.build import append, read_rows
from app.entity_cards.contract import CLASSES
from app.entity_cards.teacher_prompts import (
    CLAIM_TOPICS,
    EPISTEMIC_STATUSES,
    pass1_user_prompt,
    pass2_user_prompt,
    retry_user_prompt,
)
from app.entity_cards.validation import IncompleteWindow, parse_response
from app.experiments.full_corpus_baseline import load_corpus_prompt
from app.identity import canonical_json

DEFAULT_LLAMA_SERVER_URL = "http://127.0.0.1:8080"
MAX_ATTEMPTS = 3
QUOTE_WORD_MIN = 8
QUOTE_WORD_MAX = 25


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def corpus_system_prefix(corpus_dir: Path, *, system_instruction: str | None = None) -> tuple[str, dict[str, Any]]:
    """Reuse the Stage 1 corpus prompt so messages[0] stays byte-identical."""
    kwargs = {}
    if system_instruction is not None:
        kwargs["system_instruction"] = system_instruction
    return load_corpus_prompt(Path(corpus_dir), **kwargs)


def teacher_messages(system_prompt: str, user_prompt: str, retry_error: str | None = None) -> list[dict[str, str]]:
    messages = [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": user_prompt},
    ]
    if retry_error:
        messages.append({"role": "user", "content": retry_user_prompt(retry_error)})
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
        lines = text.splitlines()
        if lines and lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip() == "```":
            lines = lines[:-1]
        text = "\n".join(lines).strip()
    return text


def word_count(quote: str) -> int:
    return len(str(quote).split())


def _require_str(value, field, *, allow_empty=False):
    if not isinstance(value, str):
        raise IncompleteWindow(f"{field} must be a string")
    if not allow_empty and not value.strip():
        raise IncompleteWindow(f"{field} must not be empty")
    return value


def validate_pass1_payload(payload: dict[str, Any], entity_class: str) -> dict[str, Any]:
    if not isinstance(payload, dict):
        raise IncompleteWindow("pass 1 payload must be an object")
    if payload.get("entity_class") != entity_class:
        raise IncompleteWindow("pass 1 entity_class mismatch")
    entities = payload.get("entities")
    if not isinstance(entities, list):
        raise IncompleteWindow("pass 1 entities must be an array")
    cleaned = []
    seen = set()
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
        cleaned.append({
            "canonical_name": name,
            "entity_class": entity_class,
            "aliases": [item.strip() for item in aliases if item.strip()],
            "disambiguation": disambiguation.strip(),
            "documents": [item.strip() for item in documents if item.strip()],
        })
    return {"entity_class": entity_class, "entities": cleaned}


def _validate_quote(quote: str, field: str, *, bounded: bool) -> str:
    text = _require_str(quote, field)
    if bounded:
        count = word_count(text)
        if count < QUOTE_WORD_MIN or count > QUOTE_WORD_MAX:
            raise IncompleteWindow(f"{field} must be an exact {QUOTE_WORD_MIN}-{QUOTE_WORD_MAX} word quote")
    return text


def validate_pass2_payload(payload: dict[str, Any], canonical_name: str, entity_class: str) -> dict[str, Any]:
    if not isinstance(payload, dict):
        raise IncompleteWindow("pass 2 payload must be an object")
    name = _require_str(payload.get("canonical_name"), "canonical_name").strip()
    if name.casefold() != canonical_name.strip().casefold():
        raise IncompleteWindow("pass 2 canonical_name mismatch")
    if payload.get("entity_class") != entity_class:
        raise IncompleteWindow("pass 2 entity_class mismatch")
    aliases = payload.get("aliases")
    claims = payload.get("claims")
    relationships = payload.get("relationships")
    if not isinstance(aliases, list) or not isinstance(claims, list) or not isinstance(relationships, list):
        raise IncompleteWindow("aliases, claims, and relationships must be arrays")
    clean_aliases = []
    for index, alias in enumerate(aliases):
        if not isinstance(alias, dict):
            raise IncompleteWindow(f"aliases[{index}] must be an object")
        clean_aliases.append({
            "name": _require_str(alias.get("name"), f"aliases[{index}].name").strip(),
            "context": _require_str(alias.get("context"), f"aliases[{index}].context", allow_empty=True),
            "quote": _validate_quote(alias.get("quote"), f"aliases[{index}].quote", bounded=False),
        })
    clean_claims = []
    for index, claim in enumerate(claims):
        if not isinstance(claim, dict):
            raise IncompleteWindow(f"claims[{index}] must be an object")
        topic = _require_str(claim.get("topic"), f"claims[{index}].topic")
        if topic not in CLAIM_TOPICS:
            raise IncompleteWindow(f"claims[{index}].topic is not a known topic")
        status = _require_str(claim.get("epistemic_status"), f"claims[{index}].epistemic_status")
        if status not in EPISTEMIC_STATUSES:
            raise IncompleteWindow(f"claims[{index}].epistemic_status is invalid")
        resolution_quote = claim.get("resolution_quote") or ""
        if resolution_quote:
            resolution_quote = _validate_quote(resolution_quote, f"claims[{index}].resolution_quote", bounded=True)
        clean_claims.append({
            "topic": topic,
            "fact": _require_str(claim.get("fact"), f"claims[{index}].fact").strip(),
            "epistemic_status": status,
            "held_by": _require_str(claim.get("held_by"), f"claims[{index}].held_by", allow_empty=True),
            "resolution": _require_str(claim.get("resolution"), f"claims[{index}].resolution", allow_empty=True),
            "document": _require_str(claim.get("document"), f"claims[{index}].document").strip(),
            "quote": _validate_quote(claim.get("quote"), f"claims[{index}].quote", bounded=True),
            "resolution_quote": resolution_quote,
        })
    clean_relationships = []
    for index, relation in enumerate(relationships):
        if not isinstance(relation, dict):
            raise IncompleteWindow(f"relationships[{index}] must be an object")
        clean_relationships.append({
            "target": _require_str(relation.get("target"), f"relationships[{index}].target").strip(),
            "relation": _require_str(relation.get("relation"), f"relationships[{index}].relation").strip(),
            "qualification": _require_str(relation.get("qualification"), f"relationships[{index}].qualification", allow_empty=True),
            "document": _require_str(relation.get("document"), f"relationships[{index}].document").strip(),
            "quote": _validate_quote(relation.get("quote"), f"relationships[{index}].quote", bounded=True),
        })
    return {
        "canonical_name": name,
        "entity_class": entity_class,
        "aliases": clean_aliases,
        "claims": clean_claims,
        "relationships": clean_relationships,
    }


def parse_teacher_json(content: str) -> dict[str, Any]:
    payload = parse_response(extract_json_text(content))
    if not isinstance(payload, dict):
        raise IncompleteWindow("teacher response must be a JSON object")
    return payload


def llama_server_payload(
    messages: list[dict[str, str]],
    *,
    model: str,
    temperature: float | None,
    think: Any,
    id_slot: int = 0,
    cache_prompt: bool = True,
) -> dict[str, Any]:
    normalized_think: Any = False if think in (False, None, "false", "off") else think
    payload: dict[str, Any] = {
        "model": model,
        "messages": messages,
        "stream": False,
        "cache_prompt": bool(cache_prompt),
        "id_slot": int(id_slot),
        "think": normalized_think,
        "chat_template_kwargs": {"enable_thinking": bool(normalized_think)},
    }
    if temperature is not None:
        payload["temperature"] = float(temperature)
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


class LlamaServerClient:
    """OpenAI-compatible llama-server client. Tests inject a fake complete()."""

    def __init__(
        self,
        base_url: str | None = None,
        *,
        model: str = "teacher",
        temperature: float | None = 0,
        think: Any = "off",
        id_slot: int = 0,
        timeout: int = 1800,
        post: Callable[..., Any] | None = None,
    ):
        self.base_url = (base_url or os.getenv("LLAMA_SERVER_URL") or DEFAULT_LLAMA_SERVER_URL).rstrip("/")
        self.model = model
        self.temperature = temperature
        self.think = think
        self.id_slot = id_slot
        self.timeout = timeout
        self._post = post or requests.post

    def complete(self, messages: list[dict[str, str]]) -> dict[str, Any]:
        payload = llama_server_payload(
            messages,
            model=self.model,
            temperature=self.temperature,
            think=self.think,
            id_slot=self.id_slot,
        )
        response = self._post(
            self.base_url + "/v1/chat/completions",
            json=payload,
            timeout=(10, self.timeout),
        )
        response.raise_for_status()
        try:
            return response.json()
        except ValueError as exc:
            raise IncompleteWindow("non-JSON llama-server response") from exc


def run_ledger_call(
    *,
    ledger_path: Path,
    target_key: str,
    system_prompt: str,
    user_prompt: str,
    client,
    validator: Callable[[dict[str, Any]], dict[str, Any]],
    max_attempts: int = MAX_ATTEMPTS,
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
    for attempt in range(start, max_attempts + 1):
        messages = teacher_messages(system_prompt, user_prompt, last_error if attempt > 1 else None)
        if messages[0]["content"] != system_prompt:
            raise RuntimeError("system prefix mutated")
        append(ledger_path, {
            "target_key": target_key,
            "prompt_sha256": prompt_digest,
            "system_prompt_sha256": prefix_sha256(system_prompt),
            "attempt": attempt,
            "status": "dispatched",
        })
        try:
            response = client.complete(messages)
            payload = validator(parse_teacher_json(message_content(response)))
            row = {
                "target_key": target_key,
                "prompt_sha256": prompt_digest,
                "system_prompt_sha256": prefix_sha256(system_prompt),
                "attempt": attempt,
                "status": "success",
                "payload": payload,
            }
            append(ledger_path, row)
            return row
        except (IncompleteWindow, ValueError, requests.RequestException, KeyError, TypeError) as exc:
            last_error = str(exc)
            append(ledger_path, {
                "target_key": target_key,
                "prompt_sha256": prompt_digest,
                "system_prompt_sha256": prefix_sha256(system_prompt),
                "attempt": attempt,
                "status": "failed",
                "error": last_error,
            })
    raise IncompleteWindow(f"{target_key} exhausted retries: {last_error}")


def pass1_target_key(entity_class: str) -> str:
    return f"pass1:{entity_class}"


def pass2_target_key(canonical_name: str, entity_class: str) -> str:
    return f"pass2:{entity_class}:{canonical_name}"


def run_pass1(*, corpus_dir: Path, ledger_path: Path, client, system_instruction: str | None = None) -> dict[str, Any]:
    system_prompt, summary = corpus_system_prefix(corpus_dir, system_instruction=system_instruction)
    roster = []
    class_rows = []
    for entity_class in CLASSES:
        user_prompt = pass1_user_prompt(entity_class)
        row = run_ledger_call(
            ledger_path=ledger_path,
            target_key=pass1_target_key(entity_class),
            system_prompt=system_prompt,
            user_prompt=user_prompt,
            client=client,
            validator=lambda payload, entity_class=entity_class: validate_pass1_payload(payload, entity_class),
        )
        class_rows.append(row)
        roster.extend(row["payload"]["entities"])
    return {
        "system_prompt_sha256": summary["system_prompt_sha256"],
        "corpus": summary,
        "classes": class_rows,
        "roster": roster,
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
) -> dict[str, Any]:
    system_prompt, summary = corpus_system_prefix(corpus_dir, system_instruction=system_instruction)
    selected = select_pilot_entities(roster, pilot_count)
    cards = []
    for entity in selected:
        user_prompt = pass2_user_prompt(entity["canonical_name"], entity["entity_class"], entity.get("aliases") or [])
        row = run_ledger_call(
            ledger_path=ledger_path,
            target_key=pass2_target_key(entity["canonical_name"], entity["entity_class"]),
            system_prompt=system_prompt,
            user_prompt=user_prompt,
            client=client,
            validator=lambda payload, entity=entity: validate_pass2_payload(
                payload, entity["canonical_name"], entity["entity_class"]
            ),
        )
        cards.append(row)
    return {
        "system_prompt_sha256": summary["system_prompt_sha256"],
        "corpus": summary,
        "selected": selected,
        "cards": cards,
    }


def write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(canonical_json(value) + "\n", encoding="utf-8")


def cli(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Teacher Pass 1/2 extractor (llama-server).")
    parser.add_argument("--corpus-dir", type=Path, required=True)
    parser.add_argument("--ledger-dir", type=Path, required=True)
    parser.add_argument("--pass", dest="pass_name", choices=("1", "2", "both"), default="both")
    parser.add_argument("--pilot-count", type=int)
    parser.add_argument("--llama-server-url", default=os.getenv("LLAMA_SERVER_URL", DEFAULT_LLAMA_SERVER_URL))
    parser.add_argument("--model", default="teacher")
    parser.add_argument("--think", default="off")
    parser.add_argument("--temperature", type=float, default=0)
    parser.add_argument("--id-slot", type=int, default=0)
    parser.add_argument("--roster", type=Path, help="Pass 1 roster JSON for Pass 2")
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
    )
    args.ledger_dir.mkdir(parents=True, exist_ok=True)
    roster = None
    if args.pass_name in {"1", "both"}:
        result = run_pass1(corpus_dir=args.corpus_dir, ledger_path=args.ledger_dir / "pass1.jsonl", client=client)
        write_json(args.ledger_dir / "roster.json", result)
        roster = result["roster"]
        print(json.dumps({"pass": 1, "entities": len(roster), "system_prompt_sha256": result["system_prompt_sha256"]}))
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
        )
        write_json(args.ledger_dir / "cards.json", result)
        print(json.dumps({"pass": 2, "cards": len(result["cards"]), "system_prompt_sha256": result["system_prompt_sha256"]}))
    return 0


if __name__ == "__main__":
    raise SystemExit(cli())
