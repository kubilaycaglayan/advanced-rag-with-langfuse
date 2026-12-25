"""Corpus-agnostic full-document warm-KV adversarial fact auditor and surgical repairer."""
from __future__ import annotations

import argparse
import copy
import json
from pathlib import Path
from typing import Any

from app.entity_cards.build import append, read_rows
from app.entity_cards.teacher_extract import (
    DEFAULT_LLAMA_SERVER_URL,
    DEFAULT_TEACHER_MODEL,
    LlamaServerClient,
    _accepts_kwarg,
    extract_json_text,
    load_corpus_document_texts,
    message_content,
    message_reasoning_content,
    resolve_document_selection,
    sha256_text,
    single_document_system_prefix,
    teacher_messages,
    write_json,
)
from app.entity_cards.teacher_ground import (
    _document_title,
    _norm_title,
    ground_quote,
    load_passages_file,
    prepare_inventory,
)
from app.entity_cards.validation import IncompleteWindow, parse_response
from app.identity import canonical_json
from app.indexing.teacher_repair import _locate_hierarchy_target, extract_scene_records
from app.indexing.teacher_timeline import assert_no_stray_scripts

AUDIT_LEDGER_NAME = "fullbook-audit.jsonl"
AUDIT_REPORT_NAME = "fullbook-audit-report.json"
DEFAULT_CHAPTER_BATCH = 8
DEFAULT_CARD_BATCH = 8
DEFAULT_MAX_TOKENS = 16384
DEFAULT_TEMPERATURE = 0.2

ERROR_CLASSES = (
    "simile_literalization",
    "kinship_or_role",
    "gender_or_pronoun",
    "agency_or_direction",
    "borrowed_identity",
    "numeric_or_date",
    "self_loop_or_misnaming",
    "factual_contradiction",
)

FULLBOOK_AUDIT_USER_PROMPT = """You are an adversarial fact-checker with the complete target document in your system context.
Inspect EVERY item in the JSON list below against the full text of the target document and report ONLY genuinely false, inverted, misattributed, or text-contradicted factual errors.

Return valid JSON matching this schema and nothing else:
{{
  "findings": [
    {{
      "node_id": "exact node_id copied from the input list",
      "error_class": "simile_literalization|kinship_or_role|gender_or_pronoun|agency_or_direction|borrowed_identity|numeric_or_date|self_loop_or_misnaming|factual_contradiction",
      "wrong_excerpt": "exact erroneous phrase from the input item",
      "explanation": "concise explanation of why the document contradicts it",
      "disproving_quote": "exact 5-60 word verbatim quote copied word-for-word from the target document proving the true fact",
      "action": "rewrite|drop",
      "corrected_text": "complete corrected text for the field (for summaries, plotlines, subplots, reversals, events, or claims; empty string if drop or relationship)",
      "corrected_target": "corrected target entity name (for relationships only; must differ from card owner; empty string if drop or non-relationship)",
      "corrected_relation": "corrected short relation label (for relationships only; empty string if drop or non-relationship)",
      "corrected_qualification": "corrected brief qualification (for relationships only; empty string if drop or none)"
    }}
  ]
}}

Rules:
- If EVERY item in the batch is factually accurate, return {{"findings": []}}.
- Do NOT flag harmless stylistic compression, valid aliases/nicknames for the same entity, minor wording preferences, or statements that are chronologically true at the point described.
- Hunt aggressively for ALL genuine factual errors across these classes:
  1. simile_literalization: text uses a simile or comparison ("could have been X", "like X", "almost identical to X") while the item asserts literal X.
  2. kinship_or_role: wrong family, biological, legal, or professional relation; transposed possessive ("A's relative" attributed to B); flattened multi-step kinship (e.g. sibling's grandchild called grandchild).
  3. gender_or_pronoun: wrong gender, wrong pronoun referent, or duplicated/garbled character naming.
  4. agency_or_direction: swapped subject/object (who acted vs who was affected), calling suicide murder (or vice versa), or attributing actor A's deed to actor B.
  5. borrowed_identity: entity A acts under entity B's borrowed name, documents, or disguise, but the item attributes the action literally to entity B.
  6. numeric_or_date: specific number, age, date, count, or time unit (e.g. weeks vs years) that directly conflicts with the document.
  7. self_loop_or_misnaming: relationship where target equals card owner (self-loop) or wrong first/last name for a character/entity.
  8. factual_contradiction: any other concrete event, location, outcome, or attribution directly contradicted by the document.
- Respect epistemic framing: if an item is a reversal PREMISE or marked false_premise_disproven / alleged_unverified, check that the document establishes that belief/assumption existed—do NOT flag a premise just because it was later disproven!
- For EVERY finding, copy disproving_quote verbatim word-for-word from inside === DOCUMENT: {document_title} === ... === END DOCUMENT: {document_title} ===.
- Use "action": "drop" ONLY for entity claims, entity relationships, or timeline events that belong to the wrong entity or are fabricated with no faithful in-slot fix. NEVER use "action": "drop" for summaries, plotlines, subplots, reversals, chapters, or scenes—always rewrite those cleanly preserving all already-accurate facts.
- When rewriting a summary/event/claim, fix ONLY the erroneous parts while preserving all accurate facts and keeping concise length.
- Keep all text corpus-agnostic in style and in the same script/language as the document.

Target document: {document_title}
Batch type: {batch_kind}
Items to audit (JSON):
{items_json}
"""


