"""Corpus-agnostic, cost-capped cross-model fact auditor using OpenAI API with prompt caching."""
from __future__ import annotations

import argparse
import json
import os
import time
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from app.entity_cards.build import append, read_rows
from app.entity_cards.teacher_extract import (
    load_corpus_document_texts,
    resolve_document_selection,
    sha256_text,
    single_document_system_prefix,
    write_json,
)
from app.entity_cards.teacher_ground import (
    ground_quote,
    load_passages_file,
    prepare_inventory,
)
from app.entity_cards.validation import IncompleteWindow
from app.identity import canonical_json
from app.indexing.teacher_fullbook_audit import (
    apply_audit_findings,
    build_document_audit_batches,
    parse_audit_response,
    verify_finding_quotes,
)
from app.indexing.teacher_repair import _locate_hierarchy_target, extract_scene_records
from app.indexing.teacher_timeline import assert_no_stray_scripts
from app.indexing.teacher_verify import DocumentEvidenceIndex, format_passage_window

DEFAULT_OPENAI_BASE_URL = "https://api.openai.com/v1"
DEFAULT_CROSS_MODEL = "gpt-5.6-luna"
DEFAULT_MAX_USD = 1.50
DEFAULT_REASONING_EFFORT = "low"
DEFAULT_MAX_COMPLETION_TOKENS = 16384
CROSS_LEDGER_NAME = "cross-audit.jsonl"
CROSS_REPORT_NAME = "cross-audit-report.json"

# Published OpenAI API USD prices per 1M tokens:
# (standard_input, cached_input, output)
# Models with long-context tiers list (threshold_tokens, short_tuple, long_tuple).
MODEL_PRICING_PER_1M: dict[str, dict[str, Any]] = {
    "gpt-5.6-luna": {
        "tier_threshold": 272_000,
        "short": (0.20, 0.02, 1.20),
        "long": (0.40, 0.04, 1.80),
    },
    "gpt-5.4-mini": {
        "short": (0.75, 0.075, 4.50),
    },
    "gpt-5.4-nano": {
        "short": (0.20, 0.02, 1.25),
    },
    "gpt-4.1-mini": {
        "short": (0.40, 0.10, 1.60),
    },
    "gpt-4.1": {
        "short": (2.00, 0.50, 8.00),
    },
    "gpt-4o-mini": {
        "short": (0.15, 0.075, 0.60),
    },
}
FALLBACK_PRICING_PER_1M = (2.00, 0.50, 8.00)

CROSS_AUDIT_DOCUMENT_PROMPT = """You are an independent, rigorous cross-model fact-checker with the complete target document in your system context.
Inspect EVERY item in the JSON list below against the full text of the target document and report ONLY genuine, text-contradicted factual errors.

Return valid JSON matching this schema and nothing else:
{{
  "findings": [
    {{
      "node_id": "exact node_id copied from the input list",
      "error_class": "simile_literalization|kinship_or_role|gender_or_pronoun|agency_or_direction|borrowed_identity|numeric_or_date|self_loop_or_misnaming|factual_contradiction",
      "wrong_excerpt": "exact erroneous phrase from the input item",
      "explanation": "concise explanation of why the document contradicts it",
      "disproving_quote": "exact 10-55 word continuous verbatim quote copied word-for-word from the target document that DIRECTLY CONTRADICTS wrong_excerpt (NO ellipses ...)",
      "action": "rewrite|drop",
      "corrected_text": "COMPLETE full corrected text for the entire field from first word to last word (for summaries, plotlines, subplots, reversals, chapters, scenes, events, or claims — NEVER return only a replacement phrase or partial sentence!; empty string if drop or relationship)",
      "corrected_target": "corrected target entity name (for relationships only; must differ from card owner; empty string if unchanged or drop or non-relationship)",
      "corrected_relation": "corrected short relation label (for relationships only; keep existing relation or revise if wrong; empty string if drop or non-relationship)",
      "corrected_qualification": "corrected brief qualification (for relationships only; preserve accurate details; empty string if unchanged or drop or non-relationship)"
    }}
  ]
}}

High-priority factual traps to hunt systematically:
1. simile_literalization: check EVERY strong literal label (e.g. twin, sibling, biological parent, spouse, owner, murderer). If the text only uses a simile or comparison ("could have been X", "like X", "resembled X"), asserting literal X is a serious error.
2. agency_or_direction: verify WHO actually committed each death, crime, assault, imprisonment, discovery, or betrayal. Never allow "A killed/murdered B" if B died by suicide, accident, or another actor C. Never invert subject and object (who harmed whom).
3. kinship_or_role: verify exact family/biological/legal/professional links, multi-step relations (a sibling's grandchild is a great-niece/great-nephew, not a grandchild), and possessives ("A's relative" wrongly attributed to B). Before rewriting any kinship link, verify pronoun antecedents across surrounding sentences (e.g., if a sentence says "X was not the one — it was her sister Y", verify whose sister Y is and what Y's true relationship to every other named person is before writing the correction).
4. gender_or_pronoun: verify character genders, pronoun referents, and duplicated/garbled character names.
5. borrowed_identity: if person A uses person B's passport, name, or identity, do NOT attribute A's actions literally to B.
6. numeric_or_date: verify specific numbers, ages, counts, dates, durations (e.g. weeks vs months vs years), and chapter-boundary drift (a chapter summary attributing events from a different chapter).
7. self_loop_or_misnaming: any entity relationship where target equals card owner (self-loop), wrong first/last name for a character/organization, or an entity alias that actually belongs to a DIFFERENT entity (e.g. a disguise/nickname used by another character rather than the card owner).
8. factual_contradiction: any other concrete event, outcome, location, or attribution directly disproven by the document text.

Strict anti-false-positive rules:
- If EVERY item is factually accurate, return {{"findings": []}}.
- Do NOT flag harmless stylistic compression, omitted secondary details, valid nicknames/aliases for the same entity, or minor wording preferences.
- NEVER flag a fact merely because you think "the document does not mention X" unless you cite a verbatim disproving_quote that DIRECTLY CONTRADICTS X (e.g., gives a conflicting date/name/outcome). Do not cite an unrelated passage as a disproving_quote.
- For entity_alias items: KEEP genuine nicknames, pen names, disguises, and cover identities actually used by the card owner in the text. ONLY drop an alias if it actually belongs to a DIFFERENT character/entity, names a sub-location/district/street inside a larger place, or names a separate object/concept.
- For scene_summary items: judge whether the facts described in the scene contradict the document text; do NOT overwrite an accurate scene with generic filler solely because it sits near an adjacent chapter boundary.
- Respect epistemic framing: if an item is a reversal PREMISE or marked false_premise_disproven / alleged_unverified, check ONLY that the document establishes that belief/assumption existed—do NOT flag a premise merely because it is later disproven!
- For EVERY finding, copy disproving_quote as an EXACT continuous verbatim substring (10-55 words, NO "..." ellipses) from inside === DOCUMENT: {document_title} === ... === END DOCUMENT: {document_title} ===.
- Use "action": "drop" ONLY for entity claims, entity relationships, entity aliases, or timeline events that belong to the wrong entity or are fabricated with no faithful in-slot fix. NEVER use "action": "drop" for summaries, plotlines, subplots, reversals, chapters, or scenes—always rewrite those cleanly preserving all already-accurate facts.
- CRITICAL REWRITE REQUIREMENT: When action is "rewrite" on any summary, plotline, subplot, reversal, chapter, scene, event, or claim, corrected_text MUST contain the COMPLETE full text of that item with ALL already-accurate sentences preserved verbatim and ONLY the specific erroneous phrase fixed. NEVER return a short replacement snippet or drop untouched sentences!
- Keep all text corpus-agnostic in style and in the same script/language as the document.

Target document: {document_title}
Batch type: {batch_kind}
Items to audit (JSON):
{items_json}
"""

