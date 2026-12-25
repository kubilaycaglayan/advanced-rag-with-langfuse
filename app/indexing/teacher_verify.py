"""Corpus-agnostic fact-vs-passage entailment gate for teacher index artifacts."""
from __future__ import annotations

import argparse
import json
import math
import os
import re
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
FULL_AUDIT_NUM_CTX = 12288
VERIFY_TEMPERATURE = 0
NEIGHBOR_RADIUS = 3
DEFAULT_RETRIEVED_PASSAGES = 6
DEFAULT_INTRO_PASSAGES = 2
VERDICTS = ("supported", "contradicted", "unsupported")
LOCAL_SPAN_KINDS = ("timeline_event", "scene", "entity_claim", "entity_relationship")
MACRO_KINDS = ("document", "plotline", "subplot", "reversal", "chapter")
LEDGER_NAME = "verify.jsonl"
ATOMIC_LEDGER_NAME = "atoms.jsonl"
SUMMARY_NAME = "verify-summary.json"

_TOKEN_RE = re.compile(r"[0-9A-Za-zÀ-ÖØ-öø-ÿ][0-9A-Za-zÀ-ÖØ-öø-ÿ'’-]*")
_PROPER_NAME_RE = re.compile(r"\b[A-ZÀ-ÖØ-Þ][a-zà-öø-ÿ'’-]{2,}\b")
_STOPWORDS = frozenset({
    "the", "and", "for", "that", "with", "from", "this", "into", "over", "after", "before",
    "about", "under", "between", "through", "during", "without", "within", "against", "while",
    "where", "when", "what", "which", "whose", "whom", "their", "there", "these", "those",
    "they", "them", "been", "being", "were", "was", "are", "have", "has", "had", "does", "did",
    "doing", "done", "will", "would", "could", "should", "might", "must", "can", "not", "but",
    "only", "also", "then", "than", "very", "more", "most", "some", "such", "each", "other",
    "both", "same", "first", "later", "still", "until", "just", "even", "back", "down", "out",
    "off", "her", "his", "him", "she", "its", "our", "you", "your", "who", "all", "any", "one",
    "two", "three", "entity", "card", "described", "false", "premise", "assumption", "verified",
    "fact", "claim", "document", "chapter", "scene", "summary", "epistemic", "status", "held",
})
_SENTENCE_START_SKIP = frozenset({
    "The", "This", "That", "These", "Those", "After", "Before", "When", "While", "During",
    "Although", "Because", "Since", "Until", "Meanwhile", "Later", "Earlier", "Back", "Alongside",
    "Working", "Using", "Declared", "Convicted", "Officially", "Across", "Entity", "False",
    "Initial", "Believing", "However", "Instead", "Finally", "Suddenly", "Then", "There", "Here",
    "Both", "Each", "Some", "Many", "Most", "Several", "Only", "Even", "Still", "Also", "First",
    "Second", "Third", "Next", "Last", "Once", "Upon", "With", "Without", "From", "Into", "Over",
    "Under", "Between", "Through", "Against", "About", "Inside", "Outside", "Near", "Beyond",
})

ENTAILMENT_SYSTEM_PROMPT = (
    "You verify whether a factual claim is supported by the provided passages. "
    "Use only the passages. Do not use outside knowledge. "
    "Return valid JSON and nothing else."
)

