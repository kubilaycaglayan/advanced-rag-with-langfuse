"""Corpus-agnostic retrieval helpers for Teacher-Generated global indexes.

Supports opt-in Turn-1 prefill and provenance-backed passage loading from:
- Teacher Entity cards (`entity-claims-v2`)
- Teacher Extracted Events (`timeline-events.json`)
- Teacher Hierarchical Summaries (`hierarchy.json`)
"""
from __future__ import annotations

import difflib
from functools import lru_cache
import json
from pathlib import Path
import re
import time
from typing import Any

from app.entity_cards.readers import claim_payload, record_entity_lookup, remember_support, selected_cards
from app.index_observability import access_parent, current as current_index_context, record_access
from app.retrieval.passages import passage_access
from app.retrieval.search import keywords

_STOPWORDS = frozenset("""
a an the and or but if then else when while where who what which why how whose whom
is are was were be been being have has had do does did will would shall should can could may might must
in on at to for from of by with about into through during before after above below between under over
this that these those it its he him his she her hers they them their we us our you your i me my
not no nor so as than too very just also only own same such there here all any both each few more most
other some story book books novel novels character characters person people name named called known
""".split())

_WHO_QUERY_RE = re.compile(r"^\s*who\b", re.I)
_ALIAS_QUERY_RE = re.compile(
    r"\b(nicknames?|aliases?|fake\s+identit\w*|false\s+names?|cover\s+identit\w*|pseudonyms?|also\s+known\s+as|called)\b",
    re.I,
)
_IMPORTANCE_RANK_RE = re.compile(
    r"\b(top\s+\d+|most\s+important|main\s+characters?|key\s+characters?|major\s+characters?|central\s+characters?)\b",
    re.I,
)
_TRUTH_CUE_RE = re.compile(
    r"\b(really|actually|true|truth|died?|death|kill\w*|murder\w*|drown\w*|happen\w*|fled|flee\w*|disappear\w*|behind|secret)\b",
    re.I,
)
_TEMPORAL_CUE_RE = re.compile(
    r"\b(first|when|before|after|order|timeline|chronolog\w*|happened|outcome|eventually|finally|how\s+did)\b",
    re.I,
)
_SUMMARY_CUE_RE = re.compile(
    r"\b(sum+ar\w*|overview|plot\w*|synopsis|about|arc|recount|outline|what\s+happens\s+in)\b",
    re.I,
)
_ORDINAL_PATTERNS: tuple[tuple[int, re.Pattern[str]], ...] = (
    (0, re.compile(r"\b(first|1st|one|book\s*1|novel\s*1|volume\s*1|part\s*1)\b", re.I)),
    (1, re.compile(r"\b(second|2nd|two|book\s*2|novel\s*2|volume\s*2|part\s*2)\b", re.I)),
    (2, re.compile(r"\b(third|3rd|three|book\s*3|novel\s*3|volume\s*3|part\s*3)\b", re.I)),
    (3, re.compile(r"\b(fourth|4th|four|book\s*4|novel\s*4|volume\s*4|part\s*4)\b", re.I)),
)
_BOOK_WORD_RE = re.compile(r"\b(book|novel|volume|document|installment|entry|part)\b", re.I)


def _content_words(text: str) -> set[str]:
    return {w for w in keywords(text or "") if len(w) >= 3 and w not in _STOPWORDS}


def _stem_overlap(q_words: set[str], target_words: set[str]) -> float:
    score = 0.0
    for qw in q_words:
        if qw in target_words:
            score += 3.0
        elif len(qw) >= 5:
            prefix = qw[:5]
            if any(tw.startswith(prefix) for tw in target_words if len(tw) >= 5):
                score += 1.5
    return score