CROSS_AUDIT_CORPUS_PROMPT = """You are an independent, rigorous cross-model fact-checker auditing corpus-level synthesis arcs against verified per-document summaries and retrieved source passages.
Inspect EVERY corpus-level item below and report ONLY genuine factual errors contradicted by the source passages or verified document summaries.

Return valid JSON matching this schema and nothing else:
{{
  "findings": [
    {{
      "node_id": "exact node_id copied from the input list",
      "error_class": "simile_literalization|kinship_or_role|gender_or_pronoun|agency_or_direction|borrowed_identity|numeric_or_date|self_loop_or_misnaming|factual_contradiction",
      "wrong_excerpt": "exact erroneous phrase from the input item",
      "explanation": "concise explanation of why the source text contradicts it",
      "disproving_quote": "exact 10-55 word continuous verbatim quote copied word-for-word from the Source Passages below (NO ellipses ...)",
      "action": "rewrite",
      "corrected_text": "complete corrected text preserving all accurate facts and concise length",
      "corrected_target": "",
      "corrected_relation": "",
      "corrected_qualification": ""
    }}
  ]
}}

Rules:
- Hunt aggressively for literalized similes, wrong cause/agent of death or crime (suicide vs murder, wrong perpetrator), wrong kinship/possessives, gender/pronoun errors, borrowed-identity conflation, and numeric/date errors.
- Respect epistemic framing: for reversal PREMISE nodes, check only that the initial belief existed; do NOT flag a premise merely because it is later disproven.
- NEVER use "action": "drop" on corpus-level nodes; always rewrite cleanly.
- Copy disproving_quote verbatim word-for-word (10-55 continuous words, NO ellipses) from the Source Passages section below.
- If all items are factually accurate, return {{"findings": []}}.

Verified per-document macro summaries:
{doc_summaries_json}

Source Passages:
{passages_text}

Corpus-level items to audit (JSON):
{items_json}
"""


class BudgetExceeded(RuntimeError):
    """Raised when an API call would exceed the configured hard USD budget."""


def load_openai_api_key(*, env_file: Path | None = None) -> str:
    env_key = os.environ.get("OPENAI_API_KEY", "").strip()
    if env_key:
        return env_key
    candidate = env_file if env_file is not None else Path(".env")
    if candidate.exists():
        for raw_line in candidate.read_text(encoding="utf-8").splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#"):
                continue
            if line.startswith("export "):
                line = line[len("export "):].strip()
            if line.startswith("OPENAI_API_KEY="):
                val = line.split("=", 1)[1].strip().strip('"').strip("'")
                if val:
                    return val
    raise RuntimeError("OPENAI_API_KEY not found in environment or .env file")


def pricing_for_model(model: str, *, prompt_tokens: int = 0) -> tuple[float, float, float]:
    norm = str(model or "").strip().casefold()
    spec = MODEL_PRICING_PER_1M.get(norm)
    if spec is None:
        for prefix, candidate in MODEL_PRICING_PER_1M.items():
            if norm.startswith(prefix):
                spec = candidate
                break
    if spec is None:
        return FALLBACK_PRICING_PER_1M
    threshold = spec.get("tier_threshold")
    if threshold is not None and prompt_tokens > int(threshold) and "long" in spec:
        return spec["long"]
    return spec["short"]


def estimate_cost_usd(
    model: str,
    *,
    prompt_tokens: int,
    cached_tokens: int = 0,
    completion_tokens: int = 0,
) -> float:
    in_rate, cached_rate, out_rate = pricing_for_model(model, prompt_tokens=prompt_tokens)
    cached = max(0, min(int(cached_tokens), int(prompt_tokens)))
    uncached = max(0, int(prompt_tokens) - cached)
    comp = max(0, int(completion_tokens))
    return (uncached * in_rate + cached * cached_rate + comp * out_rate) / 1_000_000.0