def _chunked(items: list[Any], size: int) -> list[list[Any]]:
    step = max(1, int(size))
    return [items[i:i + step] for i in range(0, len(items), step)]


def build_document_audit_batches(
    *,
    document_title: str,
    hierarchy: dict[str, Any] | None = None,
    timeline: dict[str, Any] | list[Any] | None = None,
    cards_payload: dict[str, Any] | list[Any] | None = None,
    chapter_batch_size: int = DEFAULT_CHAPTER_BATCH,
    card_batch_size: int = DEFAULT_CARD_BATCH,
    include_aliases: bool = False,
) -> list[dict[str, Any]]:
    """Build batched audit payloads scoped strictly to one target document."""
    target_norm = _norm_title(document_title)
    batches: list[dict[str, Any]] = []

    if isinstance(hierarchy, dict):
        for doc in hierarchy.get("documents") or []:
            if not isinstance(doc, dict):
                continue
            if _norm_title(doc.get("title")) != target_norm:
                continue
            doc_id = str(doc.get("id") or doc.get("title") or "document")
            macro_items: list[dict[str, Any]] = []
            if doc.get("summary"):
                macro_items.append({
                    "node_id": f"document:{doc_id}",
                    "kind": "document_summary",
                    "text": doc["summary"],
                })
            if isinstance(doc.get("main_plotline"), dict) and doc["main_plotline"].get("summary"):
                macro_items.append({
                    "node_id": f"document:{doc_id}:main",
                    "kind": "main_plotline",
                    "title": doc["main_plotline"].get("title") or "",
                    "text": doc["main_plotline"]["summary"],
                })
            for idx, sp in enumerate(doc.get("subplots") or []):
                if isinstance(sp, dict) and sp.get("summary"):
                    macro_items.append({
                        "node_id": f"document:{doc_id}:subplot:{idx}",
                        "kind": "subplot",
                        "title": sp.get("title") or "",
                        "text": sp["summary"],
                    })
            for idx, rev in enumerate(doc.get("reversals") or []):
                if not isinstance(rev, dict):
                    continue
                if rev.get("premise"):
                    macro_items.append({
                        "node_id": f"document:{doc_id}:reversal:{idx}:premise",
                        "kind": "reversal_premise",
                        "epistemic_note": f"initial_premise held_by={rev.get('held_by') or ''}",
                        "title": rev.get("title") or "",
                        "text": rev["premise"],
                    })
                if rev.get("reality"):
                    macro_items.append({
                        "node_id": f"document:{doc_id}:reversal:{idx}:resolution",
                        "kind": "reversal_reality",
                        "title": rev.get("title") or "",
                        "text": rev["reality"],
                    })
            if macro_items:
                batches.append({
                    "batch_id": f"macro:{doc_id}",
                    "batch_kind": "macro_summaries",
                    "items": macro_items,
                })

            chapters = [c for c in (doc.get("chapters") or []) if isinstance(c, dict)]
            for b_idx, ch_group in enumerate(_chunked(chapters, chapter_batch_size)):
                ch_items: list[dict[str, Any]] = []
                for ch in ch_group:
                    ch_id = str(ch.get("id") or ch.get("title") or "chapter")
                    if ch.get("summary"):
                        ch_items.append({
                            "node_id": f"chapter:{ch_id}",
                            "kind": "chapter_summary",
                            "chapter": ch.get("title") or "",
                            "text": ch["summary"],
                        })
                    for sc in ch.get("scenes") or []:
                        if isinstance(sc, dict) and sc.get("summary"):
                            sc_id = str(sc.get("id") or sc.get("title") or "scene")
                            ch_items.append({
                                "node_id": f"scene:{sc_id}",
                                "kind": "scene_summary",
                                "chapter": ch.get("title") or "",
                                "title": sc.get("title") or "",
                                "text": sc["summary"],
                            })
                if ch_items:
                    batches.append({
                        "batch_id": f"chapters:{doc_id}:{b_idx}",
                        "batch_kind": "chapters_and_scenes",
                        "items": ch_items,
                    })

    if timeline is not None:
        events = timeline if isinstance(timeline, list) else (timeline.get("events") or [] if isinstance(timeline, dict) else [])
        tl_items: list[dict[str, Any]] = []
        for idx, ev in enumerate(events):
            if not isinstance(ev, dict):
                continue
            if _norm_title(ev.get("document")) != target_norm:
                continue
            if ev.get("status") and ev.get("status") != "matched":
                continue
            if ev.get("fact"):
                tl_items.append({
                    "node_id": f"timeline:{idx}:{ev.get('order') or idx + 1}",
                    "kind": "timeline_event",
                    "order": ev.get("order") or idx + 1,
                    "chapter": ev.get("chapter") or "",
                    "people": ev.get("people") or [],
                    "text": ev["fact"],
                })
        if tl_items:
            batches.append({
                "batch_id": f"timeline:{target_norm}",
                "batch_kind": "timeline_events",
                "items": tl_items,
            })

    if cards_payload is not None:
        raw_cards = cards_payload.get("cards") if isinstance(cards_payload, dict) else cards_payload
        if isinstance(raw_cards, list):
            card_entries: list[list[dict[str, Any]]] = []
            for card_idx, card in enumerate(raw_cards):
                row = card.get("payload") if isinstance(card, dict) and isinstance(card.get("payload"), dict) else card
                if not isinstance(row, dict):
                    continue
                owner = str(row.get("canonical_name") or row.get("label") or f"card-{card_idx}").strip()
                ec = str(row.get("entity_class") or "").strip()
                one_card_items: list[dict[str, Any]] = []
                if include_aliases:
                    for a_idx, al in enumerate(row.get("aliases") or []):
                        if isinstance(al, dict):
                            al_doc = al.get("document")
                            if al_doc and _norm_title(al_doc) != target_norm:
                                continue
                            al_name = str(al.get("name") or "").strip()
                            al_ctx = str(al.get("context") or "").strip()
                        else:
                            al_name = str(al or "").strip()
                            al_ctx = ""
                        if al_name:
                            one_card_items.append({
                                "node_id": f"entity:{owner}:alias:{a_idx}",
                                "kind": "entity_alias",
                                "owner": owner,
                                "entity_class": ec,
                                "alias": al_name,
                                "context": al_ctx,
                                "text": f"{owner} is also known as {al_name}" + (f" ({al_ctx})" if al_ctx else ""),
                            })
                for c_idx, cl in enumerate(row.get("claims") or []):
                    if not isinstance(cl, dict):
                        continue
                    cl_doc = cl.get("document")
                    if cl_doc and _norm_title(cl_doc) != target_norm:
                        continue
                    fact = str(cl.get("fact") or "").strip()
                    if fact:
                        entry = {
                            "node_id": f"entity:{owner}:claim:{c_idx}",
                            "kind": "entity_claim",
                            "owner": owner,
                            "entity_class": ec,
                            "epistemic_status": cl.get("epistemic_status") or "verified_fact",
                            "text": fact,
                        }
                        if cl.get("held_by"):
                            entry["held_by"] = cl["held_by"]
                        one_card_items.append(entry)
                    res = str(cl.get("resolution") or "").strip()
                    if res:
                        one_card_items.append({
                            "node_id": f"entity:{owner}:claim:{c_idx}:resolution",
                            "kind": "entity_claim_resolution",
                            "owner": owner,
                            "entity_class": ec,
                            "text": res,
                        })
                for r_idx, rl in enumerate(row.get("relationships") or []):
                    if not isinstance(rl, dict):
                        continue
                    rl_doc = rl.get("document")
                    if rl_doc and _norm_title(rl_doc) != target_norm:
                        continue
                    tgt = str(rl.get("target") or rl.get("name") or "").strip()
                    rel = str(rl.get("relation") or "").strip()
                    qual = str(rl.get("qualification") or "").strip()
                    entry = {
                        "node_id": f"entity:{owner}:relationship:{r_idx}",
                        "kind": "entity_relationship",
                        "owner": owner,
                        "target": tgt,
                        "relation": rel,
                        "qualification": qual,
                    }
                    if owner and tgt and owner.casefold() == tgt.casefold():
                        entry["deterministic_flag"] = "SELF_LOOP: target equals owner — MUST fix target or drop"
                    one_card_items.append(entry)
                if one_card_items:
                    card_entries.append(one_card_items)
            for b_idx, group in enumerate(_chunked(card_entries, card_batch_size)):
                flat = [item for sub in group for item in sub]
                batches.append({
                    "batch_id": f"cards:{target_norm}:{b_idx}",
                    "batch_kind": "entity_cards",
                    "items": flat,
                })

    return batches