def _load_passages_by_ids(collection: str, passage_ids: list[str], *, access_kind: str) -> list[dict[str, Any]]:
    wanted = list(dict.fromkeys(str(pid) for pid in passage_ids if pid))
    if not wanted:
        return []

    def read_selected(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
        by_id = {str(row["id"]): row for row in rows}
        return [{**by_id[pid], "id": str(pid)} for pid in wanted if pid in by_id]

    return passage_access(collection, read_selected, access_kind=access_kind)


def resolve_teacher_entities(question: str, data: dict[str, Any], *, max_entities: int = 3) -> list[str]:
    """Resolve question mentions onto entity-claims-v2 entity IDs via exact names, aliases, tokens, and fuzzy spellings."""
    if not data or data.get("format") != "entity-claims-v2":
        return []
    low = (question or "").casefold()
    names_index: dict[str, list[str]] = data.get("names_index") or {}
    mentions: dict[str, int] = data.get("mentions") or {}
    cards_by_id: dict[str, dict[str, Any]] = data.get("cards_by_id") or {}

    scored: dict[str, float] = {}
    matched_tokens: set[str] = set()

    # Pass 1: exact phrase match against canonical names and eligible aliases.
    for name, candidates in names_index.items():
        clean = name.strip()
        if len(clean) < 3 or clean in _STOPWORDS:
            continue
        if re.search(rf"(?<!\w){re.escape(clean)}(?!\w)", low):
            weight = 10.0 + min(6.0, len(clean.split()) * 2.5)
            ranked = sorted(candidates, key=lambda eid: mentions.get(eid, 0), reverse=True)
            if len(ranked) == 1:
                eid = ranked[0]
                scored[eid] = max(scored.get(eid, 0.0), weight)
            else:
                # Ambiguous surname/token (e.g. shared surname): keep top 2 by mentions.
                for rank_idx, eid in enumerate(ranked[:2]):
                    scored[eid] = max(scored.get(eid, 0.0), weight - 2.0 - rank_idx)
            matched_tokens.update(keywords(clean))

    # Build word -> entity index across labels and aliases for partial surname/first-name & typo fallback.
    word_to_eids: dict[str, set[str]] = {}
    for eid, card in cards_by_id.items():
        for label in [card.get("name") or "", *(card.get("aliases") or [])]:
            for tok in keywords(label):
                if len(tok) >= 3 and tok not in _STOPWORDS:
                    word_to_eids.setdefault(tok, set()).add(eid)

    # Pass 2: unmatched single-word surname/first-name lookup & fuzzy typo recovery.
    wants_person = bool(_WHO_QUERY_RE.search(question or ""))
    raw_tokens = re.findall(r"[A-Za-zÅÄÖåäöÉéÜü'-]{3,}", question or "")
    vocab = list(word_to_eids.keys())
    for raw_tok in dict.fromkeys(raw_tokens):
        tok = re.sub(r"[’']s$", "", raw_tok).casefold()
        is_name_like = raw_tok[0].isupper() or any(ch.isupper() for ch in raw_tok[1:])
        min_len = 3 if is_name_like else 4
        if len(tok) < min_len or tok in _STOPWORDS or tok in matched_tokens:
            continue
        if tok in word_to_eids:
            cands = sorted(
                word_to_eids[tok],
                key=lambda eid: (
                    1 if (wants_person and "person" in ((cards_by_id.get(eid) or {}).get("types") or [])) else 0,
                    mentions.get(eid, 0),
                ),
                reverse=True,
            )
            for rank_idx, eid in enumerate(cands[:3]):
                person_bonus = 1.5 if (wants_person and "person" in ((cards_by_id.get(eid) or {}).get("types") or [])) else 0.0
                scored[eid] = max(scored.get(eid, 0.0), 6.0 + person_bonus - rank_idx * 1.0)
            matched_tokens.add(tok)
            continue
        if is_name_like and len(tok) >= 4 and vocab:
            close = difflib.get_close_matches(tok, vocab, n=1, cutoff=0.72)
            if close:
                cands = sorted(word_to_eids[close[0]], key=lambda eid: mentions.get(eid, 0), reverse=True)
                if cands:
                    scored[cands[0]] = max(scored.get(cands[0], 0.0), 5.0)
                    matched_tokens.add(tok)

    # Pass 3: multi-word title/phrase overlap against entity labels/aliases (for descriptive questions).
    q_words = _content_words(question)
    if len(scored) < max_entities and q_words:
        for eid, card in cards_by_id.items():
            if eid in scored:
                continue
            label_words = _content_words(" ".join([card.get("name") or "", *(card.get("aliases") or [])]))
            overlap = q_words & label_words
            if len(overlap) >= 2:
                scored[eid] = max(scored.get(eid, 0.0), 4.0 + len(overlap))

    ordered = sorted(
        scored.items(),
        key=lambda item: (item[1], mentions.get(item[0], 0)),
        reverse=True,
    )
    return [eid for eid, _ in ordered[:max_entities]]


def _format_entity_claim_line(entity_label: str, claim: dict[str, Any], entities: dict[str, dict[str, Any]]) -> str:
    pids = ",".join(pid[:8] for pid in (claim.get("support_passage_ids") or [])[:2])
    prefix = f"[{pids}] " if pids else ""
    if claim.get("kind") == "relationship":
        target = entities.get(claim.get("object"), {}).get("label") or str(claim.get("object") or "")
        qual = ((claim.get("time") or {}).get("text") or "").strip()
        qual_part = f" ({qual})" if qual else ""
        return f"- {prefix}{entity_label} -> {target}: {claim.get('value')}{qual_part}"
    prop = str(claim.get("property") or "").replace("_", " ").strip()
    val = str(claim.get("value") or "").strip()
    reason = str((claim.get("support_assessment") or {}).get("reason") or "").strip()
    if claim.get("negated") and reason:
        return f"- {prefix}{entity_label} ({prop}, disproven premise -> reality): {val} | Resolution: {reason}"
    if reason and prop != "nickname":
        return f"- {prefix}{entity_label} ({prop}): {val} [{reason}]"
    if prop == "nickname":
        ctx = f" ({reason})" if reason else ""
        return f"- {prefix}{entity_label} alias/nickname: {val}{ctx}"
    return f"- {prefix}{entity_label} ({prop}): {val}"


def teacher_entity_prefill_bundle(state: Any) -> dict[str, Any]:
    """Build Turn-1 grounded leads and support passages from an entity-claims-v2 teacher artifact."""
    data = selected_cards(state.collection, state.config)
    if not data or data.get("format") != "entity-claims-v2":
        return {"lines": [], "passages": [], "entity_ids": []}

    started = time.perf_counter()
    question = state.question
    entities = data.get("entities") or {}
    cards_by_id = data.get("cards_by_id") or {}
    claims_map = data.get("claims") or {}

    # Special case 1: Corpus-wide character-importance / top-N characters question.
    if _IMPORTANCE_RANK_RE.search(question):
        people = [
            card for card in (data.get("cards") or [])
            if "person" in (card.get("types") or []) and card.get("claim_ids")
        ]
        people.sort(key=lambda c: (len(c.get("members") or []), c.get("mentions") or 0, len(c.get("claim_ids") or [])), reverse=True)
        top_people = people[:12]
        selected_claims: list[dict[str, Any]] = []
        lines: list[str] = []
        for rank_idx, card in enumerate(top_people, start=1):
            # Pick one informative non-nickname claim for each top character.
            best_c = None
            for cid in card.get("claim_ids") or []:
                c = claims_map.get(cid)
                if c and c.get("kind") == "property" and c.get("property") != "nickname":
                    best_c = claim_payload(data, c)
                    break
            if best_c is None and card.get("claim_ids"):
                best_c = claim_payload(data, claims_map[card["claim_ids"][0]])
            if best_c:
                selected_claims.append(best_c)
                pids = ",".join(pid[:8] for pid in (best_c.get("support_passage_ids") or [])[:1])
                aliases = ", ".join((card.get("aliases") or [])[:3])
                alias_note = f" (aliases: {aliases})" if aliases else ""
                lines.append(
                    f"- #{rank_idx} [{pids}] {card['name']}{alias_note} "
                    f"[{len(card.get('members') or [])} grounded passages]: {str(best_c.get('value') or '')[:150]}"
                )
        provenance = {c["id"]: list(c["support_passage_ids"]) for c in selected_claims}
        record_entity_lookup(
            index_ids=[c["key"] for c in top_people] + list(provenance.keys()),
            provenance=provenance,
            started=started,
            status="success" if lines else "empty",
        )
        if selected_claims:
            remember_support(state, selected_claims, data)
        passages = _load_passages_by_ids(
            state.collection,
            [pid for c in selected_claims[:6] for pid in (c.get("support_passage_ids") or [])[:1]],
            access_kind="entity_support_read",
        )
        return {"lines": lines, "passages": passages, "entity_ids": [c["key"] for c in top_people]}

    anchors = resolve_teacher_entities(question, data, max_entities=3)
    wants_aliases = bool(_ALIAS_QUERY_RE.search(question))
    wants_truth = bool(_TRUTH_CUE_RE.search(question))

    # Special case 2: Broad nickname/alias list across the corpus with no single person named.
    if wants_aliases and not anchors:
        people = [
            card for card in (data.get("cards") or [])
            if card.get("aliases") and card.get("claim_ids")
        ]
        people.sort(key=lambda c: (c.get("mentions") or 0, len(c.get("aliases") or [])), reverse=True)
        selected_claims = []
        lines = []
        for card in people[:10]:
            nick_claims = [
                claim_payload(data, claims_map[cid])
                for cid in card.get("claim_ids") or []
                if cid in claims_map and claims_map[cid].get("property") == "nickname"
            ]
            if not nick_claims:
                continue
            for nc in nick_claims[:3]:
                selected_claims.append(nc)
                lines.append(_format_entity_claim_line(card["name"], nc, entities))
            if len(lines) >= 12:
                break
        provenance = {c["id"]: list(c["support_passage_ids"]) for c in selected_claims}
        record_entity_lookup(
            index_ids=list(provenance.keys()),
            provenance=provenance,
            started=started,
            status="success" if lines else "empty",
        )
        if selected_claims:
            remember_support(state, selected_claims, data)
        passages = _load_passages_by_ids(
            state.collection,
            [pid for c in selected_claims[:6] for pid in (c.get("support_passage_ids") or [])[:1]],
            access_kind="entity_support_read",
        )
        return {"lines": lines, "passages": passages, "entity_ids": []}

    anchor_words = set()
    for eid in anchors:
        card = cards_by_id.get(eid) or {}
        anchor_words.update(keywords(card.get("name") or ""))
        for al in card.get("aliases") or []:
            anchor_words.update(keywords(al))
    q_non_name = _content_words(question) - anchor_words
    anchor_set = set(anchors)

    scored_claims: list[tuple[float, str, dict[str, Any]]] = []
    seen_cids: set[str] = set()
    for a_rank, eid in enumerate(anchors):
        card = cards_by_id.get(eid)
        if not card:
            continue
        owner_label = card["name"]
        for cid in card.get("claim_ids") or []:
            if cid in seen_cids or cid not in claims_map:
                continue
            raw_c = claims_map[cid]
            seen_cids.add(cid)
            cp = claim_payload(data, raw_c)
            c_text = " ".join([
                str(cp.get("value") or ""),
                str((cp.get("support_assessment") or {}).get("reason") or ""),
                str((cp.get("time") or {}).get("text") or ""),
                str(entities.get(cp.get("object"), {}).get("label") or ""),
            ])
            c_words = _content_words(c_text)
            score = _stem_overlap(q_non_name, c_words)
            # Strong boost when a claim links two anchored entities in the question.
            if len(anchors) >= 2:
                other_eids = anchor_set - {eid}
                if cp.get("subject") in other_eids or cp.get("object") in other_eids:
                    score += 7.0
                else:
                    for oeid in other_eids:
                        olabel = (cards_by_id.get(oeid) or {}).get("name") or ""
                        if olabel and any(w in c_words for w in _content_words(olabel)):
                            score += 4.5
                            break
            if wants_aliases and cp.get("property") == "nickname":
                score += 6.5
            if wants_truth and (cp.get("negated") or (cp.get("support_assessment") or {}).get("reason")):
                score += 2.5
            if not q_non_name:
                # Broad "Who is X?" query: prefer non-nickname property & relationship claims.
                score += 2.0 if cp.get("property") != "nickname" else 1.0
            # Mild preference for the primary matched anchor.
            score -= a_rank * 0.25
            scored_claims.append((score, owner_label, cp))

    # Cross-card fallback for descriptive/unnamed-entity queries (works with or without direct anchors).
    q_all_words = _content_words(question)
    if len(q_all_words) >= 2:
        cross_hits: list[tuple[float, str, dict[str, Any]]] = []
        for eid, card in cards_by_id.items():
            if eid in anchor_set:
                continue
            owner_label = card["name"]
            owner_words = _content_words(f"{owner_label} {' '.join(card.get('aliases') or [])}")
            for cid in card.get("claim_ids") or []:
                if cid in seen_cids or cid not in claims_map:
                    continue
                raw_c = claims_map[cid]
                c_text = " ".join([
                    str(raw_c.get("value") or ""),
                    str((raw_c.get("support_assessment") or {}).get("reason") or ""),
                    str((raw_c.get("time") or {}).get("text") or ""),
                ])
                sc = _stem_overlap(q_all_words, owner_words | _content_words(c_text))
                if sc >= 7.5:
                    cross_hits.append((sc, owner_label, claim_payload(data, raw_c)))
        cross_hits.sort(key=lambda item: item[0], reverse=True)
        for sc, owner_label, cp in cross_hits[:4]:
            if cp["id"] not in seen_cids:
                seen_cids.add(cp["id"])
                scored_claims.append((sc + 1.0, owner_label, cp))

    if not scored_claims:
        record_entity_lookup(index_ids=anchors, provenance={}, started=started, status="empty")
        return {"lines": [], "passages": [], "entity_ids": anchors}

    scored_claims.sort(key=lambda item: item[0], reverse=True)

    # Select top claims, ensuring topic/entity diversity for broad identity questions and alias completeness.
    max_claims = 8 if wants_aliases else 6
    selected: list[tuple[str, dict[str, Any]]] = []
    if not q_non_name:
        # Ensure each matched anchor contributes at least one leading claim before filling remaining slots.
        covered_owners: set[str] = set()
        seen_props: set[tuple[str, str]] = set()
        for sc, owner_label, cp in scored_claims:
            if owner_label not in covered_owners:
                selected.append((owner_label, cp))
                covered_owners.add(owner_label)
                seen_props.add((owner_label, str(cp.get("property") or cp.get("kind"))))
            if len(selected) >= max_claims:
                break
        if len(selected) < max_claims:
            chosen_ids = {cp["id"] for _, cp in selected}
            for sc, owner_label, cp in scored_claims:
                if cp["id"] in chosen_ids:
                    continue
                pk = (owner_label, str(cp.get("property") or cp.get("kind")))
                if pk not in seen_props or len(selected) < 4:
                    selected.append((owner_label, cp))
                    chosen_ids.add(cp["id"])
                    seen_props.add(pk)
                if len(selected) >= max_claims:
                    break
    else:
        for sc, owner_label, cp in scored_claims:
            if sc <= 0.5 and len(selected) >= 2:
                break
            selected.append((owner_label, cp))
            if len(selected) >= max_claims:
                break

    selected_claims = [cp for _, cp in selected]
    lines = [_format_entity_claim_line(owner_label, cp, entities) for owner_label, cp in selected]
    # Add concise canonical/alias summary header for each anchored entity when aliases exist.
    header_lines: list[str] = []
    for eid in anchors[:2]:
        card = cards_by_id.get(eid)
        if card and card.get("aliases"):
            al_str = ", ".join((card.get("aliases") or [])[:6])
            header_lines.append(f"- Entity {card['name']} ({(card.get('types') or ['entity'])[0]}) — aliases: {al_str}")
    all_lines = header_lines + lines

    provenance = {c["id"]: list(c["support_passage_ids"]) for c in selected_claims}
    record_entity_lookup(
        index_ids=[*anchors, *provenance.keys()],
        provenance=provenance,
        started=started,
        status="success" if all_lines else "empty",
    )
    if selected_claims:
        remember_support(state, selected_claims, data)

    # Round-robin primary support passage per claim first so every top claim's evidence is shown.
    support_pids_ordered: list[str] = []
    for depth in range(3):
        for cp in selected_claims:
            spids = cp.get("support_passage_ids") or []
            if depth < len(spids) and spids[depth] not in support_pids_ordered:
                support_pids_ordered.append(spids[depth])
    support_pids = support_pids_ordered[:6]
    passages = _load_passages_by_ids(state.collection, support_pids, access_kind="entity_support_read")
    return {"lines": all_lines, "passages": passages, "entity_ids": anchors}


@lru_cache(maxsize=4)
def _load_teacher_events_cached(path: str) -> list[dict[str, Any]]:
    raw = json.loads(Path(path).read_text(encoding="utf-8"))
    events = raw if isinstance(raw, list) else (raw.get("events") or [])
    return [ev for ev in events if isinstance(ev, dict) and ev.get("fact") and ev.get("members")]


def teacher_events_prefill_bundle(state: Any) -> dict[str, Any]:
    """Rank audited Teacher Extracted Events against the question and load their grounded passages."""
    path = getattr(state.config, "teacher_events_path", None)
    if not path or not Path(path).exists():
        return {"lines": [], "passages": []}

    started = time.perf_counter()
    resolved_path = str(Path(path).resolve())
    events = _load_teacher_events_cached(resolved_path)
    question = state.question
    q_words = _content_words(question)
    is_temporal = bool(_TEMPORAL_CUE_RE.search(question))
    broad_mode = bool(getattr(getattr(state, "settings", None), "teacher_events_broad_prefill", False))

    if not q_words and not (broad_mode and is_temporal):
        if broad_mode:
            record_access(
                index_id=f"teacher_events:{Path(path).name}",
                access_method="teacher_events_lookup",
                access_kind="in_memory_lookup",
                status="empty",
                started=started,
                ended=time.perf_counter(),
            )
        return {"lines": [], "passages": []}

    cos_scores: list[float] = []
    if broad_mode and q_words and events:
        ev_texts = [f"{ev.get('fact') or ''} ({', '.join(ev.get('people') or [])})" for ev in events]
        cos_scores = _semantic_scores_for_texts(f"events:{resolved_path}", ev_texts, state, question)

    scored: list[tuple[float, int, dict[str, Any]]] = []
    lex_threshold = 3.5 if is_temporal else 5.0
    sem_floor = 0.44 if is_temporal else 0.50
    for idx, ev in enumerate(events):
        fact_words = _content_words(ev.get("fact") or "")
        people_words = _content_words(" ".join(ev.get("people") or []))
        lex = (_stem_overlap(q_words, fact_words) + 0.75 * _stem_overlap(q_words, people_words)) if q_words else 0.0
        cos = cos_scores[idx] if idx < len(cos_scores) else 0.0
        if lex >= lex_threshold:
            scored.append((lex + (cos * 4.0 if broad_mode else 0.0), idx, ev))
        elif broad_mode and cos >= sem_floor:
            people_bonus = 1.0 if (q_words and (q_words & people_words)) else 0.0
            scored.append((cos * 8.0 + lex + people_bonus, idx, ev))

    if not scored and broad_mode and is_temporal and events and len(q_words) <= 2 and not _BOOK_WORD_RE.search(question):
        step = max(1, len(events) // 6)
        scored = [(1.0, idx, events[idx]) for idx in range(0, len(events), step)][:6]

    if not scored:
        record_access(
            index_id=f"teacher_events:{Path(path).name}",
            access_method="teacher_events_lookup",
            access_kind="in_memory_lookup",
            status="empty",
            started=started,
            ended=time.perf_counter(),
        )
        return {"lines": [], "passages": []}

    max_events = 6 if (broad_mode and is_temporal) else 4
    scored.sort(key=lambda item: (-item[0], item[1]))
    top = sorted(scored[:max_events], key=lambda item: item[1])  # chronological order!
    lines: list[str] = []
    pids: list[str] = []
    prov: dict[str, list[str]] = {}
    for _sc, idx, ev in top:
        members = [str(m) for m in (ev.get("members") or []) if m]
        pids.extend(members)
        prov[f"event:{idx + 1}"] = members
        pid_str = ",".join(m[:8] for m in members[:2])
        lines.append(f"- [{pid_str}] (Event #{idx + 1}) {ev['fact']}")

    ev_access = record_access(
        index_id=f"teacher_events:{Path(path).name}",
        access_method="teacher_events_lookup",
        access_kind="in_memory_lookup",
        returned_index_ids=list(prov.keys()),
        returned_passage_ids=list(dict.fromkeys(pids)),
        provenance=prov,
        cache_status="memory_hit",
        status="success",
        started=started,
        ended=time.perf_counter(),
    )
    parent_id = ev_access["access_id"] if ev_access else None
    with access_parent(parent_id):
        passages = _load_passages_by_ids(state.collection, pids[:5 if (broad_mode and is_temporal) else 4], access_kind="teacher_event_support_read")
    if passages:
        state.remember(passages, query=question)
    return {"lines": lines, "passages": passages}


@lru_cache(maxsize=4)
def _load_teacher_hierarchy_cached(path: str) -> dict[str, Any]:
    return json.loads(Path(path).read_text(encoding="utf-8"))


@lru_cache(maxsize=8)
def _cached_text_vectors(cache_key: str, texts: tuple[str, ...], model_name: str, revision: str | None) -> tuple[tuple[float, ...], ...]:
    """Embed a small in-memory index catalog once per (artifact, embedding model) and unit-normalize."""
    if not texts:
        return ()
    from app.models.retrieval import embedder
    import math

    raw = embedder(model_name, revision).encode(list(texts), show_progress_bar=False)
    vectors: list[tuple[float, ...]] = []
    for vec in raw:
        vals = [float(x) for x in vec]
        norm = math.sqrt(sum(x * x for x in vals)) or 1.0
        vectors.append(tuple(x / norm for x in vals))
    return tuple(vectors)


def _semantic_scores_for_texts(cache_key: str, texts: list[str], state: Any, query: str) -> list[float]:
    """Compute cosine similarities between the question embedding and cached artifact texts."""
    if not texts or not (query or "").strip():
        return []
    try:
        import math
        from app.agent.tools.search import _encode_query_for_state

        model_name = state.config.embedding_model.name
        revision = state.config.embedding_model.revision
        q_raw = _encode_query_for_state(state, query)
        q_vals = [float(x) for x in q_raw]
        q_norm = math.sqrt(sum(x * x for x in q_vals)) or 1.0
        q_unit = [x / q_norm for x in q_vals]
        item_vecs = _cached_text_vectors(cache_key, tuple(texts), model_name, revision)
        return [sum(a * b for a, b in zip(q_unit, v)) for v in item_vecs]
    except Exception:
        return []


def _collect_doc_support_pids(doc: dict[str, Any], *, limit: int = 4) -> list[str]:
    pids: list[str] = list(doc.get("members") or [])
    for rv in doc.get("reversals") or []:
        pids.extend((rv.get("resolution_members") or [])[:1])
    for sp in doc.get("subplots") or []:
        pids.extend((sp.get("members") or [])[:1])
    chapters = doc.get("chapters") or []
    step = max(1, len(chapters) // 4) if chapters else 1
    for ch in chapters[::step]:
        pids.extend((ch.get("members") or [])[:1])
    return list(dict.fromkeys(str(pid) for pid in pids if pid))[:limit]


def _flatten_hierarchy_nodes(hierarchy: dict[str, Any]) -> list[dict[str, Any]]:
    nodes: list[dict[str, Any]] = []
    main = hierarchy.get("corpus_main_plotline")
    if isinstance(main, dict) and main.get("summary"):
        nodes.append({
            "id": "corpus:main",
            "kind": "corpus_main",
            "label": f"Corpus Main Plotline ({main.get('title') or ''})",
            "text": main["summary"],
            "members": list(main.get("members") or []),
            "doc_index": None,
        })
    for idx, sp in enumerate(hierarchy.get("corpus_subplots") or []):
        if isinstance(sp, dict) and sp.get("summary"):
            nodes.append({
                "id": f"corpus:subplot:{idx}",
                "kind": "corpus_subplot",
                "label": f"Corpus Subplot: {sp.get('title') or idx + 1}",
                "text": sp["summary"],
                "members": list(sp.get("members") or []),
                "doc_index": None,
            })
    for idx, rv in enumerate(hierarchy.get("corpus_reversals") or []):
        if isinstance(rv, dict) and rv.get("reality"):
            members = list(dict.fromkeys([
                *(rv.get("resolution_members") or []),
                *(rv.get("premise_members") or []),
                *(rv.get("members") or []),
            ]))
            nodes.append({
                "id": f"corpus:reversal:{idx}",
                "kind": "reversal",
                "label": f"Plot Reversal: {rv.get('title') or idx + 1}",
                "text": f"Initial assumption: {rv.get('premise') or ''} | True reality: {rv.get('reality') or ''}",
                "members": members,
                "doc_index": None,
            })
    for d_idx, doc in enumerate(hierarchy.get("documents") or []):
        if not isinstance(doc, dict):
            continue
        title = str(doc.get("title") or f"Document {d_idx + 1}")
        if doc.get("summary"):
            nodes.append({
                "id": f"doc:{d_idx}:summary",
                "kind": "document_summary",
                "label": f"Document {d_idx + 1} Summary ({title})",
                "text": doc["summary"],
                "members": list(doc.get("members") or []),
                "doc_index": d_idx,
                "doc_title": title,
            })
        dmain = doc.get("main_plotline")
        if isinstance(dmain, dict) and dmain.get("summary"):
            nodes.append({
                "id": f"doc:{d_idx}:main",
                "kind": "document_main",
                "label": f"Document {d_idx + 1} Main Plotline ({dmain.get('title') or title})",
                "text": dmain["summary"],
                "members": list(dmain.get("members") or []),
                "doc_index": d_idx,
                "doc_title": title,
            })
        for s_idx, sp in enumerate(doc.get("subplots") or []):
            if isinstance(sp, dict) and sp.get("summary"):
                nodes.append({
                    "id": f"doc:{d_idx}:subplot:{s_idx}",
                    "kind": "document_subplot",
                    "label": f"{title} Subplot: {sp.get('title') or s_idx + 1}",
                    "text": sp["summary"],
                    "members": list(sp.get("members") or []),
                    "doc_index": d_idx,
                    "doc_title": title,
                })
        for r_idx, rv in enumerate(doc.get("reversals") or []):
            if isinstance(rv, dict) and rv.get("reality"):
                members = list(dict.fromkeys([
                    *(rv.get("resolution_members") or []),
                    *(rv.get("premise_members") or []),
                    *(rv.get("members") or []),
                ]))
                nodes.append({
                    "id": f"doc:{d_idx}:reversal:{r_idx}",
                    "kind": "reversal",
                    "label": f"{title} Reversal: {rv.get('title') or r_idx + 1}",
                    "text": f"Initial assumption: {rv.get('premise') or ''} | True reality: {rv.get('reality') or ''}",
                    "members": members,
                    "doc_index": d_idx,
                    "doc_title": title,
                })
        for c_idx, ch in enumerate(doc.get("chapters") or []):
            if isinstance(ch, dict) and ch.get("summary"):
                ch_members = list(ch.get("members") or [])
                if not ch_members:
                    for sc in ch.get("scenes") or []:
                        if isinstance(sc, dict):
                            ch_members.extend(sc.get("members") or [])
                nodes.append({
                    "id": f"doc:{d_idx}:ch:{c_idx}",
                    "kind": "chapter",
                    "label": f"{title} — {ch.get('title') or f'Chapter {c_idx + 1}'}",
                    "text": ch["summary"],
                    "members": list(dict.fromkeys(ch_members))[:4],
                    "doc_index": d_idx,
                    "doc_title": title,
                })
    return nodes


def teacher_hierarchy_prefill_bundle(state: Any, *, weak_retrieval: bool = False) -> dict[str, Any]:
    """Retrieve matching macro summaries, reversals, or ordinal book summaries from Teacher hierarchy.json."""
    path = getattr(state.config, "teacher_hierarchy_path", None)
    if not path or not Path(path).exists():
        return {"lines": [], "passages": []}

    started = time.perf_counter()
    resolved_path = str(Path(path).resolve())
    hierarchy = _load_teacher_hierarchy_cached(resolved_path)
    nodes = _flatten_hierarchy_nodes(hierarchy)
    question = state.question
    q_words = _content_words(question)
    wants_summary = bool(_SUMMARY_CUE_RE.search(question))
    wants_truth = bool(_TRUTH_CUE_RE.search(question))
    broad_mode = bool(getattr(getattr(state, "settings", None), "teacher_hierarchy_broad_prefill", False))

    selected: list[dict[str, Any]] = []

    is_explicit_overview = False

    # Case 1: Explicit ordinal document summary ("summary of the first book", "what is book 2 about?").
    if wants_summary and _BOOK_WORD_RE.search(question):
        target_doc_idx = None
        for idx, pat in _ORDINAL_PATTERNS:
            if pat.search(question):
                target_doc_idx = idx
                break
        if target_doc_idx is not None:
            for node in nodes:
                if node.get("doc_index") == target_doc_idx and node["kind"] in ("document_summary", "document_main"):
                    selected.append(node)
            # Also collect representative grounded passages from that document's chapters/reversals so citations work!
            if selected:
                is_explicit_overview = True
                docs = hierarchy.get("documents") or []
                if 0 <= target_doc_idx < len(docs):
                    extra_pids = _collect_doc_support_pids(docs[target_doc_idx], limit=6)
                    selected[0] = {
                        **selected[0],
                        "members": list(dict.fromkeys([*selected[0].get("members", []), *extra_pids]))[:6],
                    }

    # Case 2: Score reversals, plotlines, subplots, and chapters against question content words.
    if not selected and q_words:
        scored: list[tuple[float, dict[str, Any]]] = []
        for node in nodes:
            node_words = _content_words(f"{node['label']} {node['text']}")
            sc = _stem_overlap(q_words, node_words)
            if node["kind"] == "reversal" and wants_truth and sc >= 4.5:
                sc += 3.5
            elif node["kind"] in ("document_summary", "document_main", "corpus_main") and wants_summary:
                sc += 2.0
            threshold = 5.5 if node["kind"] == "reversal" else (6.5 if node["kind"] != "chapter" else 8.0)
            if sc >= threshold:
                scored.append((sc, node))
        scored.sort(key=lambda item: item[0], reverse=True)
        seen_texts: set[str] = set()
        for _sc, node in scored:
            sig = node["text"][:80].casefold()
            if sig in seen_texts:
                continue
            seen_texts.add(sig)
            selected.append(node)
            if len(selected) >= 2:
                break

    # Case 2b (broad_mode): Semantic matching over hierarchy nodes for paraphrased questions.
    if not selected and broad_mode and q_words:
        node_texts = [f"{n['label']}: {n['text'][:400]}" for n in nodes]
        cos_scores = _semantic_scores_for_texts(f"hierarchy:{resolved_path}", node_texts, state, question)
        if cos_scores:
            sem_scored: list[tuple[float, dict[str, Any]]] = []
            for cos, node in zip(cos_scores, nodes):
                adj = cos
                if node["kind"] == "reversal" and wants_truth:
                    adj += 0.04
                elif node["kind"] in ("corpus_main", "document_summary", "document_main") and wants_summary:
                    adj += 0.04
                floor = 0.44 if (wants_summary and node["kind"] in ("corpus_main", "document_summary", "document_main")) else 0.52
                if adj >= floor:
                    sem_scored.append((adj, node))
            sem_scored.sort(key=lambda item: item[0], reverse=True)
            seen_texts = set()
            for _sc, node in sem_scored:
                sig = node["text"][:80].casefold()
                if sig in seen_texts:
                    continue
                seen_texts.add(sig)
                selected.append(node)
                if len(selected) >= 2:
                    break

    # Case 3 (broad_mode): Corpus/document overview fallback for genuinely underspecified or corpus-wide overview queries.
    if not selected and broad_mode and (
        not q_words
        or (wants_summary and not _BOOK_WORD_RE.search(question) and len(q_words) <= 2 and weak_retrieval)
    ):
        docs = hierarchy.get("documents") or []
        for node in nodes:
            if node["kind"] == "corpus_main":
                selected.append(node)
                break
        for node in nodes:
            if node["kind"] == "document_summary":
                d_idx = node.get("doc_index")
                extra_pids = _collect_doc_support_pids(docs[d_idx], limit=2) if (d_idx is not None and 0 <= d_idx < len(docs)) else []
                selected.append({
                    **node,
                    "members": list(dict.fromkeys([*node.get("members", []), *extra_pids]))[:3],
                })
                if len(selected) >= 5:
                    break

    if not selected:
        record_access(
            index_id=f"teacher_hierarchy:{Path(path).name}",
            access_method="teacher_hierarchy_lookup",
            access_kind="in_memory_lookup",
            status="empty",
            started=started,
            ended=time.perf_counter(),
        )
        return {"lines": [], "passages": []}

    lines: list[str] = []
    pids: list[str] = []
    prov: dict[str, list[str]] = {}
    summary_char_cap = 1100 if (broad_mode and is_explicit_overview and len(selected) <= 2) else 550
    for node in selected:
        members = [str(m) for m in (node.get("members") or []) if m]
        pids.extend(members)
        prov[node["id"]] = members
        pid_str = ",".join(m[:8] for m in members[:3])
        prefix = f"[{pid_str}] " if pid_str else ""
        cap = summary_char_cap if node["kind"] in ("corpus_main", "document_summary", "document_main") else 550
        lines.append(f"- {prefix}{node['label']}: {node['text'][:cap]}")

    h_access = record_access(
        index_id=f"teacher_hierarchy:{Path(path).name}",
        access_method="teacher_hierarchy_lookup",
        access_kind="in_memory_lookup",
        returned_index_ids=list(prov.keys()),
        returned_passage_ids=list(dict.fromkeys(pids)),
        provenance=prov,
        cache_status="memory_hit",
        status="success",
        started=started,
        ended=time.perf_counter(),
    )
    parent_id = h_access["access_id"] if h_access else None
    with access_parent(parent_id):
        passages = _load_passages_by_ids(state.collection, pids[:5], access_kind="teacher_hierarchy_support_read")
    if passages:
        state.remember(passages, query=question)
    return {"lines": lines, "passages": passages}


def tool_get_summary(state: Any, args: dict[str, Any]) -> dict[str, Any]:
    """Corpus-agnostic agent tool to read corpus, document, subplot, reversal, or chapter summaries."""
    path = getattr(state.config, "teacher_hierarchy_path", None)
    if not path or not Path(path).exists():
        return {"error": "hierarchical summary index is not configured for this corpus"}

    started = time.perf_counter()
    resolved_path = str(Path(path).resolve())
    hierarchy = _load_teacher_hierarchy_cached(resolved_path)
    nodes = _flatten_hierarchy_nodes(hierarchy)
    docs = hierarchy.get("documents") or []

    scope = str(args.get("scope") or "corpus").strip().casefold()
    query = str(args.get("query") or "").strip()
    if scope not in {"corpus", "document", "subplots", "reversals", "chapters"}:
        scope = "corpus"

    selected: list[dict[str, Any]] = []
    if scope == "corpus":
        for node in nodes:
            if node["kind"] == "corpus_main":
                selected.append(node)
                break
        for node in nodes:
            if node["kind"] == "document_summary":
                d_idx = node.get("doc_index")
                extra_pids = _collect_doc_support_pids(docs[d_idx], limit=2) if (d_idx is not None and 0 <= d_idx < len(docs)) else []
                selected.append({
                    **node,
                    "members": list(dict.fromkeys([*node.get("members", []), *extra_pids]))[:3],
                })
                if len(selected) >= 5:
                    break
    elif scope == "document":
        doc_nodes = [n for n in nodes if n["kind"] in ("document_summary", "document_main")]
        target_doc_idx = None
        if query:
            for idx, pat in _ORDINAL_PATTERNS:
                if pat.search(query) or query.strip() == str(idx + 1):
                    target_doc_idx = idx
                    break
            if target_doc_idx is None:
                q_low = query.casefold()
                for d_idx, doc in enumerate(docs):
                    title = str(doc.get("title") or "").casefold()
                    if title and (q_low in title or title in q_low):
                        target_doc_idx = d_idx
                        break
        if target_doc_idx is not None:
            for node in doc_nodes:
                if node.get("doc_index") == target_doc_idx:
                    extra_pids = _collect_doc_support_pids(docs[target_doc_idx], limit=5) if 0 <= target_doc_idx < len(docs) else []
                    selected.append({
                        **node,
                        "members": list(dict.fromkeys([*node.get("members", []), *extra_pids]))[:5],
                    })
        else:
            for node in nodes:
                if node["kind"] == "document_summary":
                    d_idx = node.get("doc_index")
                    extra_pids = _collect_doc_support_pids(docs[d_idx], limit=2) if (d_idx is not None and 0 <= d_idx < len(docs)) else []
                    selected.append({
                        **node,
                        "members": list(dict.fromkeys([*node.get("members", []), *extra_pids]))[:3],
                    })
    else:
        kind_map = {
            "subplots": ("corpus_subplot", "document_subplot"),
            "reversals": ("reversal",),
            "chapters": ("chapter",),
        }
        pool = [n for n in nodes if n["kind"] in kind_map[scope]]
        if query and pool:
            q_words = _content_words(query)
            cos_scores = _semantic_scores_for_texts(
                f"hierarchy:{resolved_path}:{scope}",
                [f"{n['label']}: {n['text'][:400]}" for n in pool],
                state,
                query,
            )
            ranked: list[tuple[float, dict[str, Any]]] = []
            for idx, node in enumerate(pool):
                kw = _stem_overlap(q_words, _content_words(f"{node['label']} {node['text']}")) if q_words else 0.0
                cos = cos_scores[idx] if idx < len(cos_scores) else 0.0
                ranked.append((kw + cos * 6.0, node))
            ranked.sort(key=lambda item: item[0], reverse=True)
            selected = [n for _sc, n in ranked[:4]]
        else:
            selected = pool[:5]

    pids: list[str] = []
    prov: dict[str, list[str]] = {}
    items: list[dict[str, Any]] = []
    cap = 1100 if (scope == "document" and len(selected) <= 2) else 550
    for node in selected:
        members = [str(m) for m in (node.get("members") or []) if m]
        pids.extend(members)
        prov[node["id"]] = members
        items.append({
            "id": node["id"],
            "label": node["label"],
            "summary": node["text"][:cap],
            "passage_ids": [m[:8] for m in members[:3]],
        })

    h_access = record_access(
        index_id=f"teacher_hierarchy:{Path(path).name}",
        access_method="teacher_hierarchy_tool",
        access_kind="in_memory_lookup",
        returned_index_ids=list(prov.keys()),
        returned_passage_ids=list(dict.fromkeys(pids)),
        provenance=prov,
        cache_status="memory_hit",
        status="success" if items else "empty",
        started=started,
        ended=time.perf_counter(),
    )
    parent_id = h_access["access_id"] if h_access else None
    with access_parent(parent_id):
        passages = _load_passages_by_ids(state.collection, pids[:5], access_kind="teacher_hierarchy_support_read")
    if passages:
        state.remember(passages, query=query or state.question)
    return {
        "scope": scope,
        "query": query,
        "summaries": items,
        "passages": [
            {"id": str(row["id"])[:8], "book": row.get("book"), "chapter": row.get("chapter"), "text": str(row.get("text") or "")[:320]}
            for row in passages
        ],
    }


def tool_search_timeline(state: Any, args: dict[str, Any]) -> dict[str, Any]:
    """Corpus-agnostic agent tool to query chronological extracted events by topic or people."""
    path = getattr(state.config, "teacher_events_path", None)
    if not path or not Path(path).exists():
        return {"error": "timeline events index is not configured for this corpus"}

    started = time.perf_counter()
    resolved_path = str(Path(path).resolve())
    events = _load_teacher_events_cached(resolved_path)
    query = str(args.get("query") or "").strip()
    raw_people = args.get("people") or []
    if isinstance(raw_people, str):
        raw_people = [raw_people]
    people = [str(p).strip().casefold() for p in raw_people if str(p).strip()]
    try:
        limit = max(1, min(12, int(args.get("limit") or 6)))
    except Exception:
        limit = 6

    pool: list[tuple[int, dict[str, Any]]] = list(enumerate(events))
    if people:
        filtered = [
            (idx, ev) for idx, ev in pool
            if any(
                p in " ".join(ev.get("people") or []).casefold() or p in (ev.get("fact") or "").casefold()
                for p in people
            )
        ]
        if filtered:
            pool = filtered

    if query and pool:
        q_words = _content_words(query)
        cos_scores = _semantic_scores_for_texts(
            f"events:{resolved_path}:tool",
            [f"{ev.get('fact') or ''} ({', '.join(ev.get('people') or [])})" for _idx, ev in pool],
            state,
            query,
        )
        ranked: list[tuple[float, int, dict[str, Any]]] = []
        for pos, (idx, ev) in enumerate(pool):
            lex = (
                _stem_overlap(q_words, _content_words(ev.get("fact") or ""))
                + 0.75 * _stem_overlap(q_words, _content_words(" ".join(ev.get("people") or [])))
            ) if q_words else 0.0
            cos = cos_scores[pos] if pos < len(cos_scores) else 0.0
            ranked.append((lex + cos * 6.0, idx, ev))
        ranked.sort(key=lambda item: (-item[0], item[1]))
        chosen = sorted([(idx, ev) for _sc, idx, ev in ranked[:limit]], key=lambda item: item[0])
    elif len(pool) > limit:
        step = max(1, len(pool) // limit)
        chosen = [pool[i] for i in range(0, len(pool), step)][:limit]
    else:
        chosen = pool[:limit]

    pids: list[str] = []
    prov: dict[str, list[str]] = {}
    items: list[dict[str, Any]] = []
    for idx, ev in chosen:
        members = [str(m) for m in (ev.get("members") or []) if m]
        pids.extend(members)
        prov[f"event:{idx + 1}"] = members
        items.append({
            "event_num": idx + 1,
            "fact": ev.get("fact") or "",
            "people": list(ev.get("people") or []),
            "passage_ids": [m[:8] for m in members[:2]],
        })

    ev_access = record_access(
        index_id=f"teacher_events:{Path(path).name}",
        access_method="teacher_events_tool",
        access_kind="in_memory_lookup",
        returned_index_ids=list(prov.keys()),
        returned_passage_ids=list(dict.fromkeys(pids)),
        provenance=prov,
        cache_status="memory_hit",
        status="success" if items else "empty",
        started=started,
        ended=time.perf_counter(),
    )
    parent_id = ev_access["access_id"] if ev_access else None
    with access_parent(parent_id):
        passages = _load_passages_by_ids(state.collection, pids[:5], access_kind="teacher_event_support_read")
    if passages:
        state.remember(passages, query=query or state.question)
    return {
        "query": query,
        "people": people,
        "events": items,
        "passages": [
            {"id": str(row["id"])[:8], "book": row.get("book"), "chapter": row.get("chapter"), "text": str(row.get("text") or "")[:320]}
            for row in passages
        ],
    }