def _uses_reasoning_effort(model: str) -> bool:
    norm = str(model or "").strip().casefold()
    return norm.startswith(("gpt-5", "o1", "o3", "o4"))


class OpenAICrossAuditClient:
    """Minimal, zero-dependency OpenAI Chat Completions client with hard USD spend tracking."""

    def __init__(
        self,
        *,
        api_key: str,
        model: str = DEFAULT_CROSS_MODEL,
        base_url: str = DEFAULT_OPENAI_BASE_URL,
        max_usd: float = DEFAULT_MAX_USD,
        initial_spent_usd: float = 0.0,
        reasoning_effort: str = DEFAULT_REASONING_EFFORT,
        max_completion_tokens: int = DEFAULT_MAX_COMPLETION_TOKENS,
        temperature: float | None = None,
        timeout: float = 300.0,
        max_http_retries: int = 4,
    ) -> None:
        self.api_key = api_key
        self.model = model
        self.base_url = base_url.rstrip("/")
        self.max_usd = float(max_usd)
        self.spent_usd = float(initial_spent_usd)
        self.reasoning_effort = reasoning_effort
        self.max_completion_tokens = int(max_completion_tokens)
        self.temperature = temperature
        self.timeout = float(timeout)
        self.max_http_retries = int(max_http_retries)
        self.total_prompt_tokens = 0
        self.total_cached_tokens = 0
        self.total_completion_tokens = 0
        self.total_reasoning_tokens = 0
        self.calls_made = 0
        self._cache_key_supported = True

    def _preflight_budget(self, messages: list[dict[str, str]]) -> None:
        if self.spent_usd >= self.max_usd:
            raise BudgetExceeded(
                f"hard budget cap reached before call: spent=${self.spent_usd:.4f} >= max=${self.max_usd:.4f}"
            )
        # Conservative lower-bound preflight check assuming cached prompt (~chars/4) + small output
        est_tokens = sum(len(str(m.get("content") or "")) for m in messages) // 4
        min_call_usd = estimate_cost_usd(
            self.model,
            prompt_tokens=est_tokens,
            cached_tokens=int(est_tokens * 0.85) if self.calls_made > 0 else 0,
            completion_tokens=500,
        )
        if self.spent_usd + min_call_usd > self.max_usd:
            raise BudgetExceeded(
                f"estimated call (${min_call_usd:.4f}) would exceed hard budget cap "
                f"(spent=${self.spent_usd:.4f}, max=${self.max_usd:.4f})"
            )

    def complete(
        self,
        messages: list[dict[str, str]],
        *,
        prompt_cache_key: str | None = None,
    ) -> dict[str, Any]:
        self._preflight_budget(messages)
        payload: dict[str, Any] = {
            "model": self.model,
            "messages": messages,
            "response_format": {"type": "json_object"},
            "max_completion_tokens": self.max_completion_tokens,
        }
        if _uses_reasoning_effort(self.model) and self.reasoning_effort:
            payload["reasoning_effort"] = self.reasoning_effort
        if self.temperature is not None and not _uses_reasoning_effort(self.model):
            payload["temperature"] = self.temperature
        if prompt_cache_key and self._cache_key_supported:
            payload["prompt_cache_key"] = prompt_cache_key

        url = f"{self.base_url}/chat/completions"
        last_exc: Exception | None = None
        for attempt in range(1, self.max_http_retries + 1):
            req = Request(
                url,
                data=json.dumps(payload).encode("utf-8"),
                headers={
                    "Authorization": f"Bearer {self.api_key}",
                    "Content-Type": "application/json",
                },
                method="POST",
            )
            try:
                with urlopen(req, timeout=self.timeout) as resp:
                    body = json.loads(resp.read().decode("utf-8"))
                usage = body.get("usage") if isinstance(body.get("usage"), dict) else {}
                p_tok = int(usage.get("prompt_tokens") or 0)
                c_tok = int(usage.get("completion_tokens") or 0)
                p_details = usage.get("prompt_tokens_details") or {}
                c_details = usage.get("completion_tokens_details") or {}
                cached_tok = int(p_details.get("cached_tokens") or 0)
                reason_tok = int(c_details.get("reasoning_tokens") or 0)
                call_usd = estimate_cost_usd(
                    self.model,
                    prompt_tokens=p_tok,
                    cached_tokens=cached_tok,
                    completion_tokens=c_tok,
                )
                self.spent_usd += call_usd
                self.total_prompt_tokens += p_tok
                self.total_cached_tokens += cached_tok
                self.total_completion_tokens += c_tok
                self.total_reasoning_tokens += reason_tok
                self.calls_made += 1
                choice = (body.get("choices") or [{}])[0]
                msg = choice.get("message") if isinstance(choice, dict) else {}
                content = str((msg or {}).get("content") or "")
                return {
                    "content": content,
                    "finish_reason": choice.get("finish_reason") if isinstance(choice, dict) else None,
                    "usage": {
                        "prompt_tokens": p_tok,
                        "cached_tokens": cached_tok,
                        "completion_tokens": c_tok,
                        "reasoning_tokens": reason_tok,
                        "call_usd": round(call_usd, 6),
                        "cumulative_usd": round(self.spent_usd, 6),
                    },
                }
            except HTTPError as exc:
                err_body = exc.read().decode("utf-8", errors="replace")[:500]
                if exc.code == 400 and "prompt_cache_key" in err_body and "prompt_cache_key" in payload:
                    self._cache_key_supported = False
                    payload.pop("prompt_cache_key", None)
                    continue
                if exc.code in {429, 500, 502, 503, 504} and attempt < self.max_http_retries:
                    time.sleep(min(30.0, 2.0 ** attempt))
                    last_exc = RuntimeError(f"OpenAI HTTP {exc.code}: {err_body}")
                    continue
                raise RuntimeError(f"OpenAI HTTP {exc.code}: {err_body}") from exc
            except (URLError, TimeoutError, OSError) as exc:
                last_exc = exc
                if attempt < self.max_http_retries:
                    time.sleep(min(30.0, 2.0 ** attempt))
                    continue
                raise RuntimeError(f"OpenAI network error: {exc}") from exc
        raise RuntimeError(f"OpenAI request failed after retries: {last_exc}")