def parse_audit_response(content: str, *, valid_node_ids: set[str]) -> list[dict[str, Any]]:
    payload = parse_response(extract_json_text(content))
    if not isinstance(payload, dict) or not isinstance(payload.get("findings"), list):
        raise IncompleteWindow("audit response must be a JSON object with a findings list")
    cleaned: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    for raw in payload["findings"]:
        if not isinstance(raw, dict):
            continue
        node_id = str(raw.get("node_id") or "").strip()
        if not node_id or node_id not in valid_node_ids or node_id in seen_ids:
            continue
        action = str(raw.get("action") or "rewrite").strip().casefold()
        if action in {"keep", "none", "ok"}:
            continue
        if action not in {"rewrite", "drop"}:
            raise IncompleteWindow(f"invalid action for {node_id}: {action}")
        err_cls = str(raw.get("error_class") or "factual_contradiction").strip().casefold()
        if err_cls not in ERROR_CLASSES:
            err_cls = "factual_contradiction"
        explanation = str(raw.get("explanation") or "").strip()
        if not explanation:
            raise IncompleteWindow(f"missing explanation for {node_id}")
        disproving_quote = str(raw.get("disproving_quote") or "").strip()
        is_rel = ":relationship:" in node_id and node_id.startswith("entity:")
        is_macro = not node_id.startswith(("entity:", "timeline:"))
        corrected_text = str(raw.get("corrected_text") or "").strip()
        corrected_target = str(raw.get("corrected_target") or "").strip()
        corrected_relation = str(raw.get("corrected_relation") or "").strip()
        corrected_qual = str(raw.get("corrected_qualification") or "").strip()
        if action == "drop" and is_macro:
            if corrected_text:
                action = "rewrite"
            else:
                action = "flag_only"
        if action == "rewrite":
            if is_rel:
                if not any((corrected_relation, corrected_target, corrected_qual, corrected_text)):
                    raise IncompleteWindow(f"missing relationship correction for {node_id}")
            else:
                if not corrected_text:
                    raise IncompleteWindow(f"missing corrected_text for {node_id}")
        seen_ids.add(node_id)
        cleaned.append({
            "node_id": node_id,
            "error_class": err_cls,
            "wrong_excerpt": str(raw.get("wrong_excerpt") or "").strip(),
            "explanation": explanation,
            "disproving_quote": disproving_quote,
            "action": action,
            "corrected_text": corrected_text,
            "corrected_target": corrected_target,
            "corrected_relation": corrected_relation,
            "corrected_qualification": corrected_qual,
        })
    return cleaned