ENTAILMENT_USER_PROMPT = """Verify the claim against the matched passage and its immediate neighbor passages (and any additional retrieved source passages provided).
Return valid JSON matching this schema and nothing else:
{{
  "verdict": "supported|contradicted|unsupported",
  "reason": "concise explanation"
}}
Rules:
- supported: the passages state or clearly entail every factual assertion in the claim.
- contradicted: the passages state or establish the opposite of any factual assertion in the claim, including:
  * Simile-to-literal distortion: the passages only make a comparison or simile (e.g. "could have been X", "like X", "almost identical to X") while the claim states it as literal fact ("is X").
  * Kinship, role, or gender error: wrong family/legal/professional relation, transposed possessive (attributing A's relative to B), flattened multi-step kinship (e.g. sibling's grandchild called grandchild), or wrong gender/pronoun.
  * Subject/object or causal-agency inversion: swapping who acted versus who was acted upon, calling suicide murder (or vice versa), or attributing actor A's deed to actor B.
  * Borrowed-identity confusion: entity A acts under entity B's borrowed identity/name/documents, but the claim attributes the action literally to entity B.
  * Numeric, date, age, or duration conflict: a specific number, age, date, or time unit (e.g. weeks vs years) conflicts with the passages.
- unsupported: the passages neither support nor contradict the claim.
- Epistemic framing: if the claim explicitly describes an initial assumption or disproven premise held by a character/group, judge whether the passages show that belief existed rather than whether the belief itself was true.
- Judge the claim against all provided passages, not against the quote alone.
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

DECOMPOSE_SYSTEM_PROMPT = (
    "You decompose summary statements into concise, self-contained atomic factual claims for verification. "
    "Do not invent facts or use outside knowledge. Return valid JSON and nothing else."
)

DECOMPOSE_USER_PROMPT = """Split the statement below into concise, self-contained atomic factual claims so each claim can be independently fact-checked against source passages.
Return valid JSON matching this schema and nothing else:
{{
  "claims": ["atomic factual claim 1", "atomic factual claim 2"]
}}
Rules:
- Emit between 1 and {max_atoms} atomic claims covering every factual assertion in the statement.
- Resolve pronouns and vague referents ("he", "she", "her", "his", "the two men", "the sisters") to explicit entity names from the statement so each claim stands alone.
- Put every stated kinship/family/legal relationship, gender, identity/alias, causal agent/victim of violence or death, and specific number/date/duration into its own explicit atomic claim.
- Preserve epistemic framing faithfully (if the statement says a character assumed or falsely believed X, keep that framing in the atomic claim).
- Do not add outside knowledge or drop factual details that could be false.
- Keep wording concise and corpus-agnostic.

Document:
{document}

Statement:
{claim}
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


_OUTCOME_EXPANSION = frozenset({
    "kill", "murder", "dead", "died", "death", "suicide", "hang", "shoot", "shot", "drown", "crash", "fatal",
})
_OUTCOME_TRIGGERS = frozenset({
    "kill", "killed", "killing", "kills", "murder", "murdered", "murders", "murdering",
    "dead", "died", "dies", "death", "suicide", "hanged", "hung", "shot", "shoot", "shooting",
    "drown", "drowned", "drowning", "slain", "assassinated", "executed", "buried",
})


def _stem_token(tok: str) -> str:
    if len(tok) > 5 and tok.endswith("ies"):
        return tok[:-3] + "y"
    if len(tok) > 5 and tok.endswith("ing"):
        return tok[:-3]
    if len(tok) > 4 and tok.endswith("ed"):
        return tok[:-2]
    if len(tok) > 4 and tok.endswith("es") and not tok.endswith(("ses", "zes")):
        return tok[:-2]
    if len(tok) > 4 and tok.endswith("s") and not tok.endswith("ss"):
        return tok[:-1]
    return tok


def _tokenize_query(text: str) -> list[str]:
    tokens = []
    for raw in _TOKEN_RE.findall(str(text or "")):
        folded = raw.strip("'’-").casefold()
        if len(folded) < 3 or folded in _STOPWORDS:
            continue
        tokens.append(folded)
        stem = _stem_token(folded)
        if stem != folded and len(stem) >= 3 and stem not in _STOPWORDS:
            tokens.append(stem)
    return tokens


def _extract_proper_groups(text: str) -> list[list[str]]:
    """Extract contiguous capitalized proper-name spans as grouped entities."""
    groups: list[list[str]] = []
    seen: set[tuple[str, ...]] = set()
    for match in re.finditer(
        r"\b[A-ZÀ-ÖØ-Þ][a-zà-öø-ÿ'’-]{2,}(?:\s+(?:for|of|the|and|van|von|de|del|la)?\s*[A-ZÀ-ÖØ-Þ][a-zà-öø-ÿ'’-]{2,})*",
        str(text or ""),
    ):
        parts = []
        for raw in _PROPER_NAME_RE.findall(match.group(0)):
            clean = raw.strip("'’-")
            if clean in _SENTENCE_START_SKIP:
                continue
            folded = clean.casefold()
            if len(folded) >= 3 and folded not in _STOPWORDS:
                parts.append(folded)
        if parts:
            key = tuple(dict.fromkeys(parts))
            if key not in seen:
                seen.add(key)
                groups.append(list(key))
    return groups