def _lookup_current_value(
    node_id: str,
    *,
    hierarchy: dict[str, Any] | None = None,
    timeline: dict[str, Any] | list[Any] | None = None,
    cards_payload: dict[str, Any] | list[Any] | None = None,
) -> Any:
    if node_id.startswith("timeline:") and timeline is not None:
        events = timeline if isinstance(timeline, list) else (timeline.get("events") or [])
        try:
            idx = int(node_id.split(":")[1])
            return events[idx].get("fact") if 0 <= idx < len(events) else ""
        except (IndexError, ValueError, AttributeError):
            return ""
    if node_id.startswith("entity:") and cards_payload is not None:
        raw_cards = cards_payload.get("cards") if isinstance(cards_payload, dict) else cards_payload
        by_owner: dict[str, dict[str, Any]] = {}
        for idx, card in enumerate(raw_cards or []):
            row = card.get("payload") if isinstance(card, dict) and isinstance(card.get("payload"), dict) else card
            if isinstance(row, dict):
                owner = str(row.get("canonical_name") or row.get("label") or f"card-{idx}").strip()
                by_owner[owner] = row
        body = node_id[len("entity:"):]
        is_res = body.endswith(":resolution")
        if is_res:
            body = body[:-len(":resolution")]
        if ":claim:" in body:
            owner, idx_s = body.rsplit(":claim:", 1)
            row = by_owner.get(owner) or {}
            claims = row.get("claims") or []
            try:
                cl = claims[int(idx_s)]
                return cl.get("resolution" if is_res else "fact") or ""
            except (ValueError, IndexError, AttributeError):
                return ""
        if ":alias:" in body:
            owner, idx_s = body.rsplit(":alias:", 1)
            row = by_owner.get(owner) or {}
            aliases = row.get("aliases") or []
            try:
                al = aliases[int(idx_s)]
                return al.get("name") if isinstance(al, dict) else str(al)
            except (ValueError, IndexError, AttributeError):
                return ""
        if ":relationship:" in body:
            owner, idx_s = body.rsplit(":relationship:", 1)
            row = by_owner.get(owner) or {}
            rels = row.get("relationships") or []
            try:
                rl = rels[int(idx_s)]
                return {
                    "target": rl.get("target") or rl.get("name") or "",
                    "relation": rl.get("relation") or "",
                    "qualification": rl.get("qualification") or "",
                }
            except (ValueError, IndexError, AttributeError):
                return None
    if hierarchy is not None:
        located = _locate_hierarchy_target(hierarchy, node_id)
        if located is not None:
            target_dict, field_name, _doc = located
            return target_dict.get(field_name) or ""
    return ""


def build_proposed_diffs(
    findings: list[dict[str, Any]],
    *,
    hierarchy: dict[str, Any] | None = None,
    timeline: dict[str, Any] | list[Any] | None = None,
    cards_payload: dict[str, Any] | list[Any] | None = None,
) -> list[dict[str, Any]]:
    diffs: list[dict[str, Any]] = []
    for row in findings:
        nid = str(row.get("node_id") or "")
        before = _lookup_current_value(
            nid,
            hierarchy=hierarchy,
            timeline=timeline,
            cards_payload=cards_payload,
        )
        if ":relationship:" in nid and nid.startswith("entity:"):
            if row.get("action") == "drop":
                after: Any = None
            else:
                b = before if isinstance(before, dict) else {"target": "", "relation": "", "qualification": ""}
                new_tgt = str(row.get("corrected_target") or "").strip() or b.get("target", "")
                new_rel = str(row.get("corrected_relation") or "").strip()
                new_qual = str(row.get("corrected_qualification") or "").strip()
                corr_text = str(row.get("corrected_text") or "").strip()
                if not new_rel and not new_qual and corr_text:
                    wrong_ex = str(row.get("wrong_excerpt") or "").strip().casefold()
                    if (
                        wrong_ex
                        and wrong_ex in str(b.get("relation") or "").casefold()
                        and wrong_ex not in str(b.get("qualification") or "").casefold()
                    ):
                        new_rel = corr_text
                    else:
                        new_qual = corr_text
                after = {
                    "target": new_tgt,
                    "relation": new_rel or b.get("relation", ""),
                    "qualification": new_qual or b.get("qualification", ""),
                }
        else:
            after = "" if row.get("action") == "drop" else str(row.get("corrected_text") or "")
        diffs.append({
            "node_id": nid,
            "error_class": row.get("error_class"),
            "action": row.get("action"),
            "quote_verified": bool(row.get("quote_verified")),
            "script_clean": bool(row.get("script_clean", True)),
            "disproving_passage_id": row.get("disproving_passage_id"),
            "wrong_excerpt": row.get("wrong_excerpt"),
            "explanation": row.get("explanation"),
            "disproving_quote": row.get("disproving_quote"),
            "before": before,
            "after": after,
        })
    return diffs