def verify_finding_quotes(
    findings: list[dict[str, Any]],
    *,
    document_title: str,
    document_text: str,
    prepared_sources: dict[str, dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    """Verify every finding's disproving_quote against the target document and guard stray scripts."""
    verified: list[dict[str, Any]] = []
    for row in findings:
        out = dict(row)
        quote = str(out.get("disproving_quote") or "").strip()
        matched_passage_id = None
        quote_ok = False
        if quote and prepared_sources is not None:
            g = ground_quote(quote, prepared_sources, document=document_title)
            if g.get("status") == "matched":
                quote_ok = True
                span = g.get("span") if isinstance(g.get("span"), dict) else None
                matched_passage_id = span.get("passage_id") if span else None
        if not quote_ok and quote:
            norm_doc = " ".join(document_text.split()).casefold()
            norm_q = " ".join(quote.split()).casefold()
            if len(norm_q) >= 15 and norm_q in norm_doc:
                quote_ok = True
        # Self-loop relationships are deterministically invalid even without a quote.
        if out.get("error_class") == "self_loop_or_misnaming" and ":relationship:" in out["node_id"]:
            quote_ok = quote_ok or True
        out["quote_verified"] = bool(quote_ok)
        out["disproving_passage_id"] = matched_passage_id
        # Reject stray scripts in proposed corrections.
        try:
            assert_no_stray_scripts(
                [
                    out.get("corrected_text") or "",
                    out.get("corrected_target") or "",
                    out.get("corrected_relation") or "",
                    out.get("corrected_qualification") or "",
                ],
                document_text,
                field=out["node_id"],
            )
            out["script_clean"] = True
        except IncompleteWindow as exc:
            out["script_clean"] = False
            out["script_error"] = str(exc)
        verified.append(out)
    return verified


def run_document_audit(
    *,
    corpus_dir: Path,
    document_title: str,
    batches: list[dict[str, Any]],
    client,
    ledger_path: Path,
    sources: dict[str, dict[str, Any]] | None = None,
    max_attempts: int = 3,
    think: Any = "low",
    temperature: float = DEFAULT_TEMPERATURE,
    top_p: float = 0.95,
    top_k: int = 20,
    repeat_penalty: float = 1.0,
    max_tokens: int = DEFAULT_MAX_TOKENS,
    id_slot: int = 0,
    stream: bool = True,
) -> dict[str, Any]:
    system_prompt, prefix_meta = single_document_system_prefix(corpus_dir, document_title)
    docs = load_corpus_document_texts(corpus_dir)
    doc_row = resolve_document_selection(docs, document_title=document_title)[0]
    document_text = doc_row["text"]
    prepared = prepare_inventory(sources) if sources is not None else None

    done: dict[tuple[str, str], dict[str, Any]] = {}
    for row in read_rows(ledger_path):
        if row.get("status") == "success" and row.get("batch_id") and row.get("prompt_sha256"):
            done[(str(row["batch_id"]), str(row["prompt_sha256"]))] = row

    all_findings: list[dict[str, Any]] = []
    batch_summaries: list[dict[str, Any]] = []
    for batch in batches:
        items_json = json.dumps(batch["items"], ensure_ascii=False, indent=2)
        user_prompt = FULLBOOK_AUDIT_USER_PROMPT.format(
            document_title=document_title,
            batch_kind=batch["batch_kind"],
            items_json=items_json,
        )
        p_sha = sha256_text(user_prompt)
        key = (batch["batch_id"], p_sha)
        cached = done.get(key)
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
            })
            continue

        valid_ids = {str(it["node_id"]) for it in batch["items"]}
        messages = teacher_messages(system_prompt, user_prompt)
        append(ledger_path, {
            "batch_id": batch["batch_id"],
            "batch_kind": batch["batch_kind"],
            "prompt_sha256": p_sha,
            "status": "dispatched",
            "item_count": len(batch["items"]),
        })
        last_error = None
        verified = None
        for attempt in range(1, max_attempts + 1):
            try:
                kwargs: dict[str, Any] = {}
                if _accepts_kwarg(client.complete, "think"):
                    kwargs["think"] = think
                if _accepts_kwarg(client.complete, "temperature"):
                    kwargs["temperature"] = temperature
                if _accepts_kwarg(client.complete, "top_p"):
                    kwargs["top_p"] = top_p
                if _accepts_kwarg(client.complete, "top_k"):
                    kwargs["top_k"] = top_k
                if _accepts_kwarg(client.complete, "repeat_penalty"):
                    kwargs["repeat_penalty"] = repeat_penalty
                if _accepts_kwarg(client.complete, "max_tokens"):
                    kwargs["max_tokens"] = max_tokens
                if _accepts_kwarg(client.complete, "id_slot"):
                    kwargs["id_slot"] = id_slot
                if _accepts_kwarg(client.complete, "stream"):
                    kwargs["stream"] = stream
                response = client.complete(messages, **kwargs)
                content = message_content(response)
                parsed = parse_audit_response(content, valid_node_ids=valid_ids)
                verified = verify_finding_quotes(
                    parsed,
                    document_title=document_title,
                    document_text=document_text,
                    prepared_sources=prepared,
                )
                append(ledger_path, {
                    "batch_id": batch["batch_id"],
                    "batch_kind": batch["batch_kind"],
                    "prompt_sha256": p_sha,
                    "status": "success",
                    "attempt": attempt,
                    "item_count": len(batch["items"]),
                    "findings": verified,
                    "has_reasoning": bool(message_reasoning_content(response)),
                })
                break
            except (IncompleteWindow, ValueError, KeyError, TypeError, Exception) as exc:
                last_error = str(exc)
                append(ledger_path, {
                    "batch_id": batch["batch_id"],
                    "batch_kind": batch["batch_kind"],
                    "prompt_sha256": p_sha,
                    "status": "failed",
                    "attempt": attempt,
                    "error": last_error,
                })
        if verified is None:
            raise IncompleteWindow(f"audit batch {batch['batch_id']} failed: {last_error}")
        all_findings.extend(verified)
        batch_summaries.append({
            "batch_id": batch["batch_id"],
            "batch_kind": batch["batch_kind"],
            "item_count": len(batch["items"]),
            "findings_count": len(verified),
            "verified_findings_count": sum(1 for f in verified if f.get("quote_verified") and f.get("script_clean", True)),
            "reused": False,
        })

    return {
        "document_title": document_title,
        "system_prompt_sha256": prefix_meta["system_prompt_sha256"],
        "batches": batch_summaries,
        "total_items_audited": sum(b["item_count"] for b in batch_summaries),
        "total_findings": len(all_findings),
        "verified_findings": sum(1 for f in all_findings if f.get("quote_verified") and f.get("script_clean", True)),
        "findings": all_findings,
    }