def _extract_proper_tokens(text: str) -> list[str]:
    found: list[str] = []
    seen: set[str] = set()
    for group in _extract_proper_groups(text):
        for tok in group:
            if tok not in seen:
                seen.add(tok)
                found.append(tok)
    return found


def decompose_user_prompt(*, claim: str, document: str, max_atoms: int = 10) -> str:
    return DECOMPOSE_USER_PROMPT.format(
        claim=str(claim or "").strip(),
        document=str(document or "").strip() or "(document unspecified)",
        max_atoms=max(1, int(max_atoms)),
    )


def parse_atomic_claims_payload(content: str) -> list[str]:
    payload = parse_response(extract_json_text(content))
    if not isinstance(payload, dict) or not isinstance(payload.get("claims"), list):
        raise IncompleteWindow("decomposition response must be a JSON object with a claims list")
    cleaned: list[str] = []
    seen: set[str] = set()
    for entry in payload["claims"]:
        if not isinstance(entry, str):
            continue
        text = " ".join(entry.split()).strip()
        if not text:
            continue
        key = text.casefold()
        if key not in seen:
            seen.add(key)
            cleaned.append(text)
    if not cleaned:
        raise IncompleteWindow("decomposition returned no atomic claims")
    return cleaned


class DocumentEvidenceIndex:
    """Corpus-agnostic lexical + entity-cooccurrence retriever over source passages."""

    def __init__(self, sources: dict[str, dict[str, Any]]):
        self.sources = sources
        self._doc_passages: dict[str, list[str]] = {}
        self._all_passages: list[str] = []
        self._passage_tokens: dict[str, set[str]] = {}
        self._passage_tf: dict[str, dict[str, int]] = {}
        self._passage_len: dict[str, int] = {}
        self._doc_postings: dict[str, dict[str, list[str]]] = {}
        self._global_postings: dict[str, list[str]] = {}
        self._doc_idf: dict[str, dict[str, float]] = {}
        self._global_idf: dict[str, float] = {}
        self._build()

    def _build(self) -> None:
        ordered = sorted(
            self.sources.items(),
            key=lambda pair: (
                _norm_title(_document_title(pair[1])),
                str(pair[1].get("section") or ""),
                int(pair[1].get("paragraph") or 0),
                int(pair[1].get("part") or 0),
                pair[0],
            ),
        )
        for pid, row in ordered:
            doc_key = _norm_title(_document_title(row))
            self._all_passages.append(pid)
            self._doc_passages.setdefault(doc_key, []).append(pid)
            tokens = _tokenize_query(row.get("text") or "")
            tf: dict[str, int] = {}
            for tok in tokens:
                tf[tok] = tf.get(tok, 0) + 1
            uniq = set(tf)
            self._passage_tokens[pid] = uniq
            self._passage_tf[pid] = tf
            self._passage_len[pid] = max(1, len(tokens))
            postings = self._doc_postings.setdefault(doc_key, {})
            for tok in uniq:
                postings.setdefault(tok, []).append(pid)
                self._global_postings.setdefault(tok, []).append(pid)
        total_all = max(1, len(self._all_passages))
        for tok, pids in self._global_postings.items():
            self._global_idf[tok] = math.log(1.0 + (total_all - len(pids) + 0.5) / (len(pids) + 0.5))
        for doc_key, pids_in_doc in self._doc_passages.items():
            n_doc = max(1, len(pids_in_doc))
            doc_idf: dict[str, float] = {}
            for tok, pids in self._doc_postings.get(doc_key, {}).items():
                doc_idf[tok] = math.log(1.0 + (n_doc - len(pids) + 0.5) / (len(pids) + 0.5))
            self._doc_idf[doc_key] = doc_idf

    def retrieve(
        self,
        claim: str,
        *,
        document: str | None = None,
        exclude_ids: set[str] | None = None,
        top_k: int = DEFAULT_RETRIEVED_PASSAGES,
        intro_limit: int = DEFAULT_INTRO_PASSAGES,
    ) -> list[dict[str, Any]]:
        if top_k <= 0 and intro_limit <= 0:
            return []
        excluded = set(exclude_ids or ())
        doc_key = _norm_title(document) if document else ""
        if doc_key and doc_key in self._doc_postings:
            postings = self._doc_postings[doc_key]
            idf_map = self._doc_idf[doc_key]
            scope_count = len(self._doc_passages[doc_key])
        else:
            postings = self._global_postings
            idf_map = self._global_idf
            scope_count = len(self._all_passages)
        if not scope_count:
            return []
        query_tokens = list(dict.fromkeys(_tokenize_query(claim)))
        proper_groups = _extract_proper_groups(claim)
        proper_tokens = [tok for group in proper_groups for tok in group]
        proper_set = set(proper_tokens)
        predicate_tokens = [tok for tok in query_tokens if tok not in proper_set]
        predicate_set = set(predicate_tokens)
        has_outcome = any(tok in _OUTCOME_TRIGGERS for tok in query_tokens)
        extra_outcome = (
            [tok for tok in _OUTCOME_EXPANSION if tok not in predicate_set and tok in postings]
            if has_outcome else []
        )

        # Map each proper token to its entity-group index so a multi-word entity counts once.
        token_to_group: dict[str, int] = {}
        for g_idx, group in enumerate(proper_groups):
            for tok in group:
                token_to_group.setdefault(tok, g_idx)

        candidate_scores: dict[str, float] = {}
        candidate_groups: dict[str, dict[int, float]] = {}
        candidate_pred_score: dict[str, float] = {}

        for tok in query_tokens:
            pids = postings.get(tok)
            if not pids:
                continue
            idf = idf_map.get(tok, 1.0)
            is_proper = tok in proper_set
            for pid in pids:
                if pid in excluded:
                    continue
                tf = self._passage_tf[pid].get(tok, 1)
                plen = self._passage_len[pid]
                tf_score = (tf * 2.2) / (tf + 1.2 * (0.25 + 0.75 * (plen / 120.0)))
                contrib = idf * tf_score
                if is_proper:
                    g_idx = token_to_group[tok]
                    groups_map = candidate_groups.setdefault(pid, {})
                    if contrib > groups_map.get(g_idx, 0.0):
                        groups_map[g_idx] = contrib
                else:
                    candidate_pred_score[pid] = candidate_pred_score.get(pid, 0.0) + contrib * 1.4
                candidate_scores[pid] = candidate_scores.get(pid, 0.0) + contrib

        for tok in extra_outcome:
            pids = postings.get(tok)
            if not pids:
                continue
            idf = idf_map.get(tok, 1.0)
            for pid in pids:
                if pid in excluded or pid not in candidate_groups:
                    continue
                candidate_pred_score[pid] = candidate_pred_score.get(pid, 0.0) + idf * 1.1
                candidate_scores[pid] = candidate_scores.get(pid, 0.0) + idf * 0.8

        # Reward passages matching BOTH an entity group (max-per-group) AND predicate/outcome tokens.
        joint_scores: dict[str, float] = {}
        for pid in list(candidate_scores):
            groups_map = candidate_groups.get(pid) or {}
            n_groups = len(groups_map)
            ent = sum(groups_map.values())
            pred = candidate_pred_score.get(pid, 0.0)
            candidate_scores[pid] = ent + pred + (2.0 * n_groups if n_groups >= 2 else 0.0)
            if n_groups >= 1 and pred > 0.0:
                joint_scores[pid] = ent + pred * 2.2 + (2.5 if n_groups >= 2 else 0.0)
                candidate_scores[pid] += min(ent, pred) * 1.5

        chosen_ids: list[str] = []
        chosen_set = set(excluded)
        # Allocate slots across: (1) joint entity+predicate hits, (2) strongest pure predicate hits, (3) overall top.
        joint_quota = max(1, (top_k + 1) // 2) if (top_k > 0 and joint_scores) else 0
        for pid, _ in sorted(joint_scores.items(), key=lambda pair: (-pair[1], pair[0])):
            if len(chosen_ids) >= joint_quota:
                break
            if pid not in chosen_set:
                chosen_ids.append(pid)
                chosen_set.add(pid)
        pred_quota = min(top_k, len(chosen_ids) + (1 if top_k >= 4 else 0))
        if candidate_pred_score and len(chosen_ids) < pred_quota:
            for pid, _ in sorted(candidate_pred_score.items(), key=lambda pair: (-pair[1], pair[0])):
                if len(chosen_ids) >= pred_quota:
                    break
                if pid not in chosen_set:
                    chosen_ids.append(pid)
                    chosen_set.add(pid)
        for pid, _ in sorted(candidate_scores.items(), key=lambda pair: (-pair[1], pair[0])):
            if len(chosen_ids) >= top_k:
                break
            if pid not in chosen_set:
                chosen_ids.append(pid)
                chosen_set.add(pid)

        if intro_limit > 0 and proper_groups:
            # Pick the rarest token inside each distinct entity group for earliest introduction.
            group_reps: list[str] = []
            for group in proper_groups:
                present = [tok for tok in group if tok in postings]
                if present:
                    rep = min(present, key=lambda tok: (len(postings[tok]), tok))
                    if rep not in group_reps:
                        group_reps.append(rep)
            rarest_reps = sorted(group_reps, key=lambda tok: (len(postings[tok]), tok))
            intros_added = 0
            if len(rarest_reps) >= 2:
                other_sets = [set(postings[tok]) for tok in rarest_reps[1:3]]
                co_pids = [
                    pid for pid in postings[rarest_reps[0]]
                    if pid not in chosen_set and any(pid in other for other in other_sets)
                ]
                if co_pids:
                    chosen_ids.append(co_pids[0])
                    chosen_set.add(co_pids[0])
                    intros_added += 1
            for tok in rarest_reps:
                if intros_added >= intro_limit:
                    break
                for pid in postings[tok]:
                    if pid not in chosen_set:
                        chosen_ids.append(pid)
                        chosen_set.add(pid)
                        intros_added += 1
                        break
        return [self.sources[pid] for pid in chosen_ids if pid in self.sources]


def evidence_passages_for_item(
    item: dict[str, Any],
    sources: dict[str, dict[str, Any]],
    neighborhood: dict[str, list[str]] | None = None,
    evidence_index: DocumentEvidenceIndex | None = None,
    *,
    neighbor_count: int = NEIGHBOR_RADIUS,
    retrieve_evidence: bool = False,
    retrieved_limit: int = DEFAULT_RETRIEVED_PASSAGES,
    intro_limit: int = DEFAULT_INTRO_PASSAGES,
) -> tuple[list[dict[str, Any]], list[str], list[str]]:
    passage_id = item.get("passage_id")
    local_rows: list[dict[str, Any]] = []
    if passage_id and str(passage_id) in sources:
        local_rows = neighbor_passages(
            str(passage_id),
            sources,
            neighborhood,
            neighbor_count=neighbor_count,
        )
    local_ids = [str(row.get("id")) for row in local_rows]
    if not retrieve_evidence:
        return local_rows, local_ids, []
    index = evidence_index if evidence_index is not None else DocumentEvidenceIndex(sources)
    document = item.get("document")
    if not document and passage_id and str(passage_id) in sources:
        document = _document_title(sources[str(passage_id)])
    retrieved_rows = index.retrieve(
        item.get("claim") or "",
        document=document,
        exclude_ids=set(local_ids),
        top_k=retrieved_limit,
        intro_limit=intro_limit,
    )
    retrieved_ids = [str(row.get("id")) for row in retrieved_rows]
    return local_rows + retrieved_rows, local_ids, retrieved_ids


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


def collect_timeline_items(payload: dict[str, Any] | list[Any]) -> list[dict[str, Any]]:
    events = payload if isinstance(payload, list) else (payload.get("events") or [] if isinstance(payload, dict) else [])
    items = []
    for index, event in enumerate(events):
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
    held_by = str(node.get("held_by") or "").strip()
    kind_label = str(node.get("kind") or "").strip()
    premise_prefix = ""
    if kind_label == "false_premise_disproven" or held_by:
        holder = f" held by {held_by}" if held_by else ""
        premise_prefix = f"[Initial premise{holder}]"
    premise_claim = " ".join(
        part for part in (
            premise_prefix,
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
            fact_text = str(claim.get("fact") or claim.get("value") or "").strip()
            epistemic_status = str(claim.get("epistemic_status") or "").strip()
            held_by = str(claim.get("held_by") or "").strip()
            if fact_text and epistemic_status and epistemic_status != "verified_fact":
                holder = f"; held_by={held_by}" if held_by else ""
                fact_text = f"[epistemic_status={epistemic_status}{holder}] {fact_text}"
            item = _claim_item(
                item_id=f"entity:{owner_name}:claim:{claim_index}",
                kind="entity_claim",
                claim=fact_text,
                quote=claim.get("quote") or "",
                document=claim.get("document"),
                passage_id=passage_id,
            )
            if item:
                items.append(item)
            resolution_text = str(claim.get("resolution") or "").strip()
            resolution_quote = str(claim.get("resolution_quote") or "").strip()
            if resolution_text and resolution_quote:
                res_ground = grounded.get((owner_key, "claim_resolution", claim_index))
                res_passage_id = _passage_id_from_grounding(res_ground) if res_ground is not None else passage_id
                if res_ground is None or res_ground.get("status") == "matched":
                    res_item = _claim_item(
                        item_id=f"entity:{owner_name}:claim:{claim_index}:resolution",
                        kind="entity_claim",
                        claim=f"Resolution for {owner_name}: {resolution_text}",
                        quote=resolution_quote,
                        document=claim.get("document"),
                        passage_id=res_passage_id,
                    )
                    if res_item:
                        items.append(res_item)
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
            qualification = str(relationship.get("qualification") or "").strip()
            if target and relation:
                claim_text = f"Entity card for {owner_name}: {target} is described as '{relation}' of {owner_name}"
                if qualification:
                    claim_text += f" ({qualification})"
            else:
                claim_text = " ".join(part for part in (owner_name, relation, target, qualification) if part)
            item = _claim_item(
                item_id=f"entity:{owner_name}:relationship:{rel_index}",
                kind="entity_relationship",
                claim=claim_text,
                quote=relationship.get("quote") or "",
                document=relationship.get("document"),
                passage_id=passage_id,
            )
            if item:
                item["owner"] = owner_name
                item["target"] = target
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


def decompose_item_claims(
    item: dict[str, Any],
    client,
    *,
    max_attempts: int = 3,
    max_atoms: int = 10,
) -> list[str]:
    claim = str(item.get("claim") or "").strip()
    if not claim:
        return []
    prompt = decompose_user_prompt(
        claim=claim,
        document=item.get("document") or "",
        max_atoms=max_atoms,
    )
    messages = [
        {"role": "system", "content": DECOMPOSE_SYSTEM_PROMPT},
        {"role": "user", "content": prompt},
    ]
    for _attempt in range(1, max_attempts + 1):
        try:
            response = _complete_verify(client, messages, think=False)
            return parse_atomic_claims_payload(message_content_from_ollama(response))
        except (IncompleteWindow, ValueError, requests.RequestException, KeyError, TypeError):
            continue
    return [claim]


def expand_atomic_items(
    items: list[dict[str, Any]],
    client,
    *,
    atoms_ledger_path: Path | None = None,
    decompose_macro: bool = False,
    decompose_scenes: bool = False,
    max_attempts: int = 3,
    max_atoms: int = 10,
) -> list[dict[str, Any]]:
    if not decompose_macro and not decompose_scenes:
        return list(items)
    target_kinds: set[str] = set()
    if decompose_macro:
        target_kinds.update(MACRO_KINDS)
    if decompose_scenes:
        target_kinds.add("scene")
    cached: dict[tuple[str, str], list[str]] = {}
    if atoms_ledger_path is not None:
        for row in read_rows(atoms_ledger_path):
            if row.get("status") == "success" and row.get("item_id") and row.get("claim_sha256"):
                claims = row.get("claims")
                if isinstance(claims, list) and claims:
                    cached[(str(row["item_id"]), str(row["claim_sha256"]))] = [str(c) for c in claims]
    expanded: list[dict[str, Any]] = []
    for item in items:
        if str(item.get("kind") or "") not in target_kinds:
            expanded.append(item)
            continue
        claim_hash = sha256_text(str(item.get("claim") or ""))
        key = (str(item["item_id"]), claim_hash)
        atoms = cached.get(key)
        if atoms is None:
            atoms = decompose_item_claims(
                item,
                client,
                max_attempts=max_attempts,
                max_atoms=max_atoms,
            )
            cached[key] = atoms
            if atoms_ledger_path is not None:
                append(atoms_ledger_path, {
                    "item_id": item["item_id"],
                    "kind": item.get("kind"),
                    "claim_sha256": claim_hash,
                    "status": "success",
                    "claims": atoms,
                })
        for idx, atom in enumerate(atoms):
            child = dict(item)
            child["item_id"] = f"{item['item_id']}::atom:{idx}"
            child["parent_item_id"] = item["item_id"]
            child["parent_claim"] = item["claim"]
            child["claim"] = atom
            expanded.append(child)
    return expanded


def verify_item(
    item: dict[str, Any],
    sources: dict[str, dict[str, Any]],
    client,
    *,
    neighborhood: dict[str, list[str]] | None = None,
    evidence_index: DocumentEvidenceIndex | None = None,
    max_attempts: int = 3,
    think: bool = False,
    neighbor_count: int = NEIGHBOR_RADIUS,
    retrieve_evidence: bool = False,
    retrieved_limit: int = DEFAULT_RETRIEVED_PASSAGES,
    intro_limit: int = DEFAULT_INTRO_PASSAGES,
) -> dict[str, Any]:
    passage_id = item.get("passage_id")
    if (
        item.get("kind") == "entity_relationship"
        and item.get("owner")
        and item.get("target")
        and _norm_title(item.get("owner")) == _norm_title(item.get("target"))
    ):
        return {
            "item_id": item["item_id"],
            "parent_item_id": item.get("parent_item_id"),
            "kind": item.get("kind"),
            "claim": item.get("claim"),
            "quote": item.get("quote"),
            "document": item.get("document"),
            "passage_id": passage_id,
            "status": "success",
            "verdict": "contradicted",
            "reason": "self-referential relationship: target equals card owner",
            "deterministic": True,
            "neighbor_ids": [str(passage_id)] if passage_id and str(passage_id) in sources else [],
            "local_ids": [str(passage_id)] if passage_id and str(passage_id) in sources else [],
            "retrieved_ids": [],
            "think": False,
        }
    window, local_ids, retrieved_ids = evidence_passages_for_item(
        item,
        sources,
        neighborhood,
        evidence_index,
        neighbor_count=neighbor_count,
        retrieve_evidence=retrieve_evidence,
        retrieved_limit=retrieved_limit,
        intro_limit=intro_limit,
    )
    if not window:
        return {
            "item_id": item["item_id"],
            "parent_item_id": item.get("parent_item_id"),
            "kind": item.get("kind"),
            "claim": item.get("claim"),
            "quote": item.get("quote"),
            "document": item.get("document"),
            "passage_id": passage_id,
            "status": "success",
            "verdict": "unsupported",
            "reason": "matched passage is missing from the inventory",
            "neighbor_ids": [],
            "retrieved_ids": [],
        }
    neighbor_ids = [str(row.get("id")) for row in window]
    doc_label = item.get("document")
    if not doc_label and passage_id and str(passage_id) in sources:
        doc_label = _document_title(sources[str(passage_id)])
    prompt = entailment_user_prompt(
        claim=item["claim"],
        quote=item["quote"],
        document=doc_label or "",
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
                "parent_item_id": item.get("parent_item_id"),
                "kind": item.get("kind"),
                "claim": item.get("claim"),
                "quote": item.get("quote"),
                "document": item.get("document"),
                "passage_id": passage_id,
                "neighbor_ids": neighbor_ids,
                "local_ids": local_ids,
                "retrieved_ids": retrieved_ids,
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
        "parent_item_id": item.get("parent_item_id"),
        "kind": item.get("kind"),
        "claim": item.get("claim"),
        "quote": item.get("quote"),
        "document": item.get("document"),
        "passage_id": passage_id,
        "neighbor_ids": neighbor_ids,
        "local_ids": local_ids,
        "retrieved_ids": retrieved_ids,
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
                "parent_item_id": row.get("parent_item_id"),
                "kind": row.get("kind"),
                "claim": row.get("claim"),
                "quote": row.get("quote"),
                "document": row.get("document"),
                "passage_id": row.get("passage_id"),
                "neighbor_ids": row.get("neighbor_ids") or [],
                "retrieved_ids": row.get("retrieved_ids") or [],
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
    retrieve_evidence: bool = False,
    retrieved_limit: int = DEFAULT_RETRIEVED_PASSAGES,
    intro_limit: int = DEFAULT_INTRO_PASSAGES,
    decompose_macro: bool = False,
    decompose_scenes: bool = False,
    atoms_ledger_path: Path | None = None,
    adjudicate_unsupported: bool = False,
    max_atoms: int = 10,
) -> dict[str, Any]:
    selected = filter_local_span_items(items) if local_span_only else list(items)
    if not selected:
        raise ValueError("no verifiable items found")
    atoms_path = atoms_ledger_path or (ledger_path.parent / ATOMIC_LEDGER_NAME)
    if decompose_macro or decompose_scenes:
        selected = expand_atomic_items(
            selected,
            client,
            atoms_ledger_path=atoms_path,
            decompose_macro=decompose_macro,
            decompose_scenes=decompose_scenes,
            max_attempts=max_attempts,
            max_atoms=max_atoms,
        )
    neighborhood = build_document_neighborhood(sources, neighbor_count=NEIGHBOR_RADIUS)
    evidence_index = DocumentEvidenceIndex(sources) if retrieve_evidence else None
    adjudicate_verdicts = {"contradicted", "unsupported"} if adjudicate_unsupported else {"contradicted"}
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
                "parent_item_id": item.get("parent_item_id"),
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
                evidence_index=evidence_index,
                max_attempts=max_attempts,
                think=False,
                neighbor_count=NEIGHBOR_RADIUS,
                retrieve_evidence=retrieve_evidence,
                retrieved_limit=retrieved_limit,
                intro_limit=intro_limit,
            )
            stage1["stage"] = 1
            stage1["stage1_verdict"] = stage1.get("verdict")
            stage1["stage1_reason"] = stage1.get("reason")
            stage1["stage1_think"] = False
            if (
                stage1.get("status") == "success"
                and not stage1.get("deterministic")
                and stage1.get("verdict") in adjudicate_verdicts
            ):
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
            "parent_item_id": item.get("parent_item_id"),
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
            evidence_index=evidence_index,
            max_attempts=max_attempts,
            think=True,
            neighbor_count=NEIGHBOR_RADIUS,
            retrieve_evidence=retrieve_evidence,
            retrieved_limit=retrieved_limit,
            intro_limit=intro_limit,
        )
        stage2["stage"] = 2
        final = _finalize_verify_row(stage1, stage2)
        append(ledger_path, final)
        rows.append(final)
    summary = summarize_verdicts(rows)
    summary["items"] = rows
    summary["local_span_only"] = bool(local_span_only)
    summary["retrieve_evidence"] = bool(retrieve_evidence)
    summary["decompose_macro"] = bool(decompose_macro)
    summary["decompose_scenes"] = bool(decompose_scenes)
    summary["adjudicate_unsupported"] = bool(adjudicate_unsupported)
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
    parser.add_argument(
        "--retrieve-evidence",
        action="store_true",
        help="Augment each item's local quote window with document-wide lexical and entity-pair retrieval",
    )
    parser.add_argument(
        "--decompose-macro",
        action="store_true",
        help="Decompose macro synthesis items (document, plotline, subplot, reversal, chapter) into atomic claims before verification",
    )
    parser.add_argument(
        "--decompose-scenes",
        action="store_true",
        help="Also decompose multi-clause scene summaries into atomic claims before verification",
    )
    parser.add_argument(
        "--adjudicate-unsupported",
        action="store_true",
        help="Run Stage-2 thinking adjudication on both contradicted and unsupported Stage-1 verdicts",
    )
    parser.add_argument(
        "--audit-full",
        action="store_true",
        help="Full factual audit preset: --include-macro --retrieve-evidence --decompose-macro --adjudicate-unsupported",
    )
    parser.add_argument("--retrieved-limit", type=int, default=DEFAULT_RETRIEVED_PASSAGES)
    parser.add_argument("--intro-limit", type=int, default=DEFAULT_INTRO_PASSAGES)
    parser.add_argument("--max-atoms", type=int, default=10)
    args = parser.parse_args(argv)
    if args.audit_full:
        args.include_macro = True
        args.retrieve_evidence = True
        args.decompose_macro = True
        args.adjudicate_unsupported = True
        if args.num_ctx == VERIFY_NUM_CTX:
            args.num_ctx = FULL_AUDIT_NUM_CTX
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
        retrieve_evidence=args.retrieve_evidence,
        retrieved_limit=args.retrieved_limit,
        intro_limit=args.intro_limit,
        decompose_macro=args.decompose_macro,
        decompose_scenes=args.decompose_scenes,
        atoms_ledger_path=args.ledger_dir / ATOMIC_LEDGER_NAME,
        adjudicate_unsupported=args.adjudicate_unsupported,
        max_atoms=args.max_atoms,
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
        "retrieve_evidence": summary["retrieve_evidence"],
        "decompose_macro": summary["decompose_macro"],
        "adjudicate_unsupported": summary["adjudicate_unsupported"],
    }))
    return 0


if __name__ == "__main__":
    raise SystemExit(cli())