def format_review_markdown(
    *,
    title: str,
    model: str,
    spent_usd: float,
    diffs: list[dict[str, Any]],
) -> str:
    verified_n = sum(1 for d in diffs if d["quote_verified"] and d["script_clean"])
    lines = [
        f"# Cross-Model Audit Review: {title}",
        "",
        f"- Model: `{model}`",
        f"- Total findings: **{len(diffs)}** (quote-verified & script-clean: **{verified_n}**)",
        f"- Total API spend: **${spent_usd:.4f}**",
        "",
    ]
    if not diffs:
        lines.append("_No factual discrepancies found._")
        return "\n".join(lines) + "\n"
    for i, d in enumerate(diffs, start=1):
        status = "VERIFIED" if (d["quote_verified"] and d["script_clean"]) else "UNVERIFIED"
        lines.append(f"## {i}. `{d['node_id']}` [{d['error_class']} | {d['action']} | {status}]")
        lines.append(f"- **Wrong excerpt:** {d.get('wrong_excerpt') or ''}")
        lines.append(f"- **Explanation:** {d.get('explanation') or ''}")
        lines.append(f"- **Disproving quote** (`{d.get('disproving_passage_id') or 'doc-match'}`): \"{d.get('disproving_quote') or ''}\"")
        lines.append(f"- **BEFORE:** {json.dumps(d['before'], ensure_ascii=False) if isinstance(d['before'], dict) else d['before']}")
        lines.append(f"- **AFTER:** {json.dumps(d['after'], ensure_ascii=False) if isinstance(d['after'], dict) else d['after']}")
        lines.append("")
    return "\n".join(lines)


def _ledger_spent_usd(ledger_path: Path) -> float:
    total = 0.0
    for row in read_rows(ledger_path):
        usage = row.get("usage")
        if isinstance(usage, dict) and usage.get("call_usd") is not None:
            total += float(usage["call_usd"])
    return total


def run_cross_document_audit(
    *,
    corpus_dir: Path,
    document_title: str,
    batches: list[dict[str, Any]],
    client: OpenAICrossAuditClient,
    ledger_path: Path,
    sources: dict[str, dict[str, Any]] | None = None,
    batch_kinds: set[str] | None = None,
    max_attempts: int = 2,
) -> dict[str, Any]:
    system_prompt, prefix_meta = single_document_system_prefix(corpus_dir, document_title)
    docs = load_corpus_document_texts(corpus_dir)
    doc_row = resolve_document_selection(docs, document_title=document_title)[0]
    document_text = doc_row["text"]
    prepared = prepare_inventory(sources) if sources is not None else None
    cache_key = f"xaudit-{prefix_meta['system_prompt_sha256'][:24]}"

    done: dict[tuple[str, str], dict[str, Any]] = {}
    for row in read_rows(ledger_path):
        if row.get("status") == "success" and row.get("batch_id") and row.get("prompt_sha256"):
            done[(str(row["batch_id"]), str(row["prompt_sha256"]))] = row

    selected_batches = [
        b for b in batches
        if not batch_kinds or b.get("batch_kind") in batch_kinds
    ]

    all_findings: list[dict[str, Any]] = []
    batch_summaries: list[dict[str, Any]] = []
    halted_budget = False

    for batch in selected_batches:
        items_json = json.dumps(batch["items"], ensure_ascii=False, indent=2)
        user_prompt = CROSS_AUDIT_DOCUMENT_PROMPT.format(
            document_title=document_title,
            batch_kind=batch["batch_kind"],
            items_json=items_json,
        )
        p_sha = sha256_text(f"{client.model}:{user_prompt}")
        cached = done.get((batch["batch_id"], p_sha))
        if cached:
            verified = cached.get("findings") or []
            all_findings.extend(verified)
            batch_summaries.append({
                "batch_id": batch["batch_id"],
                "batch_kind": batch["batch_kind"],
                "item_count": len(batch["items"]),
                "findings_count": len(verified),
                "verified_findings_count": sum(1 for f in verified if f.get("quote_verified") and f.get("script_clean", True)),
                "reused": True,
                "usage": cached.get("usage"),
            })
            continue

        valid_ids = {str(it["node_id"]) for it in batch["items"]}
        orig_text_by_id = {
            str(it["node_id"]): str(it.get("text") or "")
            for it in batch["items"]
        }
        messages = [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ]
        append(ledger_path, {
            "batch_id": batch["batch_id"],
            "batch_kind": batch["batch_kind"],
            "model": client.model,
            "prompt_sha256": p_sha,
            "status": "dispatched",
            "item_count": len(batch["items"]),
        })

        verified = None
        last_error = None
        last_usage = None
        for attempt in range(1, max_attempts + 1):
            try:
                res = client.complete(messages, prompt_cache_key=cache_key)
                last_usage = res.get("usage")
                if res.get("finish_reason") == "length" and not str(res.get("content") or "").strip():
                    last_error = "completion exhausted max_completion_tokens on reasoning with empty content (skipping retry to save budget)"
                    append(ledger_path, {
                        "batch_id": batch["batch_id"],
                        "batch_kind": batch["batch_kind"],
                        "model": client.model,
                        "prompt_sha256": p_sha,
                        "status": "failed",
                        "attempt": attempt,
                        "error": last_error,
                        "usage": last_usage,
                    })
                    break
                parsed = parse_audit_response(res["content"], valid_node_ids=valid_ids)
                for row in parsed:
                    nid = str(row.get("node_id") or "")
                    if row.get("action") == "rewrite" and ":relationship:" not in nid and ":alias:" not in nid:
                        orig_t = orig_text_by_id.get(nid, "")
                        corr_t = str(row.get("corrected_text") or "")
                        if len(orig_t) >= 120 and len(corr_t) < int(0.55 * len(orig_t)):
                            row["truncated_rewrite"] = True
                            if attempt < max_attempts:
                                raise IncompleteWindow(
                                    f"truncated corrected_text for {nid} ({len(corr_t)} vs {len(orig_t)} chars); "
                                    "must return COMPLETE text preserving untouched sentences"
                                )
                verified = verify_finding_quotes(
                    parsed,
                    document_title=document_title,
                    document_text=document_text,
                    prepared_sources=prepared,
                )
                append(ledger_path, {
                    "batch_id": batch["batch_id"],
                    "batch_kind": batch["batch_kind"],
                    "model": client.model,
                    "prompt_sha256": p_sha,
                    "status": "success",
                    "attempt": attempt,
                    "item_count": len(batch["items"]),
                    "findings": verified,
                    "usage": last_usage,
                })
                break
            except BudgetExceeded as exc:
                last_error = str(exc)
                halted_budget = True
                append(ledger_path, {
                    "batch_id": batch["batch_id"],
                    "batch_kind": batch["batch_kind"],
                    "model": client.model,
                    "prompt_sha256": p_sha,
                    "status": "budget_halted",
                    "error": last_error,
                })
                break
            except (IncompleteWindow, ValueError, KeyError, TypeError, RuntimeError) as exc:
                last_error = str(exc)
                append(ledger_path, {
                    "batch_id": batch["batch_id"],
                    "batch_kind": batch["batch_kind"],
                    "model": client.model,
                    "prompt_sha256": p_sha,
                    "status": "failed",
                    "attempt": attempt,
                    "error": last_error,
                    "usage": last_usage,
                })
        if halted_budget:
            break
        if verified is None:
            raise IncompleteWindow(f"cross-audit batch {batch['batch_id']} failed: {last_error}")
        all_findings.extend(verified)
        batch_summaries.append({
            "batch_id": batch["batch_id"],
            "batch_kind": batch["batch_kind"],
            "item_count": len(batch["items"]),
            "findings_count": len(verified),
            "verified_findings_count": sum(1 for f in verified if f.get("quote_verified") and f.get("script_clean", True)),
            "reused": False,
            "usage": last_usage,
        })

    return {
        "mode": "document",
        "model": client.model,
        "document_title": document_title,
        "system_prompt_sha256": prefix_meta["system_prompt_sha256"],
        "halted_budget": halted_budget,
        "total_usd": round(_ledger_spent_usd(ledger_path), 6),
        "batches": batch_summaries,
        "total_items_audited": sum(b["item_count"] for b in batch_summaries),
        "total_findings": len(all_findings),
        "verified_findings": sum(1 for f in all_findings if f.get("quote_verified") and f.get("script_clean", True)),
        "findings": all_findings,
    }