def apply_audit_findings(
    *,
    findings: list[dict[str, Any]],
    hierarchy: dict[str, Any] | None = None,
    timeline: dict[str, Any] | list[Any] | None = None,
    cards_payload: dict[str, Any] | list[Any] | None = None,
    require_quote_verified: bool = True,
) -> dict[str, Any]:
    """Apply verified findings cleanly across hierarchy, timeline, and/or cards."""
    h_out = copy.deepcopy(hierarchy) if hierarchy is not None else None
    t_out = copy.deepcopy(timeline) if timeline is not None else None
    c_out = copy.deepcopy(cards_payload) if cards_payload is not None else None

    applied: list[dict[str, Any]] = []
    skipped: list[dict[str, Any]] = []
    timeline_drops: list[int] = []
    card_drops: dict[tuple[str, str], list[int]] = {}

    by_owner: dict[str, dict[str, Any]] = {}
    if c_out is not None:
        raw_cards = c_out.get("cards") if isinstance(c_out, dict) else c_out
        if isinstance(raw_cards, list):
            for idx, card in enumerate(raw_cards):
                row = card.get("payload") if isinstance(card, dict) and isinstance(card.get("payload"), dict) else card
                if isinstance(row, dict):
                    owner = str(row.get("canonical_name") or row.get("label") or f"card-{idx}").strip()
                    by_owner[owner] = row

    for row in findings:
        node_id = str(row.get("node_id") or "")
        if not row.get("script_clean", True):
            skipped.append({"node_id": node_id, "reason": "failed_script_check"})
            continue
        is_existing_self_loop = False
        if node_id.startswith("entity:") and ":relationship:" in node_id and c_out is not None:
            body_chk = node_id[len("entity:"):]
            owner_chk, idx_chk = body_chk.rsplit(":relationship:", 1)
            owner_row_chk = by_owner.get(owner_chk)
            if owner_row_chk is not None:
                try:
                    rel_chk = (owner_row_chk.get("relationships") or [])[int(idx_chk)]
                    tgt_chk = str(rel_chk.get("target") or rel_chk.get("name") or "").strip()
                    if tgt_chk and owner_chk and tgt_chk.casefold() == owner_chk.casefold():
                        is_existing_self_loop = True
                except (ValueError, IndexError, AttributeError):
                    pass
        if require_quote_verified and not row.get("quote_verified", False) and not is_existing_self_loop:
            skipped.append({"node_id": node_id, "reason": "unverified_disproving_quote"})
            continue
        action = row.get("action") or "rewrite"
        if action == "flag_only":
            skipped.append({"node_id": node_id, "reason": "flag_only_requires_manual_review"})
            continue

        if node_id.startswith("timeline:") and t_out is not None:
            events = t_out if isinstance(t_out, list) else (t_out.get("events") or [])
            try:
                idx = int(node_id.split(":")[1])
            except (IndexError, ValueError):
                skipped.append({"node_id": node_id, "reason": "bad_timeline_id"})
                continue
            if not (0 <= idx < len(events)) or not isinstance(events[idx], dict):
                skipped.append({"node_id": node_id, "reason": "missing_timeline_event"})
                continue
            before = events[idx].get("fact") or ""
            if action == "drop":
                timeline_drops.append(idx)
                applied.append({"node_id": node_id, "action": "drop", "before": before, "after": "", "explanation": row.get("explanation")})
            else:
                events[idx]["fact"] = row["corrected_text"]
                applied.append({"node_id": node_id, "action": "rewrite", "before": before, "after": row["corrected_text"], "explanation": row.get("explanation")})
            continue

        if node_id.startswith("entity:") and c_out is not None:
            body = node_id[len("entity:"):]
            is_res = body.endswith(":resolution")
            if is_res:
                body = body[:-len(":resolution")]
            if ":claim:" in body:
                owner, idx_s = body.rsplit(":claim:", 1)
                kind = "claim"
            elif ":relationship:" in body:
                owner, idx_s = body.rsplit(":relationship:", 1)
                kind = "relationship"
            elif ":alias:" in body:
                owner, idx_s = body.rsplit(":alias:", 1)
                kind = "alias"
            else:
                skipped.append({"node_id": node_id, "reason": "bad_entity_id"})
                continue
            try:
                idx = int(idx_s)
            except ValueError:
                skipped.append({"node_id": node_id, "reason": "bad_entity_index"})
                continue
            owner_row = by_owner.get(owner)
            if owner_row is None:
                skipped.append({"node_id": node_id, "reason": "missing_owner_card"})
                continue
            if kind == "alias":
                aliases = owner_row.get("aliases") or []
                if not (0 <= idx < len(aliases)):
                    skipped.append({"node_id": node_id, "reason": "missing_alias"})
                    continue
                cur_al = aliases[idx]
                before = cur_al.get("name") if isinstance(cur_al, dict) else str(cur_al)
                if action == "drop":
                    card_drops.setdefault((owner, "aliases"), []).append(idx)
                    applied.append({"node_id": node_id, "action": "drop", "before": before, "after": "", "explanation": row.get("explanation")})
                else:
                    if isinstance(cur_al, dict):
                        cur_al["name"] = row["corrected_text"]
                    else:
                        aliases[idx] = row["corrected_text"]
                    applied.append({"node_id": node_id, "action": "rewrite", "before": before, "after": row["corrected_text"], "explanation": row.get("explanation")})
                continue
            if kind == "claim":
                claims = owner_row.get("claims") or []
                if not (0 <= idx < len(claims)) or not isinstance(claims[idx], dict):
                    skipped.append({"node_id": node_id, "reason": "missing_claim"})
                    continue
                field = "resolution" if is_res else "fact"
                before = claims[idx].get(field) or ""
                if action == "drop" and not is_res:
                    card_drops.setdefault((owner, "claims"), []).append(idx)
                    applied.append({"node_id": node_id, "action": "drop", "before": before, "after": "", "explanation": row.get("explanation")})
                else:
                    claims[idx][field] = row["corrected_text"]
                    applied.append({"node_id": node_id, "action": "rewrite", "before": before, "after": row["corrected_text"], "explanation": row.get("explanation")})
            else:
                rels = owner_row.get("relationships") or []
                if not (0 <= idx < len(rels)) or not isinstance(rels[idx], dict):
                    skipped.append({"node_id": node_id, "reason": "missing_relationship"})
                    continue
                before = {
                    "target": rels[idx].get("target") or "",
                    "relation": rels[idx].get("relation") or "",
                    "qualification": rels[idx].get("qualification") or "",
                }
                if action == "drop":
                    card_drops.setdefault((owner, "relationships"), []).append(idx)
                    applied.append({"node_id": node_id, "action": "drop", "before": before, "after": None, "explanation": row.get("explanation")})
                else:
                    new_tgt = str(row.get("corrected_target") or "").strip() or before["target"]
                    new_rel = str(row.get("corrected_relation") or "").strip()
                    new_qual = str(row.get("corrected_qualification") or "").strip()
                    corr_text = str(row.get("corrected_text") or "").strip()
                    if not new_rel and not new_qual and corr_text:
                        wrong_ex = str(row.get("wrong_excerpt") or "").strip().casefold()
                        if (
                            wrong_ex
                            and wrong_ex in before["relation"].casefold()
                            and wrong_ex not in before["qualification"].casefold()
                        ):
                            new_rel = corr_text
                        else:
                            new_qual = corr_text
                    final_rel = new_rel or before["relation"]
                    final_qual = new_qual or before["qualification"]
                    if new_tgt.casefold() == owner.casefold():
                        card_drops.setdefault((owner, "relationships"), []).append(idx)
                        applied.append({"node_id": node_id, "action": "drop", "before": before, "after": None, "explanation": "Dropped self-loop with unchanged target"})
                    else:
                        rels[idx]["target"] = new_tgt
                        rels[idx]["relation"] = final_rel
                        if "qualification" in rels[idx] or final_qual:
                            rels[idx]["qualification"] = final_qual
                        applied.append({
                            "node_id": node_id,
                            "action": "rewrite",
                            "before": before,
                            "after": {
                                "target": rels[idx]["target"],
                                "relation": rels[idx]["relation"],
                                "qualification": rels[idx].get("qualification") or "",
                            },
                            "explanation": row.get("explanation"),
                        })
            continue

        if h_out is not None:
            located = _locate_hierarchy_target(h_out, node_id)
            if located is None:
                skipped.append({"node_id": node_id, "reason": "missing_hierarchy_node"})
                continue
            target_dict, field_name, _doc = located
            before = target_dict.get(field_name) or ""
            target_dict[field_name] = row["corrected_text"]
            applied.append({"node_id": node_id, "action": "rewrite", "before": before, "after": row["corrected_text"], "explanation": row.get("explanation")})

    if t_out is not None and timeline_drops:
        events = t_out if isinstance(t_out, list) else (t_out.get("events") or [])
        for idx in sorted(set(timeline_drops), reverse=True):
            if 0 <= idx < len(events):
                events.pop(idx)

    for (owner, list_key), indices in card_drops.items():
        lst = by_owner[owner].get(list_key)
        if isinstance(lst, list):
            for idx in sorted(set(indices), reverse=True):
                if 0 <= idx < len(lst):
                    lst.pop(idx)

    return {
        "hierarchy": h_out,
        "timeline": t_out,
        "cards": c_out,
        "applied_count": len(applied),
        "skipped_count": len(skipped),
        "applied": applied,
        "skipped": skipped,
    }