def build_corpus_arc_items(hierarchy: dict[str, Any]) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    if isinstance(hierarchy.get("corpus_main_plotline"), dict) and hierarchy["corpus_main_plotline"].get("summary"):
        items.append({
            "node_id": "corpus:main",
            "kind": "corpus_main_plotline",
            "title": hierarchy["corpus_main_plotline"].get("title") or "",
            "text": hierarchy["corpus_main_plotline"]["summary"],
        })
    for idx, sp in enumerate(hierarchy.get("corpus_subplots") or []):
        if isinstance(sp, dict) and sp.get("summary"):
            items.append({
                "node_id": f"corpus:subplot:{idx}",
                "kind": "corpus_subplot",
                "title": sp.get("title") or "",
                "text": sp["summary"],
            })
    for idx, rev in enumerate(hierarchy.get("corpus_reversals") or []):
        if not isinstance(rev, dict):
            continue
        if rev.get("premise"):
            items.append({
                "node_id": f"corpus:reversal:{idx}:premise",
                "kind": "corpus_reversal_premise",
                "epistemic_note": f"initial_premise held_by={rev.get('held_by') or ''}",
                "title": rev.get("title") or "",
                "text": rev["premise"],
            })
        if rev.get("reality"):
            items.append({
                "node_id": f"corpus:reversal:{idx}:resolution",
                "kind": "corpus_reversal_reality",
                "title": rev.get("title") or "",
                "text": rev["reality"],
            })
    return items


def run_cross_corpus_arcs_audit(
    *,
    corpus_dir: Path,
    hierarchy: dict[str, Any],
    sources: dict[str, dict[str, Any]],
    client: OpenAICrossAuditClient,
    ledger_path: Path,
    passages_per_item: int = 8,
    max_attempts: int = 2,
) -> dict[str, Any]:
    items = build_corpus_arc_items(hierarchy)
    if not items:
        return {
            "mode": "corpus-arcs",
            "model": client.model,
            "total_usd": round(_ledger_spent_usd(ledger_path), 6),
            "total_items_audited": 0,
            "total_findings": 0,
            "verified_findings": 0,
            "findings": [],
        }

    evidence_index = DocumentEvidenceIndex(sources)
    ordered_passages: list[dict[str, Any]] = []
    seen_pids: set[str] = set()
    for it in items:
        query = f"{it.get('title') or ''} {it.get('text') or ''}".strip()
        hits = evidence_index.retrieve(
            query,
            document=None,
            exclude_ids=seen_pids,
            top_k=passages_per_item,
            intro_limit=2,
        )
        for row in hits:
            pid = str(row.get("id") or "")
            if pid and pid not in seen_pids and pid in sources:
                seen_pids.add(pid)
                ordered_passages.append(sources[pid])

    doc_summaries = []
    for doc in hierarchy.get("documents") or []:
        if not isinstance(doc, dict):
            continue
        doc_summaries.append({
            "title": doc.get("title") or "",
            "summary": doc.get("summary") or "",
            "main_plotline": (doc.get("main_plotline") or {}).get("summary") if isinstance(doc.get("main_plotline"), dict) else "",
            "subplots": [sp.get("summary") or "" for sp in (doc.get("subplots") or []) if isinstance(sp, dict)],
            "reversals": [
                {"title": r.get("title") or "", "premise": r.get("premise") or "", "reality": r.get("reality") or ""}
                for r in (doc.get("reversals") or []) if isinstance(r, dict)
            ],
        })

    passages_text = format_passage_window(ordered_passages)
    user_prompt = CROSS_AUDIT_CORPUS_PROMPT.format(
        doc_summaries_json=json.dumps(doc_summaries, ensure_ascii=False, indent=2),
        passages_text=passages_text,
        items_json=json.dumps(items, ensure_ascii=False, indent=2),
    )
    p_sha = sha256_text(f"{client.model}:corpus-arcs:{user_prompt}")

    cached = None
    for row in read_rows(ledger_path):
        if row.get("status") == "success" and row.get("batch_id") == "corpus-arcs" and row.get("prompt_sha256") == p_sha:
            cached = row

    docs = load_corpus_document_texts(corpus_dir)
    all_corpus_text = "\n\n".join(str(d.get("text") or "") for d in docs)
    prepared = prepare_inventory(sources)

    if cached:
        verified = cached.get("findings") or []
    else:
        valid_ids = {str(it["node_id"]) for it in items}
        messages = [
            {
                "role": "system",
                "content": "You audit corpus-level narrative syntheses strictly against provided source passages and verified document summaries. Return valid JSON only.",
            },
            {"role": "user", "content": user_prompt},
        ]
        verified = None
        last_error = None
        last_usage = None
        for attempt in range(1, max_attempts + 1):
            try:
                res = client.complete(messages)
                last_usage = res.get("usage")
                parsed = parse_audit_response(res["content"], valid_node_ids=valid_ids)
                verified = []
                for row in parsed:
                    out = dict(row)
                    q = str(out.get("disproving_quote") or "").strip()
                    quote_ok = False
                    matched_pid = None
                    if q:
                        g = ground_quote(q, prepared, document=None)
                        if g.get("status") == "matched":
                            quote_ok = True
                            span = g.get("span") if isinstance(g.get("span"), dict) else None
                            matched_pid = span.get("passage_id") if span else None
                    if not quote_ok and q:
                        norm_doc = " ".join(all_corpus_text.split()).casefold()
                        norm_q = " ".join(q.split()).casefold()
                        if len(norm_q) >= 15 and norm_q in norm_doc:
                            quote_ok = True
                    out["quote_verified"] = bool(quote_ok)
                    out["disproving_passage_id"] = matched_pid
                    try:
                        assert_no_stray_scripts([out.get("corrected_text") or ""], all_corpus_text, field=out["node_id"])
                        out["script_clean"] = True
                    except IncompleteWindow as exc:
                        out["script_clean"] = False
                        out["script_error"] = str(exc)
                    verified.append(out)
                append(ledger_path, {
                    "batch_id": "corpus-arcs",
                    "batch_kind": "corpus_arcs",
                    "model": client.model,
                    "prompt_sha256": p_sha,
                    "status": "success",
                    "attempt": attempt,
                    "item_count": len(items),
                    "findings": verified,
                    "usage": last_usage,
                })
                break
            except (IncompleteWindow, ValueError, KeyError, TypeError, RuntimeError) as exc:
                last_error = str(exc)
                append(ledger_path, {
                    "batch_id": "corpus-arcs",
                    "batch_kind": "corpus_arcs",
                    "model": client.model,
                    "prompt_sha256": p_sha,
                    "status": "failed",
                    "attempt": attempt,
                    "error": last_error,
                    "usage": last_usage,
                })
        if verified is None:
            raise IncompleteWindow(f"corpus-arcs cross-audit failed: {last_error}")

    return {
        "mode": "corpus-arcs",
        "model": client.model,
        "total_usd": round(_ledger_spent_usd(ledger_path), 6),
        "total_items_audited": len(items),
        "total_findings": len(verified),
        "verified_findings": sum(1 for f in verified if f.get("quote_verified") and f.get("script_clean", True)),
        "findings": verified,
    }


def _map_batch_kinds(raw: str | None) -> set[str] | None:
    if not raw:
        return None
    aliases = {
        "macro": "macro_summaries",
        "macro_summaries": "macro_summaries",
        "chapters": "chapters_and_scenes",
        "scenes": "chapters_and_scenes",
        "chapters_and_scenes": "chapters_and_scenes",
        "timeline": "timeline_events",
        "events": "timeline_events",
        "timeline_events": "timeline_events",
        "cards": "entity_cards",
        "entity_cards": "entity_cards",
    }
    out = set()
    for part in raw.split(","):
        p = part.strip().casefold()
        if not p:
            continue
        if p not in aliases:
            raise ValueError(f"unknown batch kind: {p}")
        out.add(aliases[p])
    return out or None