def cli(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Full-document warm-KV adversarial fact auditor and surgical repairer.")
    parser.add_argument("--corpus-dir", type=Path, required=True)
    parser.add_argument("--document-index", type=int)
    parser.add_argument("--document", type=str)
    parser.add_argument("--passages", type=Path, required=True)
    parser.add_argument("--hierarchy", type=Path)
    parser.add_argument("--timeline", type=Path)
    parser.add_argument("--cards", type=Path)
    parser.add_argument("--ledger-dir", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--llama-server-url", default=DEFAULT_LLAMA_SERVER_URL)
    parser.add_argument("--model", default=DEFAULT_TEACHER_MODEL)
    parser.add_argument("--think", default="low")
    parser.add_argument("--temperature", type=float, default=DEFAULT_TEMPERATURE)
    parser.add_argument("--top-p", type=float, default=0.95)
    parser.add_argument("--top-k", type=int, default=20)
    parser.add_argument("--repeat-penalty", type=float, default=1.0)
    parser.add_argument("--max-tokens", type=int, default=DEFAULT_MAX_TOKENS)
    parser.add_argument("--chapter-batch-size", type=int, default=DEFAULT_CHAPTER_BATCH)
    parser.add_argument("--card-batch-size", type=int, default=DEFAULT_CARD_BATCH)
    parser.add_argument("--max-attempts", type=int, default=3)
    parser.add_argument("--apply", action="store_true", help="Write repaired artifacts to output-dir")
    parser.add_argument("--confirm-inference", action="store_true")
    args = parser.parse_args(argv)
    if not args.confirm_inference:
        parser.error("live full-book audit requires --confirm-inference")
    if not args.hierarchy and not args.timeline and not args.cards:
        parser.error("provide at least one of --hierarchy, --timeline, or --cards")
    if not args.document and args.document_index is None:
        parser.error("specify --document or --document-index")

    args.ledger_dir.mkdir(parents=True, exist_ok=True)
    args.output_dir.mkdir(parents=True, exist_ok=True)
    docs = load_corpus_document_texts(args.corpus_dir)
    selected_doc = resolve_document_selection(docs, document_title=args.document, document_index=args.document_index)[0]
    document_title = selected_doc["title"]

    hierarchy = json.loads(args.hierarchy.read_text(encoding="utf-8")) if args.hierarchy else None
    timeline = json.loads(args.timeline.read_text(encoding="utf-8")) if args.timeline else None
    cards = json.loads(args.cards.read_text(encoding="utf-8")) if args.cards else None
    inventory = load_passages_file(args.passages)

    batches = build_document_audit_batches(
        document_title=document_title,
        hierarchy=hierarchy,
        timeline=timeline,
        cards_payload=cards,
        chapter_batch_size=args.chapter_batch_size,
        card_batch_size=args.card_batch_size,
    )
    if not batches:
        raise ValueError(f"no audit batches produced for document {document_title}")

    client = LlamaServerClient(
        args.llama_server_url,
        model=args.model,
        temperature=args.temperature,
        think=args.think,
        stream=True,
        stream_log_path=args.ledger_dir / "live-stream.txt",
        max_tokens=args.max_tokens,
        repeat_penalty=args.repeat_penalty,
        top_p=args.top_p,
        top_k=args.top_k,
        frozen_prefix=False,
    )
    report = run_document_audit(
        corpus_dir=args.corpus_dir,
        document_title=document_title,
        batches=batches,
        client=client,
        ledger_path=args.ledger_dir / AUDIT_LEDGER_NAME,
        sources=inventory["sources"],
        max_attempts=args.max_attempts,
        think=args.think,
        temperature=args.temperature,
        top_p=args.top_p,
        top_k=args.top_k,
        repeat_penalty=args.repeat_penalty,
        max_tokens=args.max_tokens,
    )
    write_json(args.output_dir / AUDIT_REPORT_NAME, report)

    applied_summary = None
    if args.apply:
        applied = apply_audit_findings(
            findings=report["findings"],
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
        applied_summary = {
            "applied_count": applied["applied_count"],
            "skipped_count": applied["skipped_count"],
            "applied": applied["applied"],
            "skipped": applied["skipped"],
        }
        write_json(args.output_dir / "applied-changes.json", applied_summary)

    print(json.dumps({
        "document_title": document_title,
        "batches": len(batches),
        "total_items_audited": report["total_items_audited"],
        "total_findings": report["total_findings"],
        "verified_findings": report["verified_findings"],
        "applied_count": applied_summary["applied_count"] if applied_summary else 0,
    }))
    return 0


if __name__ == "__main__":
    raise SystemExit(cli())