def cli(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Cost-capped cross-model OpenAI fact auditor (audit-first).")
    parser.add_argument("--mode", choices=("document", "corpus-arcs", "apply-report"), required=True)
    parser.add_argument("--corpus-dir", type=Path)
    parser.add_argument("--document-index", type=int)
    parser.add_argument("--document", type=str)
    parser.add_argument("--passages", type=Path)
    parser.add_argument("--hierarchy", type=Path)
    parser.add_argument("--timeline", type=Path)
    parser.add_argument("--cards", type=Path)
    parser.add_argument("--ledger-dir", type=Path)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--model", default=DEFAULT_CROSS_MODEL)
    parser.add_argument("--base-url", default=DEFAULT_OPENAI_BASE_URL)
    parser.add_argument("--env-file", type=Path, default=Path(".env"))
    parser.add_argument("--max-usd", type=float, default=DEFAULT_MAX_USD)
    parser.add_argument("--reasoning-effort", default=DEFAULT_REASONING_EFFORT)
    parser.add_argument("--max-completion-tokens", type=int, default=DEFAULT_MAX_COMPLETION_TOKENS)
    parser.add_argument("--batch-kinds", type=str, help="Comma-separated: macro,chapters,timeline,cards")
    parser.add_argument("--chapter-batch-size", type=int, default=8)
    parser.add_argument("--card-batch-size", type=int, default=8)
    parser.add_argument("--report", type=Path, help="Existing cross-audit-report.json for --mode apply-report")
    parser.add_argument("--exclude-nodes", type=str, default="", help="Comma-separated node_ids to exclude when applying")
    parser.add_argument("--allow-unverified-nodes", type=str, default="", help="Comma-separated human-audited node_ids allowed without verbatim quote match")
    parser.add_argument("--confirm-api", action="store_true", help="Required for live OpenAI API calls")
    args = parser.parse_args(argv)

    args.output_dir.mkdir(parents=True, exist_ok=True)
    hierarchy = json.loads(args.hierarchy.read_text(encoding="utf-8")) if args.hierarchy else None
    timeline = json.loads(args.timeline.read_text(encoding="utf-8")) if args.timeline else None
    cards = json.loads(args.cards.read_text(encoding="utf-8")) if args.cards else None

    if args.mode == "apply-report":
        if not args.report or not args.report.exists():
            parser.error("--mode apply-report requires an existing --report JSON path")
        report = json.loads(args.report.read_text(encoding="utf-8"))
        exclude = {s.strip() for s in args.exclude_nodes.split(",") if s.strip()}
        allow_unv = {s.strip() for s in args.allow_unverified_nodes.split(",") if s.strip()}
        selected_findings = []
        for f in report.get("findings") or []:
            nid = str(f.get("node_id") or "")
            if nid in exclude:
                continue
            row = dict(f)
            if row.get("truncated_rewrite") and nid not in allow_unv:
                continue
            if nid in allow_unv:
                row["quote_verified"] = True
            selected_findings.append(row)
        applied = apply_audit_findings(
            findings=selected_findings,
            hierarchy=hierarchy,
            timeline=timeline,
            cards_payload=cards,
            require_quote_verified=True,
        )
        if applied["hierarchy"] is not None:
            write_json(args.output_dir / "hierarchy-repaired.json", applied["hierarchy"])
            records = extract_scene_records(applied["hierarchy"])
            (args.output_dir / "scenes-repaired.jsonl").write_text(
                "".join(canonical_json(r) + "\n" for r in records),
                encoding="utf-8",
            )
        if applied["timeline"] is not None:
            write_json(args.output_dir / "timeline-repaired.json", applied["timeline"])
        if applied["cards"] is not None:
            write_json(args.output_dir / "cards-repaired.json", applied["cards"])
        write_json(args.output_dir / "applied-changes.json", {
            "report": str(args.report),
            "excluded_nodes": sorted(exclude),
            "applied_count": applied["applied_count"],
            "skipped_count": applied["skipped_count"],
            "applied": applied["applied"],
            "skipped": applied["skipped"],
        })
        print(json.dumps({
            "mode": "apply-report",
            "applied_count": applied["applied_count"],
            "skipped_count": applied["skipped_count"],
        }))
        return 0

    if not args.confirm_api:
        parser.error("live OpenAI cross-audit requires --confirm-api")
    if not args.corpus_dir or not args.passages or not args.ledger_dir:
        parser.error("--corpus-dir, --passages, and --ledger-dir are required")

    args.ledger_dir.mkdir(parents=True, exist_ok=True)
    ledger_path = args.ledger_dir / CROSS_LEDGER_NAME
    prior_usd = _ledger_spent_usd(ledger_path)
    api_key = load_openai_api_key(env_file=args.env_file)
    client = OpenAICrossAuditClient(
        api_key=api_key,
        model=args.model,
        base_url=args.base_url,
        max_usd=args.max_usd,
        initial_spent_usd=prior_usd,
        reasoning_effort=args.reasoning_effort,
        max_completion_tokens=args.max_completion_tokens,
    )
    inventory = load_passages_file(args.passages)

    if args.mode == "document":
        if not args.document and args.document_index is None:
            parser.error("--mode document requires --document or --document-index")
        if not hierarchy and not timeline and not cards:
            parser.error("provide at least one of --hierarchy, --timeline, or --cards")
        docs = load_corpus_document_texts(args.corpus_dir)
        selected_doc = resolve_document_selection(docs, document_title=args.document, document_index=args.document_index)[0]
        document_title = selected_doc["title"]
        batches = build_document_audit_batches(
            document_title=document_title,
            hierarchy=hierarchy,
            timeline=timeline,
            cards_payload=cards,
            chapter_batch_size=args.chapter_batch_size,
            card_batch_size=args.card_batch_size,
            include_aliases=True,
        )
        report = run_cross_document_audit(
            corpus_dir=args.corpus_dir,
            document_title=document_title,
            batches=batches,
            client=client,
            ledger_path=ledger_path,
            sources=inventory["sources"],
            batch_kinds=_map_batch_kinds(args.batch_kinds),
        )
        review_title = document_title
    else:
        if hierarchy is None:
            parser.error("--mode corpus-arcs requires --hierarchy")
        report = run_cross_corpus_arcs_audit(
            corpus_dir=args.corpus_dir,
            hierarchy=hierarchy,
            sources=inventory["sources"],
            client=client,
            ledger_path=ledger_path,
        )
        review_title = "Corpus-Level Arcs"

    write_json(args.output_dir / CROSS_REPORT_NAME, report)
    diffs = build_proposed_diffs(
        report["findings"],
        hierarchy=hierarchy,
        timeline=timeline,
        cards_payload=cards,
    )
    write_json(args.output_dir / "proposed-diffs.json", diffs)
    (args.output_dir / "proposed-diffs.md").write_text(
        format_review_markdown(
            title=review_title,
            model=args.model,
            spent_usd=float(report.get("total_usd") or 0.0),
            diffs=diffs,
        ),
        encoding="utf-8",
    )
    print(json.dumps({
        "mode": args.mode,
        "model": args.model,
        "total_items_audited": report["total_items_audited"],
        "total_findings": report["total_findings"],
        "verified_findings": report["verified_findings"],
        "total_usd": report["total_usd"],
        "halted_budget": report.get("halted_budget", False),
    }))
    return 0


if __name__ == "__main__":
    raise SystemExit(cli())
