"""Opt-in latency optimization helpers kept outside released instruction fingerprints."""
from __future__ import annotations

from app.agent.protocol import _parse_text_tool
from app.agent.state import AgentRuntime, AgentState, ExecutionState
from app.models.agent import _tracked_agent_chat
from typing import Any
import json
import re


_FINAL_TURN_WARNING = (
    "Final turn: this is your last step. Do not run more searches. "
    "Reply directly in plain text (do NOT call submit_answer unless the books do not contain the answer at all). "
    "Write a concise, complete answer (1-2 short paragraphs covering every part of the question, key people, and full "
    "sequence of events) from the evidence already gathered, citing supporting 8-character passage IDs in square brackets "
    "[xxxxxxxx]. Only if the passages do not contain the answer, call submit_answer saying so with no passage_ids."
)

_PRESERVE_CACHE_BUDGET_PROMPT = (
    "You have reached the step limit. Reply in plain text ONLY — do NOT call submit_answer or any other tool. "
    "Answer concisely (1-2 short paragraphs) while covering every part of the question, key people, and full sequence "
    "of events from the evidence in the conversation, citing 8-character passage IDs in square brackets [xxxxxxxx]. "
    "If the evidence does not answer the question, say so."
)

_FINAL_TURN_WARNING_NATIVE = (
    "Final turn: this is your last step. Do not run more searches. "
    "Reply directly in plain text. "
    "Write a concise, complete answer (1-2 short paragraphs covering every part of the question, key people, and full "
    "sequence of events) from the evidence already gathered, citing supporting 8-character passage IDs in square brackets "
    "[xxxxxxxx]. If the passages do not contain the answer at all, say only that the source texts do not contain this "
    "information without citing unrelated passage IDs."
)

_PRESERVE_CACHE_BUDGET_PROMPT_NATIVE = (
    "You have reached the step limit. Reply in plain text ONLY — do NOT call any tool. "
    "Answer concisely (1-2 short paragraphs) while covering every part of the question, key people, and full sequence "
    "of events from the evidence in the conversation, citing 8-character passage IDs in square brackets [xxxxxxxx]. "
    "If the evidence does not answer the question, say so."
)

_TOOL_SCHEMA_TOKEN_ESTIMATE = 2200


def maybe_append_final_turn_warning(state: ExecutionState) -> None:
    """Append a KV-cache-friendly reminder on the last allowed model turn."""
    if not state.settings.final_turn_warning:
        return
    if state.settings.max_turns <= 1 or state.turns != state.settings.max_turns:
        return
    warning = (_FINAL_TURN_WARNING_NATIVE
               if getattr(state.settings, "native_plain_text_answers", False)
               else _FINAL_TURN_WARNING)
    if state.messages and state.messages[-1].get("content") == warning:
        return
    state.messages.append({"role": "user", "content": warning})


def is_final_turn_submission_bypass(state: AgentState) -> bool:
    """Allow answering on the final turn without failing min_tool_calls."""
    return (
        state.settings.final_turn_warning
        and state.settings.max_turns > 0
        and state.turns >= state.settings.max_turns
    )


def final_turn_chat_kwargs(state: AgentState) -> dict[str, Any]:
    """Keep final-turn answers concise without altering earlier tool-selection turns."""
    if (
        state.settings.final_turn_warning
        and state.settings.max_turns > 1
        and state.turns == state.settings.max_turns
    ):
        return {"num_predict": min(state.settings.num_predict, 550)}
    return {}


def _extract_budget_reply(state: AgentState, reply: dict[str, Any]) -> tuple[str, list[str]]:
    """Extract answer text and valid 8-char passage ids from text or a submit_answer tool call."""
    message = reply.get("message") or {}
    content = (message.get("content") or "").strip()
    calls = list(message.get("tool_calls") or [])
    if not calls and content:
        parsed = _parse_text_tool(content)
        if parsed:
            calls = [{"function": {"name": parsed[0], "arguments": parsed[1]}}]

    for call in calls:
        function = call.get("function") or {}
        if str(function.get("name") or "") != "submit_answer":
            continue
        arguments = function.get("arguments") or {}
        if isinstance(arguments, str):
            try:
                arguments = json.loads(arguments)
            except ValueError:
                arguments = {}
        if not isinstance(arguments, dict):
            continue
        answer = str(arguments.get("answer") or "").strip()
        if not answer:
            continue
        raw_ids = arguments.get("passage_ids") or []
        if isinstance(raw_ids, str):
            raw_ids = re.split(r"[\s,]+", raw_ids)
        ids: list[str] = []
        for wanted in raw_ids:
            short = str(wanted).strip().strip("[]")[:8].casefold()
            if short in state.evidence and short not in ids:
                ids.append(short)
        for cited in re.findall(r"\[([0-9a-fA-F]{8})\]", answer):
            short = cited.casefold()
            if short in state.evidence and short not in ids:
                ids.append(short)
        return answer, ids

    ids = [
        short.casefold()
        for short in re.findall(r"\[([0-9a-fA-F]{8})\]", content)
        if short.casefold() in state.evidence
    ]
    return content, list(dict.fromkeys(ids))


def _estimated_prompt_tokens(state: AgentState, messages: list[dict[str, Any]]) -> int:
    details = (state.usage or {}).get("call_details") or []
    last_prompt = next(
        (int(d.get("prompt_tokens") or 0) for d in reversed(details)
         if d.get("purpose") == "tool selection and answer" and d.get("prompt_tokens")),
        0,
    )
    if last_prompt > 0:
        # Approximate growth from messages appended since the last turn (tail assistant + tool replies).
        tail_chars = sum(len(str(m.get("content") or "")) for m in messages[-4:])
        return last_prompt + tail_chars // 4 + 120
    chars = sum(len(str(m.get("content") or "")) for m in messages)
    return chars // 4 + _TOOL_SCHEMA_TOKEN_ESTIMATE


def draft_budget_answer_with_mode(
    state: ExecutionState, runtime: AgentRuntime
) -> tuple[str, list[str]]:
    """Draft a budget-exit answer according to state.settings.budget_handoff_mode."""
    from app.agent.submission import _synthesize, draft_budget_answer
    mode = state.settings.budget_handoff_mode
    if mode == "legacy":
        return draft_budget_answer(state, state.messages)

    if mode == "synthesize":
        synthesized = _synthesize(state)
        if synthesized:
            return synthesized
        return draft_budget_answer(state, state.messages)

    # Keep append-only messages. Released pipelines also retain tool schemas for
    # KV-cache reuse; the draft omits them to make this a terminal answer request.
    final_messages = [dict(message) for message in state.messages]
    budget_prompt = (_PRESERVE_CACHE_BUDGET_PROMPT_NATIVE
                     if getattr(state.settings, "native_plain_text_answers", False)
                     else _PRESERVE_CACHE_BUDGET_PROMPT)
    final_messages.append({"role": "user", "content": budget_prompt})
    tools = None if state.settings.tool_free_budget_answer else runtime.tool_specs or None
    reply = _tracked_agent_chat(
        state, final_messages, tools, "forced answer",
        compact=False, num_predict=min(state.settings.num_predict, 550),
    )
    content, ids = _extract_budget_reply(state, reply)
    if not content and state.evidence:
        synthesized = _synthesize(state)
        if synthesized:
            return synthesized
    return content, ids


def compaction_budget_for(settings: Any) -> int | None:
    """Return an emergency-only compaction budget when KV-cache-preserving compaction is enabled."""
    if not getattr(settings, "preserve_kv_cache_compaction", False):
        return None
    return max(22000, int(getattr(settings, "context_length", 16384) * 3.1))


def tool_clip_limit_for(state: AgentState) -> int | None:
    """Bound individual tool payloads at append time to avoid mid-loop history mutation."""
    if not getattr(state.settings, "preserve_kv_cache_compaction", False):
        return None
    return 4500


def _seed_shown_from_prefill(state: AgentState) -> None:
    if state.shown_snippet_ids or state.shown_scene_ids:
        return
    for entry in state.trace:
        tool = entry.get("tool")
        if tool in {"initial scene probe", "index prefill"}:
            for pid in (entry.get("result_ids") or []):
                short = str(pid)[:8].casefold()
                if short:
                    state.shown_snippet_ids.add(short)
            if tool == "initial scene probe" and entry.get("scene_id"):
                state.shown_scene_ids.add(str(entry["scene_id"])[:8].casefold())


def _clip_text(text: str, limit: int | None) -> str:
    if limit is not None and len(text) > limit:
        return text[: max(0, limit - 1)] + "…"
    return text


def format_tool_message(state: AgentState, name: str, payload: Any) -> str:
    """Format tool outputs compactly and stub already-shown snippets when compact_tool_outputs is enabled."""
    from app.agent.protocol import _clip
    limit = tool_clip_limit_for(state)
    if not getattr(state.settings, "compact_tool_outputs", False) or not isinstance(payload, dict) or payload.get("error"):
        return _clip(payload, limit=limit)

    _seed_shown_from_prefill(state)
    if name in {"semantic_search", "keyword_search"}:
        hits = payload.get("hits")
        if not isinstance(hits, list):
            return _clip(payload, limit=limit)
        lines: list[str] = [f"query: {payload.get('query', '')}"]
        if not hits:
            lines.append(str(payload.get("note") or "no hits"))
            return _clip_text("\n".join(lines), limit)
        for hit in hits:
            pid = str(hit.get("id") or "")[:8].casefold()
            score = hit.get("score")
            score_s = f" ({score:.2f})" if isinstance(score, (int, float)) else ""
            if pid and (pid in state.shown_snippet_ids or pid in state.shown_full_ids):
                lines.append(f"[{pid}]{score_s} (already shown earlier)")
                continue
            if pid:
                state.shown_snippet_ids.add(pid)
            loc = " | ".join(str(x) for x in (hit.get("book"), hit.get("chapter"), f"p.{hit['paragraph']}" if hit.get("paragraph") is not None else "") if x)
            lines.append(f"[{pid}]{score_s} {loc}: {hit.get('text', '')}")
        if payload.get("note"):
            lines.append(f"note: {payload['note']}")
        return _clip_text("\n".join(lines), limit)

    if name == "read_passage" and isinstance(payload.get("passage"), dict):
        p = payload["passage"]
        pid = str(p.get("id") or "")[:8].casefold()
        loc = " | ".join(str(x) for x in (p.get("book"), p.get("chapter"), f"p.{p['paragraph']}" if p.get("paragraph") is not None else "") if x)
        lines = []
        if pid and pid in state.shown_full_ids:
            lines.append(f"[{pid}] {loc}: (full passage already shown earlier)")
        else:
            if pid:
                state.shown_full_ids.add(pid)
                state.shown_snippet_ids.add(pid)
            lines.append(f"[{pid}] {loc}: {p.get('text', '')}")
        for nb in (payload.get("neighbours") or []):
            nid = str(nb.get("id") or "")[:8].casefold()
            npara = f"p.{nb['paragraph']}" if nb.get("paragraph") is not None else ""
            if nid and nid in state.shown_full_ids:
                lines.append(f"  [{nid}] {npara}: (already shown in full)")
            else:
                if nid:
                    state.shown_snippet_ids.add(nid)
                lines.append(f"  [{nid}] {npara}: {nb.get('text', '')}")
        new_scenes = []
        for sc in (payload.get("scene_context") or []):
            sid = str(sc.get("scene_id") or "")[:8].casefold()
            if sid and sid in state.shown_scene_ids:
                continue
            if sid:
                state.shown_scene_ids.add(sid)
            new_scenes.append(f"scene[{sid}]: {sc.get('summary', '')}")
        if new_scenes:
            lines.extend(new_scenes)
        for eline in (payload.get("entity_context") or []):
            lines.append(str(eline))
        return _clip_text("\n".join(lines), limit)

    if name in {"search_scenes", "read_scene"}:
        if name == "search_scenes" and isinstance(payload.get("scenes"), list):
            lines = [f"scene query: {payload.get('query', '')}"]
            for sc in payload["scenes"]:
                sid = str(sc.get("scene_id") or "")[:8].casefold()
                if sid:
                    state.shown_scene_ids.add(sid)
                score = sc.get("score")
                score_s = f" ({score:.2f})" if isinstance(score, (int, float)) else ""
                lines.append(f"scene[{sid}]{score_s}: {sc.get('summary', '')}")
                for row in (sc.get("passages") or []):
                    rid = str(row.get("id") or "")[:8].casefold()
                    if rid and (rid in state.shown_snippet_ids or rid in state.shown_full_ids):
                        lines.append(f"  [{rid}] (already shown)")
                    else:
                        if rid:
                            state.shown_snippet_ids.add(rid)
                        lines.append(f"  [{rid}] {row.get('text', '')}")
            if payload.get("note"):
                lines.append(f"note: {payload['note']}")
            return _clip_text("\n".join(lines), limit)
        if name == "read_scene" and isinstance(payload.get("passages"), list):
            sid = str(payload.get("scene_id") or "")[:8].casefold()
            if sid:
                state.shown_scene_ids.add(sid)
            lines = [f"scene[{sid}]: {payload.get('summary', '')}"]
            for row in payload["passages"]:
                rid = str(row.get("id") or "")[:8].casefold()
                if rid:
                    state.shown_snippet_ids.add(rid)
                lines.append(f"  [{rid}] {row.get('text', '')}")
            return _clip_text("\n".join(lines), limit)

    if name == "entity_card" and payload.get("artifact_id"):
        lines = [f"entity: {payload.get('name', '')} ({', '.join(payload.get('types') or [])})"]
        if payload.get("aliases"):
            lines.append("aliases: " + ", ".join((payload.get("aliases") or [])[:8]))
        for claim in (payload.get("claims") or [])[:8]:
            pids = ",".join(str(pid)[:8] for pid in (claim.get("support_passage_ids") or [])[:2])
            prefix = f"[{pids}] " if pids else ""
            lines.append(f"- {prefix}{claim.get('text') or claim.get('value') or ''}")
        return _clip_text("\n".join(lines), limit)

    if name == "find_connections" and payload.get("artifact_id"):
        lines = [f"connections: {payload.get('person_a', '')} <-> {payload.get('person_b', '')}"]
        for row in (payload.get("facts") or [])[:8]:
            pids = ",".join(str(pid)[:8] for pid in (row.get("passage_ids") or [])[:2])
            prefix = f"[{pids}] " if pids else ""
            lines.append(f"- {prefix}{row.get('fact', '')}")
        if len(lines) == 1:
            lines.append("no direct entity-card claims found")
        return _clip_text("\n".join(lines), limit)

    if name == "get_summary" and isinstance(payload.get("summaries"), list):
        lines = [f"summaries ({payload.get('scope', 'corpus')}):"]
        for item in payload["summaries"]:
            pids = ",".join(item.get("passage_ids") or [])
            prefix = f"[{pids}] " if pids else ""
            lines.append(f"- {prefix}{item.get('label', '')}: {item.get('summary', '')}")
        for p in (payload.get("passages") or []):
            pid = str(p.get("id") or "")[:8].casefold()
            if pid and (pid in state.shown_snippet_ids or pid in state.shown_full_ids):
                continue
            if pid:
                state.shown_snippet_ids.add(pid)
            loc = " | ".join(str(x) for x in (p.get("book"), p.get("chapter")) if x)
            lines.append(f"[{pid}] {loc}: {p.get('text', '')}")
        return _clip_text("\n".join(lines), limit)

    if name == "search_timeline" and isinstance(payload.get("events"), list):
        lines = ["timeline events (chronological):"]
        for ev in payload["events"]:
            pids = ",".join(ev.get("passage_ids") or [])
            prefix = f"[{pids}] " if pids else ""
            lines.append(f"- {prefix}(Event #{ev.get('event_num', '?')}) {ev.get('fact', '')}")
        for p in (payload.get("passages") or []):
            pid = str(p.get("id") or "")[:8].casefold()
            if pid and (pid in state.shown_snippet_ids or pid in state.shown_full_ids):
                continue
            if pid:
                state.shown_snippet_ids.add(pid)
            loc = " | ".join(str(x) for x in (p.get("book"), p.get("chapter")) if x)
            lines.append(f"[{pid}] {loc}: {p.get('text', '')}")
        return _clip_text("\n".join(lines), limit)

    return _clip(payload, limit=limit)


_CLARIFICATION_OR_META_RE = re.compile(
    r"(?:"
    r"\b(?:could|can|would)\s+you\s+(?:please\s+)?(?:clarify|specify|elaborate|tell\s+me\s+what)\b"
    r"|\b(?:without\s+specifying|doesn['’]t\s+specify|does\s+not\s+specify)\b"
    r"|\bplease\s+(?:clarify|specify|let\s+me\s+know\s+what)\b"
    r"|\bwhat\s+(?:would\s+you\s+like|are\s+you\s+asking|do\s+you\s+mean)\b"
    r"|\bneed\s+(?:a\s+bit\s+)?more\s+(?:information|context|detail)\b"
    r"|\bi\s+can\s+(?:help\s+you|answer\s+questions|assist\s+you)\b[\s\S]{0,400}\b(?:ask|question)\b"
    r")",
    re.I,
)

# Reject uncited replies that leak internal scratchpad narration at the start.
_LEAKED_THOUGHT_RE = re.compile(
    r"^\s*(?:the user['’]s question|let me (?:check|think|ask|search)|i should (?:ask|check))",
    re.I,
)

_EXTENDED_ABSTAIN_RE = re.compile(
    r"\b(?:"
    r"(?:can['’]?t|cannot)\s+(?:answer|help\s+with|provide)"
    r"|(?:don['’]?t|do\s+not|doesn['’]?t|does\s+not)\s+have\s+(?:any\s+)?(?:information|access|data|details|knowledge)"
    r"|(?:doesn['’]?t|does\s+not|don['’]?t|do\s+not)\s+(?:address|cover|contain|include|mention)"
    r"|not\s+(?:related|relevant)\s+to\s+(?:the\s+)?(?:content|text|texts|source|sources|books?|passages?|corpus|documents?)"
    r"|outside\s+(?:the\s+)?(?:scope|content|texts?|sources?|books?|passages?|corpus|documents?)"
    r")\b",
    re.I,
)

_EVIDENCE_TERM_STOPWORDS = frozenset(
    "your yours mine ours yourself ourselves have been being will would could should must might "
    "about into over under after before between through during without again further then once "
    "here there both each more most other some such only same than very just also even still "
    "ever never really actually tell give know help please does doing done make made want need "
    "think mean used using".split()
)


def looks_like_meta_or_clarification(text: str) -> bool:
    """Return True for corpus-agnostic meta/help or clarification replies without leaked thoughts."""
    if not text or _LEAKED_THOUGHT_RE.search(text):
        return False
    return bool(_CLARIFICATION_OR_META_RE.search(text))


def looks_like_uncited_abstention(state: AgentState, answer: str) -> bool:
    """Detect uncited abstentions, including natural contractions when clean_uncited_review is enabled."""
    from app.agent.submission import _looks_like_abstention
    if _looks_like_abstention(answer):
        return True
    if getattr(state.settings, "clean_uncited_review", False):
        return bool(_EXTENDED_ABSTAIN_RE.search(answer or ""))
    return False


def _evidence_matches_question_terms(state: AgentState) -> bool:
    """True when a collected passage literally contains the question's core content words."""
    from app.retrieval.search import keywords
    filter_stopwords = bool(getattr(state.settings, "clean_uncited_review", False))
    terms = [
        w for w in keywords(state.question)
        if len(w) >= 4 and (not filter_stopwords or w not in _EVIDENCE_TERM_STOPWORDS)
    ]
    if not terms:
        return False
    needed = len(terms) if len(terms) <= 2 else max(2, int(len(terms) * 0.6 + 0.5))
    patterns = [re.compile(rf"\b{re.escape(term)}\b", re.I) for term in terms]
    for row in state.evidence.values():
        text = row.get("text") or ""
        hits = sum(1 for pat in patterns if pat.search(text))
        if hits >= needed:
            return True
    return False


def should_skip_abstention_synthesis(
    state: AgentState, answer: str, ids: list[str], stopped: str, cited: bool
) -> bool:
    """Skip redundant abstention synthesis for clean out-of-corpus abstentions and well-cited answers."""
    if not getattr(state.settings, "skip_redundant_synthesis", False):
        return False
    from app.evaluation.judges import is_explicit_abstention

    native = getattr(state.settings, "native_plain_text_answers", False)
    valid_stops = {"submit", "content"} if native else {"submit"}
    if (getattr(state.settings, "clean_uncited_review", False)
            and stopped in valid_stops and state.tool_calls == 0 and not ids
            and looks_like_meta_or_clarification(answer)):
        return True
    is_abstain = looks_like_uncited_abstention(state, answer)
    if (getattr(state.settings, "skip_prefilled_abstention_synthesis", False)
            and stopped in valid_stops and state.tool_calls < 2 and not ids and is_abstain
            and (
                {"initial scene probe", "index prefill"}.issubset({
                    row.get("tool") for row in state.trace
                    if not row.get("error") and row.get("result_ids")})
                or (getattr(state.settings, "prune_unuseful_retrieval", False)
                    and "initial scene probe" in {row.get("tool") for row in state.trace if not row.get("error")})
            )
            and not _evidence_matches_question_terms(state)):
        state.trace.append({"tool": "prefilled abstention synthesis skipped", "arguments": {},
                            "seconds": 0.0, "error": None, "result_ids": []})
        return True
    if stopped in valid_stops and not ids and state.tool_calls >= 2 and is_abstain:
        # Do not skip if a collected passage literally contains the question's distinctive terms
        # (e.g., "Armageddon" appearing past snippet_chars in a matched passage).
        if _evidence_matches_question_terms(state):
            return False
        return True
    if len(ids) >= 2 and cited and len((answer or "").strip()) >= 200 and not is_explicit_abstention(answer):
        return True
    return False


_COMMON_CAP_WORDS = frozenset({
    "Who", "What", "When", "Where", "Why", "How", "Which", "Does", "Did", "According",
    "For", "The", "Are", "Was", "Were", "Has", "Have", "Had", "Can", "Could", "Would",
    "Should", "After", "Before", "During", "Under", "About", "From", "Into", "Over",
    "With", "List", "Give", "Explain", "Describe", "Name", "Tell", "Find",
})
_CORPUS_CAP_VOCAB: dict[str, dict[str, int]] = {}
_BROAD_OVERVIEW_RE = re.compile(r"\b(?:summar(?:y|ize)|sumary|overview|top\s+\d+|most important)\b", re.I)


def maybe_recover_misspelled_names(state: AgentState) -> tuple[str, list[dict[str, str]]]:
    """Zero-overhead misspelled proper-noun recovery when disable_unused_indexes is enabled.

    Checks capitalized tokens against an in-memory corpus token frequency map; only invokes
    inspect_question_names when a capitalized proper noun is missing/rare (<3 mentions) in the corpus.
    """
    tokens = [tok for tok in dict.fromkeys(re.findall(r"\b[A-ZÅÄÖ][a-zåäöéü]{2,}\b", state.question))
              if tok not in _COMMON_CAP_WORDS]
    if not tokens:
        return state.question, []
    vocab = _CORPUS_CAP_VOCAB.get(state.collection)
    if vocab is None:
        from collections import Counter
        from app.retrieval.passages import passage_index
        counts: Counter[str] = Counter()
        for row in passage_index(state.collection)[1]:
            counts.update(re.findall(r"\b[A-ZÅÄÖ][a-zåäöéü]{2,}\b", row.get("text") or ""))
        vocab = dict(counts)
        _CORPUS_CAP_VOCAB[state.collection] = vocab
    if all(vocab.get(tok, 0) >= 3 for tok in tokens):
        return state.question, []
    from app.agent.prechecks import inspect_question_names
    normalized, evidence = inspect_question_names(state.question, state.collection)
    return normalized, [{"from": row["from"], "to": row["to"]} for row in evidence]


def maybe_direct_premise_turn1(state: ExecutionState, runtime: AgentRuntime) -> bool:
    """Resolve false-premise death questions on Turn 1 when premise_evidence directly confirms the subject is alive."""
    if not getattr(state.settings, "turn5_tail_fixes", False) or state.turns != 1 or not state.premise_evidence:
        return False
    from app.agent.submission import _direct_premise_resolution
    resolved = _direct_premise_resolution(state)
    if resolved is None:
        return False
    answer, _ids = resolved
    state.pending_reply = None
    state.pending_content = answer
    state.pending_calls = []
    state.next_tool_index = 0
    state.verification_supported = None
    state.verification_reason = ""
    setattr(state, "_direct_premise_accepted", True)
    state.route = "review"
    return True


def maybe_review_native_plain_text(state: ExecutionState, runtime: AgentRuntime) -> bool:
    """Handle no-tool plain-text replies when native_plain_text_answers or direct premise resolution accepts them."""
    if getattr(state, "_direct_premise_accepted", False):
        setattr(state, "_direct_premise_accepted", False)
        content = state.pending_content
        ids = [short.casefold() for short in re.findall(r"\[([0-9a-fA-F]{8})\]", content)
               if short.casefold() in state.evidence]
        state.candidate_answer = content
        state.candidate_passage_ids = list(dict.fromkeys(ids))
        state.candidate_stopped = "premise"
        state.candidate_raw_answer = None
        state.route = "final"
        return True
    if not getattr(state.settings, "native_plain_text_answers", False):
        return False
    from app.agent.protocol import _clip
    from app.agent.submission import _answer_key, _looks_like_abstention, _verify_submission
    from app.agent.tools.coverage import _coverage_gap
    from app.agent.tools.submission import minimum_tool_calls
    from app.index_observability import attribution as index_attribution
    from app.observability import observation, update as update_observation
    from app.settings_definitions import runtime_limits

    messages = state.messages
    content = state.pending_content
    turn = state.turns
    state.route = "decide"
    ids = [short.casefold() for short in re.findall(r"\[([0-9a-fA-F]{8})\]", content)
           if short.casefold() in state.evidence]
    ids = list(dict.fromkeys(ids))
    if _answer_key(content) in state.rejected_answers:
        with observation("rejected answer", input={"answer": content}, metadata={"path": "text"}) as rejected:
            messages.append({"role": "assistant", "content": content})
            messages.append({"role": "user", "content": "That central answer was already rejected. Resolve the contradiction or give a different, supported answer."})
            update_observation(rejected, level="WARNING", output={"reason": "previously rejected"})
        return True
    minimum = minimum_tool_calls(state, for_submission=True)
    # Count the plain-text submission turn equivalently to submit_answer (+1) so Turn-1 prefilled answers pass.
    if state.tool_calls + 1 < minimum and state.nudges < runtime_limits().nudge_limit:
        state.nudges += 1
        messages.append({"role": "assistant", "content": content})
        messages.append({"role": "user", "content": (
            f"You have made {state.tool_calls} tool calls; investigate more before answering (at least "
            f"{minimum}). Check each part of the question and search for the part the "
            "passages do not yet state.")})
        with observation("minimum tool nudge", input={"turn": turn}):
            runtime.emit({"type": "nudge", "turn": turn})
        return True
    if state.evidence:
        with index_attribution(stage="coverage_check"), observation("coverage check", input=content):
            gap = _coverage_gap(state, content)
        if gap:
            messages.append({"role": "assistant", "content": content})
            messages.append({"role": "tool", "content": _clip(gap)})
            runtime.emit({"type": "coverage", "covered": gap.get("covered_stages"),
                          "people": gap.get("people_involved")})
            return True
    if ids:
        focus = list(dict.fromkeys([*state.premise_evidence, *state.focus]))
        focus = [short for short in focus if short not in ids][:6]
        with index_attribution(stage="submission_verification"), observation("submission verification", input={"answer": content, "ids": ids}) as verification_obs:
            supported, reason = _verify_submission(state, content, ids, focus)
            update_observation(verification_obs, output={"supported": supported, "reason": reason},
                               level="DEFAULT" if supported else "WARNING")
        state.verification_supported, state.verification_reason = supported, reason
        runtime.emit({"type": "verify", "supported": supported, "reason": reason})
        if not supported:
            state.rejected_answers.add(_answer_key(content))
            messages.append({"role": "assistant", "content": content})
            messages.append({"role": "tool", "content": _clip({
                "error": "the answer is not supported by the cited passages", "reason": reason,
                "note": "search again: find a passage that names the person and states the answer, then reply with citations"})})
            return True
    if not ids and state.evidence and looks_like_uncited_abstention(state, content):
        state.candidate_answer = content
        state.candidate_passage_ids = []
        state.candidate_stopped = "content"
        state.candidate_raw_answer = None
        state.route = "final"
        return True
    if (not ids and getattr(state.settings, "clean_uncited_review", False)
            and state.tool_calls == 0 and looks_like_meta_or_clarification(content)):
        state.candidate_answer = content
        state.candidate_passage_ids = []
        state.candidate_stopped = "content"
        state.candidate_raw_answer = None
        state.route = "final"
        return True
    if not ids and state.nudges < runtime_limits().nudge_limit:
        state.nudges += 1
        messages.append({"role": "assistant", "content": content})
        messages.append({"role": "user", "content": (
            "You did not call a tool or cite passage IDs. If you have enough evidence, reply in plain text "
            "citing supporting 8-character passage IDs in square brackets [xxxxxxxx]; otherwise continue searching.")})
        with observation("no tool nudge", input={"turn": turn}):
            runtime.emit({"type": "nudge", "turn": turn})
        return True
    if not ids:
        messages.append({"role": "assistant", "content": content})
        messages.append({"role": "user", "content": "Reply with a supported answer citing 8-character passage IDs [xxxxxxxx], or say the evidence is insufficient."})
        return True
    state.candidate_answer = content
    state.candidate_passage_ids = ids
    state.candidate_stopped = "content"
    state.candidate_raw_answer = None
    state.route = "final"
    return True


def _tail_passage(row: dict[str, Any], chars: int, *, preserve_newlines: bool = False) -> dict[str, Any]:
    """Return _passage(row, chars) anchored to the tail of the passage so bridge context before the next chunk is preserved."""
    from app.context.citations import _passage

    raw = row.get("text") or ""
    text = raw if preserve_newlines else raw.replace("\n", " ")
    item = _passage(row, chars)
    if len(text) <= chars or chars <= 0:
        item["text"] = text
        return item
    start = max(0, len(text) - chars)
    if start > 0:
        space = text.find(" ", start, min(len(text), start + 25))
        if space != -1 and len(text) - (space + 1) >= chars // 2:
            start = space + 1
    item["text"] = ("…" if start > 0 else "") + text[start:]
    return item


def _format_numbered_paragraphs(row: dict[str, Any], max_chars: int, *, tail: bool = False) -> str:
    """Format passage text preserving paragraph breaks and per-paragraph numbers when line count matches."""
    raw = str(row.get("text") or "")
    lines = [ln.strip() for ln in raw.splitlines() if ln.strip()]
    p_start = row.get("paragraph")
    p_end = row.get("paragraph_end", p_start)
    if (
        len(lines) > 1
        and isinstance(p_start, int)
        and isinstance(p_end, int)
        and p_end - p_start + 1 == len(lines)
    ):
        text = "\n".join(f"p.{p_start + i}: {ln}" for i, ln in enumerate(lines))
    else:
        text = "\n".join(lines) if lines else raw
    if len(text) <= max_chars or max_chars <= 0:
        return text
    if tail:
        start = max(0, len(text) - max_chars)
        nl = text.find("\n", start, min(len(text), start + 40))
        if nl != -1 and len(text) - (nl + 1) >= max_chars // 2:
            start = nl + 1
        else:
            sp = text.find(" ", start, min(len(text), start + 25))
            if sp != -1 and len(text) - (sp + 1) >= max_chars // 2:
                start = sp + 1
        return ("…" if start > 0 else "") + text[start:]
    return text[:max_chars] + "…"


def _location_entity_leads(
    state: AgentState,
    location_pair: tuple[dict[str, Any] | None, dict[str, Any]],
    next_loc: dict[str, Any] | None = None,
    *,
    only_when_target_unnamed: bool = False,
) -> tuple[list[str], list[dict[str, Any]]]:
    """Resolve exact (non-fuzzy) canonical entity names and grounded claims for people in the location window."""
    from app.entity_cards.readers import claim_payload, remember_support, selected_cards
    from app.retrieval.search import keywords
    from app.retrieval.teacher_indexes import _content_words, _format_entity_claim_line, _load_passages_by_ids

    try:
        data = selected_cards(state.collection, state.config)
    except Exception:
        return [], []
    if not data or data.get("format") != "entity-claims-v2":
        return [], []

    cards_by_id = data.get("cards_by_id") or {}
    claims_map = data.get("claims") or {}
    entities = data.get("entities") or {}
    mentions = data.get("mentions") or {}

    # Build exact surface-token -> candidate entity IDs map (full names, aliases, and person surnames/first names).
    phrase_to_eids: dict[str, set[str]] = {}
    word_to_eids: dict[str, set[str]] = {}
    for eid, card in cards_by_id.items():
        if "person" not in (card.get("types") or []):
            continue
        canon = str(card.get("name") or "").strip()
        if canon:
            phrase_to_eids.setdefault(canon.casefold(), set()).add(eid)
            for tok in keywords(canon):
                if len(tok) >= 4:
                    word_to_eids.setdefault(tok, set()).add(eid)
        for al in card.get("aliases") or []:
            al_s = str(al or "").strip()
            if len(al_s) >= 4:
                phrase_to_eids.setdefault(al_s.casefold(), set()).add(eid)

    def _exact_entities_in(text: str) -> list[tuple[str, str]]:
        if not text.strip():
            return []
        found: list[tuple[str, str]] = []
        seen_eids: set[str] = set()
        cap_tokens = re.findall(r"\b([A-Z\u00c0-\u00de][a-z\u00df-\u00ffA-Z\u00c0-\u00de'-]{3,})\b", text)
        low = text.casefold()
        for phrase, eids in phrase_to_eids.items():
            if len(eids) == 1 and " " in phrase and re.search(rf"(?<!\w){re.escape(phrase)}(?!\w)", low):
                eid = next(iter(eids))
                if eid not in seen_eids:
                    seen_eids.add(eid)
                    found.append((phrase, eid))
        for raw_tok in cap_tokens:
            tok = re.sub(r"[’']s$", "", raw_tok).casefold()
            cands = word_to_eids.get(tok)
            if not cands:
                continue
            if len(cands) == 1:
                eid = next(iter(cands))
            else:
                surname_hits = [
                    eid for eid in cands
                    if (str((cards_by_id.get(eid) or {}).get("name") or "").casefold().split()[-1:] == [tok])
                ]
                if len(surname_hits) == 1:
                    eid = surname_hits[0]
                else:
                    eid = max(cands, key=lambda item: mentions.get(item, 0))
            if eid not in seen_eids:
                seen_eids.add(eid)
                found.append((raw_tok, eid))
        return found

    prev_loc, target_loc = location_pair
    prev_text = str((prev_loc or {}).get("text") or "")
    target_text = str(target_loc.get("text") or "")
    if only_when_target_unnamed and _exact_entities_in(target_text):
        return [], []
    prev_paras = [p.strip() for p in prev_text.splitlines() if p.strip()]
    immediate_text = "\n".join([*(prev_paras[-1:] if prev_paras else []), target_text])
    window_pids = {str(r["id"]) for r in (prev_loc, target_loc, next_loc) if r is not None and r.get("id")}

    ordered: list[tuple[str, str]] = []
    seen_ids: set[str] = set()
    for chunk in (immediate_text, prev_text):
        for surface, eid in _exact_entities_in(chunk):
            if eid not in seen_ids:
                seen_ids.add(eid)
                ordered.append((surface, eid))

    def _stems(words: set[str]) -> set[str]:
        return {w[:5] if len(w) >= 5 else w for w in words if len(w) >= 4}

    q_words = _content_words(state.question) - {
        "chapter", "paragraph", "give", "name", "woman", "man", "person",
        "monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday",
        "january", "february", "march", "april", "may", "june", "july", "august",
        "september", "october", "november", "december",
    }
    q_stems = _stems(q_words)
    t_stems = _stems(_content_words(target_text))

    lines: list[str] = []
    selected_claims: list[dict[str, Any]] = []
    for surface, eid in ordered[:5]:
        card = cards_by_id.get(eid) or {}
        name = str(card.get("name") or "").strip()
        if not name:
            continue
        lines.append(f"- {surface} -> {name} (person)")
        # Attach at most 1 grounded claim if it is supported by the local passage window or overlaps question/target stems.
        best_score = (0, 0, 0)
        best_claim = None
        for cid in card.get("claim_ids") or []:
            c = claims_map.get(cid)
            if not c:
                continue
            cp = claim_payload(data, c)
            c_pids = set(cp.get("support_passage_ids") or [])
            local_hit = 1 if (c_pids & window_pids) else 0
            c_stems = _stems(_content_words(str(cp.get("value") or "")))
            q_ov = len(q_stems & c_stems)
            t_ov = len(t_stems & c_stems)
            if not (local_hit or q_ov > 0 or t_ov >= 2):
                continue
            score = (local_hit, q_ov, t_ov)
            if score > best_score:
                best_score = score
                best_claim = cp
        if best_claim is not None:
            selected_claims.append(best_claim)
            lines.append("  " + _format_entity_claim_line(name, best_claim, entities))

    support_passages: list[dict[str, Any]] = []
    if selected_claims:
        remember_support(state, selected_claims, data)
        support_ids = [pid for c in selected_claims for pid in (c.get("support_passage_ids") or [])[:1]]
        if support_ids:
            support_passages = _load_passages_by_ids(state.collection, support_ids, access_kind="entity_support_read")
    return lines, support_passages


_LOC_PARA_RE = re.compile(r"\b(?:paragraph|para\.?|p\.)\s*(\d{1,5})\b", re.I)
_LOC_CHAPTER_NUM_RE = re.compile(r"\b(?:chapter|ch\.?)\s+(\d{1,4}|[ivxlcdm]{1,7})\b", re.I)
_LOC_SPECIAL_SEC_RE = re.compile(r"\b(prologue|epilogue|preface|introduction|afterword)\b", re.I)
_LOC_TOKEN_RE = re.compile(r"[a-z0-9\u00c0-\u024f]+")
_LOC_GENERIC_WORDS = frozenset({
    "paragraph", "para", "chapter", "section", "part", "book", "page",
    "give", "name", "person", "woman", "what", "when", "where", "which",
    "this", "that", "these", "those", "from", "with", "about", "there",
    "their", "after", "before", "whose", "into", "over", "under", "does",
})


def _extract_location_cue(question: str) -> tuple[str | None, str | None, int] | None:
    """Parse an explicit corpus-agnostic chapter/section + paragraph reference from a question."""
    para_match = _LOC_PARA_RE.search(question or "")
    if not para_match:
        return None
    chap_match = _LOC_CHAPTER_NUM_RE.search(question)
    spec_match = None if chap_match else _LOC_SPECIAL_SEC_RE.search(question)
    if not chap_match and not spec_match:
        return None
    return (
        chap_match.group(1) if chap_match else None,
        spec_match.group(1) if spec_match else None,
        int(para_match.group(1)),
    )


def _location_prefill_window(state: AgentState) -> tuple[dict[str, Any] | None, dict[str, Any], dict[str, Any] | None] | None:
    """Resolve an explicit chapter/section + paragraph reference against cached passage metadata."""
    cue = _extract_location_cue(state.question)
    if cue is None:
        return None
    chap_num, special_sec, target_para = cue
    from app.retrieval.passages import passage_access, passage_lookup_tables

    q_tokens = set(_LOC_TOKEN_RE.findall(state.question.casefold()))
    chap_pat = (
        re.compile(rf"\b(?:chapter|ch\.?)\s+{re.escape(chap_num)}\b", re.I)
        if chap_num is not None
        else re.compile(rf"\b{re.escape(special_sec or '')}\b", re.I)
    )
    holder: list[tuple[dict[str, Any] | None, dict[str, Any], dict[str, Any] | None] | None] = [None]

    def _lookup(_rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
        _, _, by_section, _ = passage_lookup_tables(state.collection)
        best_score: tuple[int, int, int, int] | None = None
        best_triple: tuple[dict[str, Any] | None, dict[str, Any], dict[str, Any] | None] | None = None
        for section in by_section.values():
            if not section:
                continue
            for idx, row in enumerate(section):
                p_start = row.get("paragraph")
                if not isinstance(p_start, int):
                    continue
                p_end = row.get("paragraph_end", p_start)
                if not isinstance(p_end, int):
                    p_end = p_start
                if not (p_start <= target_para <= p_end):
                    continue
                ch = str(row.get("chapter") or "")
                if not ch or not chap_pat.search(ch):
                    continue
                ch_tokens = set(_LOC_TOKEN_RE.findall(ch.casefold()))
                matched_ch = len(ch_tokens & q_tokens)
                unmatched_ch = len(ch_tokens - q_tokens)
                book_tokens = {
                    w for w in _LOC_TOKEN_RE.findall(str(row.get("book") or "").casefold())
                    if len(w) >= 3 and w not in {"the", "and", "with", "who", "for"}
                }
                book_overlap = len(book_tokens & q_tokens)
                content_q = {w for w in q_tokens if len(w) >= 4} - ch_tokens - _LOC_GENERIC_WORDS
                row_text_low = str(row.get("text") or "").casefold()
                content_overlap = sum(1 for w in content_q if w in row_text_low)
                score = (matched_ch - unmatched_ch, matched_ch, book_overlap, content_overlap)
                if best_score is None or score > best_score:
                    best_score = score
                    prev_row = section[idx - 1] if idx > 0 else None
                    next_row = section[idx + 1] if idx + 1 < len(section) else None
                    best_triple = (prev_row, row, next_row)
        holder[0] = best_triple
        if best_triple is None:
            return []
        prev_row, target_row, _next_row = best_triple
        return [r for r in (prev_row, target_row) if r is not None]

    try:
        passage_access(state.collection, _lookup, access_kind="location_prefill")
    except Exception:
        return None
    return holder[0]


def query_centered_passage(row: dict[str, Any], chars: int, query: str) -> dict[str, Any]:
    """Return _passage(row, chars) with snippet centered around the best query term match."""
    from app.context.citations import _passage
    from app.retrieval.search import keywords

    item = _passage(row, chars)
    text = (row.get("text") or "").replace("\n", " ")
    if len(text) <= chars or chars <= 0:
        return item
    terms = sorted(
        {w for w in keywords(query) if len(w) >= 3},
        key=len,
        reverse=True,
    )
    match_pos = None
    for term in terms:
        match = re.search(rf"\b{re.escape(term)}", text, re.I)
        if match:
            match_pos = match.start()
            break
    if match_pos is None or match_pos + 60 <= chars:
        return item
    start = max(0, match_pos - chars // 3)
    # Snap start forward to a word boundary when possible
    if start > 0:
        space = text.find(" ", start, min(len(text), start + 25))
        if space != -1:
            start = space + 1
    end = min(len(text), start + chars)
    prefix = "…" if start > 0 else ""
    suffix = "…" if end < len(text) else ""
    item["text"] = f"{prefix}{text[start:end]}{suffix}"
    return item


def fallback_read_scene_as_passage(state: AgentState, wanted: str) -> dict[str, Any] | None:
    """When read_scene receives a passage ID instead of a scene_id, open that passage window directly."""
    if not getattr(state.settings, "smart_index_tools", False):
        return None
    token = wanted.strip().strip("[]").casefold()
    if not re.fullmatch(r"[0-9a-f]{6,36}", token):
        return None
    from app.agent.tools.reading import _tool_read_passage
    payload = _tool_read_passage(state, {"id": token, "before": 2, "after": 2})
    if payload.get("error"):
        return None
    return {
        **payload,
        "resolved_as": "passage",
        "note": (
            f"{token!r} is a passage id (not a scene_id); opened the passage and its neighbours for you. "
            "Use read_passage for passage ids and read_scene only for scene_id values."
        ),
    }


_RETRIEVAL_POOL: Any = None


def _retrieval_pool() -> Any:
    global _RETRIEVAL_POOL
    if _RETRIEVAL_POOL is None:
        from concurrent.futures import ThreadPoolExecutor
        _RETRIEVAL_POOL = ThreadPoolExecutor(max_workers=4)
    return _RETRIEVAL_POOL


def merge_index_context(child: Any) -> None:
    """Merge an isolated worker AccessContext into the current question AccessContext in deterministic order."""
    from app.index_observability import current as current_index_context
    parent = current_index_context()
    if parent is None or child is None:
        return
    id_map: dict[str, str] = {}
    for event in child.events:
        old_id = event.get("access_id")
        new_id = f"{next(parent.sequence):06d}"
        if old_id:
            id_map[old_id] = new_id
        merged = dict(event)
        merged["question_id"] = parent.question_id
        merged["run_id"] = parent.run_id
        merged["trace_id"] = parent.trace_id
        merged["access_id"] = new_id
        old_parent = event.get("parent_access_id")
        merged["parent_access_id"] = id_map.get(old_parent, parent.parent_access_id) if old_parent else parent.parent_access_id
        merged["stage"] = parent.stage
        merged["model_turn"] = parent.model_turn
        merged["tool_name"] = parent.tool_name
        merged["tool_ordinal"] = parent.tool_ordinal
        merged["tool_observation_id"] = parent.tool_observation_id
        pids = list(merged.get("returned_passage_ids") or [])
        merged["first_seen_by_question"] = {pid: pid not in parent.seen_passages for pid in pids}
        parent.seen_passages.update(pids)
        parent.events.append(merged)
    for req in child.requests:
        merged_req = dict(req)
        merged_req["question_id"] = parent.question_id
        merged_req["run_id"] = parent.run_id
        merged_req["trace_id"] = parent.trace_id
        old_parent = req.get("parent_access_id")
        merged_req["parent_access_id"] = id_map.get(old_parent, parent.parent_access_id) if old_parent else parent.parent_access_id
        merged_req["request_id"] = f"qdrant-{len(parent.requests) + 1:06d}"
        parent.requests.append(merged_req)
    parent.completeness_errors.extend(child.completeness_errors)


def start_prefill_prefetch(state: AgentState) -> None:
    """Kick off BM25 + dense prefill concurrently while initial_scene_probe runs."""
    if not getattr(state.settings, "parallel_retrieval_fastpath", False):
        return
    if not getattr(state.settings, "index_prefill", False) or state.prefill_future is not None:
        return
    from contextvars import copy_context
    from app.agent.tools.search import _encode_query_for_state, _semantic_rows
    from app.index_observability import current as current_index_context, question_scope
    from app.retrieval.search import keyword_search

    # Pre-encode the question vector once on the main thread so both scene probe and dense prefill share it.
    try:
        _encode_query_for_state(state, state.question)
    except Exception:
        pass

    parent = current_index_context()
    parent_started = parent.started if parent is not None else None
    q_id = parent.question_id if parent is not None else None
    r_id = parent.run_id if parent is not None else None
    t_id = parent.trace_id if parent is not None else None

    def _run_prefill() -> tuple[list[dict[str, Any]], list[dict[str, Any]], Any]:
        with question_scope(question_id=q_id, run_id=r_id, trace_id=t_id) as child:
            if parent_started is not None:
                child.started = parent_started
            try:
                kw = keyword_search(state.question, state.collection, 3)
            except Exception:
                kw = []
            try:
                sem = _semantic_rows(state, state.question, 3)
            except Exception:
                sem = []
            return kw, sem, child

    ctx = copy_context()
    state.prefill_future = _retrieval_pool().submit(ctx.run, _run_prefill)


def _parse_prefetch_target(state: AgentState, call: dict[str, Any], allowed_tools: set[str]) -> tuple[str, str, int] | None:
    from app.agent.protocol import _int
    from app.retrieval.entities import person_full_name

    max_k = 6 if getattr(state.settings, "prune_unuseful_retrieval", False) else 10
    fn = call.get("function") or {}
    tname = str(fn.get("name") or "")
    if tname not in allowed_tools:
        return None
    arguments = fn.get("arguments") or {}
    if isinstance(arguments, str):
        try:
            arguments = json.loads(arguments)
        except ValueError:
            arguments = {}
    if not isinstance(arguments, dict):
        return None
    query = str(arguments.get("query") or "").strip()
    if tname == "search_scenes":
        people = arguments.get("people") or []
        if isinstance(people, str):
            people = [people]
        if getattr(state.settings, "disable_unused_indexes", False):
            names = [str(p).strip() for p in people if str(p).strip()]
        else:
            names = [person_full_name(state.collection, str(p).strip()) for p in people if str(p).strip()]
        if names:
            query = " ".join([*names, query]).strip()
        k = _int(arguments, "k", 2, 1, 5)
    else:
        k = _int(arguments, "k", 5, 1, max_k)
    if not query:
        return None
    return (tname, query, k)


def submit_streamed_tool_prefetch(state: AgentState, call: dict[str, Any]) -> None:
    """Start prefetching one read-only tool call asynchronously as soon as it streams from the model."""
    if not getattr(state.settings, "streaming_tool_pipeline", False):
        return
    target = _parse_prefetch_target(state, call, {"semantic_search", "keyword_search", "search_scenes"})
    if target is None or target in state.tool_prefetch_cache:
        return
    from contextvars import copy_context
    from app.agent.tools.search import _scene_points, _semantic_rows
    from app.index_observability import current as current_index_context, question_scope
    from app.retrieval.search import keyword_search

    parent = current_index_context()
    parent_started = parent.started if parent is not None else None
    q_id = parent.question_id if parent is not None else None
    r_id = parent.run_id if parent is not None else None
    t_id = parent.trace_id if parent is not None else None
    tname, query, k = target

    def _run_one() -> Any:
        with question_scope(question_id=q_id, run_id=r_id, trace_id=t_id) as child:
            if parent_started is not None:
                child.started = parent_started
            if tname == "semantic_search":
                return _semantic_rows(state, query, k), child
            if tname == "keyword_search":
                return keyword_search(query, state.collection, k), child
            ranked, err = _scene_points(state, query, k)
            return ranked, err, child

    state.tool_prefetch_cache[target] = _retrieval_pool().submit(copy_context().run, _run_one)


def consume_prefetched_tool(state: AgentState, key: tuple[str, str, int]) -> Any | None:
    """Retrieve a prefetched tool result (or resolve a streaming Future) if present."""
    if key not in state.tool_prefetch_cache:
        return None
    item = state.tool_prefetch_cache.pop(key)
    if hasattr(item, "result"):
        try:
            return item.result()
        except Exception:
            return None
    return item


def prefetch_parallel_tools(state: AgentState, calls: list[dict[str, Any]]) -> None:
    """Concurrently prefetch multiple independent search/scene tool calls in a multi-tool turn."""
    parallel_sem = getattr(state.settings, "parallel_retrieval_fastpath", False)
    parallel_mixed = getattr(state.settings, "parallel_prechecks_and_tools", False)
    if (not parallel_sem and not parallel_mixed) or len(calls) < 2:
        return
    from contextvars import copy_context
    from app.agent.tools.search import _scene_points, _semantic_rows
    from app.index_observability import current as current_index_context, question_scope
    from app.retrieval.search import keyword_search

    allowed_tools = {"semantic_search", "keyword_search", "search_scenes"} if parallel_mixed else {"semantic_search"}
    targets: list[tuple[str, str, int]] = []
    seen_keys: set[tuple[str, str, int]] = set()
    for call in calls:
        target = _parse_prefetch_target(state, call, allowed_tools)
        if target is None or target in seen_keys or target in state.tool_prefetch_cache:
            continue
        seen_keys.add(target)
        targets.append(target)
    if len(targets) < 2:
        return

    parent = current_index_context()
    parent_started = parent.started if parent is not None else None
    q_id = parent.question_id if parent is not None else None
    r_id = parent.run_id if parent is not None else None
    t_id = parent.trace_id if parent is not None else None

    def _run_one(tname: str, query: str, k: int) -> Any:
        with question_scope(question_id=q_id, run_id=r_id, trace_id=t_id) as child:
            if parent_started is not None:
                child.started = parent_started
            if tname == "semantic_search":
                return _semantic_rows(state, query, k), child
            if tname == "keyword_search":
                return keyword_search(query, state.collection, k), child
            ranked, err = _scene_points(state, query, k)
            return ranked, err, child

    pool = _retrieval_pool()
    futures = [((t, q, k), pool.submit(copy_context().run, _run_one, t, q, k)) for t, q, k in targets[:4]]
    for (t, q, k), fut in futures:
        try:
            state.tool_prefetch_cache[(t, q, k)] = fut.result()
        except Exception:
            pass


def maybe_append_index_prefill(state: ExecutionState) -> None:
    """Pre-retrieve fast BM25, dense semantic, and question-matched entity-card leads before Turn 1."""
    if not getattr(state.settings, "index_prefill", False):
        return
    import time
    from app.agent.tools.search import _semantic_rows
    from app.entity_cards.readers import record_entity_lookup
    from app.entity_cards.readers import selected_cards
    from app.retrieval.entities import rank_facts
    from app.retrieval.search import entity_anchors, keyword_search, keywords

    started = time.perf_counter()
    existing = set(state.evidence)
    added_rows: list[dict[str, Any]] = []
    seen_new: set[str] = set()
    location_triple: tuple[dict[str, Any] | None, dict[str, Any], dict[str, Any] | None] | None = None
    location_rows: list[dict[str, Any]] = []
    if getattr(state.settings, "location_metadata_prefill", False):
        location_triple = _location_prefill_window(state)
        if location_triple is not None:
            for row in location_triple[:2]:
                if row is None:
                    continue
                short = str(row["id"])[:8]
                if short not in seen_new:
                    seen_new.add(short)
                    location_rows.append(row)
            if location_rows:
                state.remember(location_rows, query=state.question)

    if state.prefill_future is not None:
        fut = state.prefill_future
        state.prefill_future = None
        try:
            kw_rows, sem_rows, child_ctx = fut.result()
            merge_index_context(child_ctx)
        except Exception:
            kw_rows, sem_rows = [], []
    else:
        try:
            kw_rows = keyword_search(state.question, state.collection, 3)
        except Exception:
            kw_rows = []
        try:
            sem_rows = _semantic_rows(state, state.question, 3)
        except Exception:
            sem_rows = []

    for row in kw_rows:
        row["score"] = row.get("keyword_score")
        short = str(row["id"])[:8]
        if short not in existing and short not in seen_new:
            seen_new.add(short)
            added_rows.append(row)

    if getattr(state.settings, "prune_unuseful_retrieval", False):
        sem_rows = [row for row in sem_rows if float(row.get("score") or 0.0) >= 0.0]
    for row in sem_rows:
        short = str(row["id"])[:8]
        if short not in existing and short not in seen_new:
            seen_new.add(short)
            added_rows.append(row)

    if added_rows:
        state.remember(added_rows, query=state.question)

    # Pull only high-signal entity-card facts that overlap with non-name question words.
    entity_lines: list[str] = []
    teacher_event_lines: list[str] = []
    teacher_hierarchy_lines: list[str] = []
    teacher_passage_groups: list[list[dict[str, Any]]] = []
    use_teacher_entity = bool(getattr(state.settings, "teacher_entity_prefill", False))
    use_teacher_events = bool(getattr(state.settings, "teacher_events_prefill", False))
    use_teacher_hierarchy = bool(getattr(state.settings, "teacher_hierarchy_prefill", False))
    broad_hierarchy = bool(getattr(state.settings, "teacher_hierarchy_broad_prefill", False))

    if use_teacher_entity:
        try:
            from app.retrieval.teacher_indexes import teacher_entity_prefill_bundle
            bundle = teacher_entity_prefill_bundle(state)
            entity_lines.extend(bundle.get("lines") or [])
            if bundle.get("passages"):
                teacher_passage_groups.append(list(bundle["passages"]))
        except Exception:
            pass
    elif not getattr(state.settings, "disable_unused_indexes", False):
        try:
            data = selected_cards(state.collection, state.config)
            if data and data.get("format") != "entity-claims-v2":
                entity_lookup_started = time.perf_counter()
                anchors = sorted(entity_anchors(state.question, data))
                selected_entity_ids = anchors[:2]
                anchor_words = {w for a in anchors for w in keywords(a)}
                q_non_name = {w for w in keywords(state.question) if len(w) >= 4 and w not in anchor_words}
                if q_non_name:
                    by_key = {card["key"]: card for card in data.get("cards", [])}
                    for key in anchors[:2]:
                        card = by_key.get(key)
                        if not card:
                            continue
                        for fact in rank_facts(card.get("facts", []), state.question)[:8]:
                            if any(w in keywords(fact) for w in q_non_name):
                                entity_lines.append(f"- ({key}) {fact}")
                                if len(entity_lines) >= 3:
                                    break
                        if len(entity_lines) >= 3:
                            break
                record_entity_lookup(index_ids=selected_entity_ids, provenance={},
                                     started=entity_lookup_started,
                                     status="success" if selected_entity_ids else "empty")
        except Exception:
            entity_lines = []

    if use_teacher_events:
        try:
            from app.retrieval.teacher_indexes import teacher_events_prefill_bundle
            ev_bundle = teacher_events_prefill_bundle(state)
            teacher_event_lines.extend(ev_bundle.get("lines") or [])
            if ev_bundle.get("passages"):
                teacher_passage_groups.append(list(ev_bundle["passages"]))
        except Exception:
            pass

    if use_teacher_hierarchy:
        try:
            from app.retrieval.teacher_indexes import teacher_hierarchy_prefill_bundle
            weak_retrieval = (not sem_rows and not entity_lines and not teacher_event_lines)
            h_bundle = (
                teacher_hierarchy_prefill_bundle(state, weak_retrieval=weak_retrieval)
                if broad_hierarchy
                else teacher_hierarchy_prefill_bundle(state)
            )
            teacher_hierarchy_lines.extend(h_bundle.get("lines") or [])
            if h_bundle.get("passages"):
                teacher_passage_groups.append(list(h_bundle["passages"]))
        except Exception:
            pass

    # Interleave support passages round-robin across active Teacher bundles so every enabled index gets visibility.
    teacher_support_rows: list[dict[str, Any]] = []
    if teacher_passage_groups:
        max_len = max(len(g) for g in teacher_passage_groups)
        for idx in range(max_len):
            for group in teacher_passage_groups:
                if idx < len(group):
                    teacher_support_rows.append(group[idx])

    extra_teacher_passages: list[dict[str, Any]] = []
    for row in teacher_support_rows:
        short = str(row["id"])[:8]
        if short not in existing and short not in seen_new:
            seen_new.add(short)
            extra_teacher_passages.append(row)
    if extra_teacher_passages:
        state.remember(extra_teacher_passages, query=state.question)

    if not location_rows and not added_rows and not extra_teacher_passages and not entity_lines and not teacher_event_lines and not teacher_hierarchy_lines:
        return

    active_sources = ["BM25", "semantic"]
    if location_rows:
        active_sources.insert(0, "metadata location")
    if use_teacher_entity or not getattr(state.settings, "disable_unused_indexes", False):
        active_sources.append("entity cards")
    if use_teacher_events:
        active_sources.append("extracted events")
    if use_teacher_hierarchy:
        active_sources.append("hierarchical summaries")
    prefill_sources = " + ".join(active_sources)
    answer_action = (
        "you may reply directly in plain text with inline [xxxxxxxx] passage citations"
        if getattr(state.settings, "native_plain_text_answers", False)
        else "you may call submit_answer directly"
    )
    compact_grounding = bool(getattr(state.settings, "teacher_compact_grounding", False))
    lines = [
        f"Initial index retrieval ({prefill_sources}) before Turn 1. "
        "If these passages already completely and unambiguously answer every part of the question, "
        f"{answer_action}; otherwise inspect surrounding context with read_passage "
        "or run targeted searches for any missing details."
    ]
    if compact_grounding:
        lines.append(
            "Citation grounding rule: attach [xxxxxxxx] ONLY to facts, names, dates, counts, and details "
            "that appear explicitly in the shown [xxxxxxxx] passage text below; do not cite a passage for "
            "paraphrased lead details absent from that passage text, and keep your answer concise and direct."
        )
    if compact_grounding:
        shown_passages = (added_rows[:1] if location_rows else added_rows[:2]) + extra_teacher_passages[:4] if extra_teacher_passages else added_rows[: (2 if location_rows else 4)]
        passage_chars = 280
        entity_cap = 12 if any(line.startswith("- #") for line in entity_lines) else 8
        entity_lines = entity_lines[:entity_cap]
        teacher_event_lines = teacher_event_lines[:6]
        teacher_hierarchy_lines = teacher_hierarchy_lines[:6]
    else:
        shown_passages = (added_rows[:1] if location_rows else added_rows[:3]) + extra_teacher_passages[:5] if extra_teacher_passages else added_rows[: (2 if location_rows else 5)]
        passage_chars = 340
    if location_triple is not None:
        from app.context.citations import _passage as _full_passage
        prev_loc, target_loc, next_loc = location_triple
        loc_lines = ["Direct metadata match for the cited chapter/paragraph (preceding context + target passage):"]
        if prev_loc is not None:
            pp = _full_passage(prev_loc, 1000)
            p_rng = f"p.{pp['paragraph']}-{pp['paragraph_end']}" if pp.get("paragraph_end") != pp.get("paragraph") else f"p.{pp['paragraph']}"
            loc_lines.append(f"[{pp['id']}] {pp['book']} | {pp['chapter']} | {p_rng} (preceding):\n{_format_numbered_paragraphs(prev_loc, 1000, tail=True)}")
        tp = _full_passage(target_loc, 1200)
        t_rng = f"p.{tp['paragraph']}-{tp['paragraph_end']}" if tp.get("paragraph_end") != tp.get("paragraph") else f"p.{tp['paragraph']}"
        loc_lines.append(f"[{tp['id']}] {tp['book']} | {tp['chapter']} | {t_rng} (target):\n{_format_numbered_paragraphs(target_loc, 1200, tail=False)}")
        lines.append("\n".join(loc_lines))
        loc_entity_lines, loc_support_passages = _location_entity_leads(state, (prev_loc, target_loc), next_loc=next_loc)
        if loc_support_passages:
            state.remember(loc_support_passages, query=state.question)
            for sp in loc_support_passages:
                sid = str(sp["id"])[:8]
                if sid not in {str(r["id"])[:8] for r in location_rows}:
                    location_rows.append(sp)
        if loc_entity_lines:
            lines.append(
                "Entity-card canonical names for people mentioned in the cited location passages:\n"
                + "\n".join(loc_entity_lines)
            )
        shown_loc_ids = {str(r["id"])[:8] for r in (prev_loc, target_loc) if r is not None and r.get("id")}
        extra_loc_lines: list[str] = []
        for sp in loc_support_passages[:2]:
            sid = str(sp.get("id") or "")[:8]
            if not sid or sid in shown_loc_ids:
                continue
            shown_loc_ids.add(sid)
            p_sp = query_centered_passage(sp, passage_chars, state.question)
            extra_loc_lines.append(f"[{p_sp['id']}] {p_sp['book']} | {p_sp['chapter']} | {p_sp['text']}")
        if extra_loc_lines:
            lines.append("Supporting passages for the entity leads above:\n" + "\n".join(extra_loc_lines))
        shown_passages = []
        entity_lines = []
        teacher_event_lines = []
        teacher_hierarchy_lines = []
    for row in shown_passages:
        p = query_centered_passage(row, passage_chars, state.question)
        lines.append(f"[{p['id']}] {p['book']} | {p['chapter']} | {p['text']}")
    if entity_lines:
        lines.append(
            "Entity-card leads (grounded in the cited [xxxxxxxx] source passages; verify and cite passage IDs):\n"
            + "\n".join(entity_lines)
        )
    if teacher_event_lines:
        lines.append(
            "Chronological event leads (grounded in the cited [xxxxxxxx] source passages; verify and cite passage IDs):\n"
            + "\n".join(teacher_event_lines)
        )
    if teacher_hierarchy_lines:
        header = (
            "Audited hierarchical summaries (grounded in the cited [xxxxxxxx] source passages; "
            "for broad overview or summary questions you may answer directly from these summaries on Turn 1, "
            "citing the shown [xxxxxxxx] passage IDs):"
            if broad_hierarchy
            else "Narrative overview and reversal leads (grounded in the cited [xxxxxxxx] source passages; verify and cite passage IDs):"
        )
        lines.append(header + "\n" + "\n".join(teacher_hierarchy_lines))
    if (
        getattr(state.settings, "turn5_tail_fixes", False)
        and _BROAD_OVERVIEW_RE.search(state.question)
        and not ((compact_grounding or broad_hierarchy) and teacher_hierarchy_lines)
    ):
        try:
            from app.agent.tools.search import _scene_points
            ranked_scenes, scene_err = _scene_points(state, state.question, 5)
            if not scene_err and ranked_scenes:
                overview_lines = ["Broad scene overview (use read_scene or cite member passages as needed):"]
                for pt, _sc in ranked_scenes:
                    members = [str(m)[:8] for m in (pt.payload.get("members") or [])[:4]]
                    summ = str(pt.payload.get("summary") or "").strip()[:260]
                    overview_lines.append(f"- scene[{str(pt.id)[:8]}] (passages {','.join(members)}): {summ}")
                lines.append("\n".join(overview_lines))
        except Exception:
            pass

    state.messages.append({"role": "user", "content": "\n\n".join(lines)})
    state.trace.append({
        "tool": "index prefill",
        "arguments": {"question": state.question},
        "seconds": round(time.perf_counter() - started, 2),
        "error": None,
        "result_ids": [str(row["id"])[:8] for row in [*location_rows, *shown_passages]],
    })


COMPACT_SYSTEM_PROMPT = """You answer questions about Stieg Larsson's Millennium trilogy (The Girl with the Dragon Tattoo, The Girl Who Played with Fire, The Girl Who Kicked the Hornet's Nest) strictly from retrieved passages — never from memory or outside knowledge.

Rules:
- Batch complementary searches in one turn and call submit_answer as soon as retrieved passages clearly answer every part of the question.
- A passage must explicitly state the answer, not merely mention the topic; use read_passage on a promising snippet when surrounding context (who is present, what happened just before/after) is needed before answering.
- Every claim, name, date, count, and detail in your answer MUST appear explicitly in the passages you cite in passage_ids — do NOT add extra background or facts from memory. When you use a fact from a neighbour passage returned by read_passage, include that neighbour's 8-char ID in passage_ids too (never rely on scene_context alone without citing a passage ID).
- NEVER guess or invent who a pronoun ('he'/'she') refers to, or a character's relationship or role (e.g., housekeeper, cousin, nephew, assistant), unless explicitly stated in a retrieved passage or scene_context. If a passage gives only a surname or first name, use just that name without adding missing parts or inventing a role.
- Check every part of the question (who, what, where, when, why, how many) and check false premises (e.g., whether a supposed victim is actually alive).
- For a death, crime, or disappearance, answer with the later true account over the official cover story (use true_account if needed).
- For "what happened" questions, cover the full sequence (arrival, discovery, confrontation, outcome). For "importance" questions, cover every distinct role. For names, units, or books, give the exact name from the passages.
- Keep answers concise (1-2 short paragraphs, no filler or search transcript), citing each factual sentence with exact 8-char passage IDs in square brackets like [a1b2c3d4], and list all cited IDs in passage_ids.
- If the books genuinely do not contain the answer, call submit_answer saying ONLY that the books do not contain this information (do not answer from outside knowledge), with no passage_ids."""


def system_prompt_for(settings: Any, system_prompt: str | None) -> str:
    """Return compact system prompt when compact_tool_schemas is enabled on the default Millennium prompt."""
    from app.agent.prompts import SYSTEM_PROMPT
    if getattr(settings, "compact_tool_schemas", False) and (system_prompt is None or system_prompt == SYSTEM_PROMPT):
        system_prompt = COMPACT_SYSTEM_PROMPT
    prompt = system_prompt or SYSTEM_PROMPT
    if getattr(settings, "first_pass_citations", False):
        prompt += (
            "\n\nYour first answer must be ready to return to the user: there is no separate citation-formatting step. "
            "Write the shortest complete answer that covers the question, omitting unrelated background. "
            "Put supporting [8-character passage IDs] immediately after each factual sentence, using the actual "
            "IDs returned by the tools. Supplying passage_ids alone does not cite a sentence. "
            "When calling submit_answer, include those inline citations inside the answer string and list the "
            "same IDs in passage_ids. Never attach a citation to a claim its passage does not support."
        )
    if getattr(settings, "prefill_turn1_fastpath", False):
        prompt = prompt.replace(
            "- A passage must explicitly state the answer, not merely mention the topic; use read_passage on a promising snippet when surrounding context (who is present, what happened just before/after) is needed before answering.",
            "- A passage must explicitly state the answer, not merely mention the topic. If prefilled passages already explicitly state the complete answer to every part of the question, call submit_answer immediately on Turn 1 without calling read_passage or extra searches; only call read_passage when needed text is cut off or surrounding context is missing.",
        )
    if getattr(settings, "native_plain_text_answers", False):
        prompt = (
            prompt
            .replace(
                "call submit_answer as soon as retrieved passages clearly answer every part of the question.",
                "reply directly in plain text (without calling another tool) as soon as retrieved passages clearly answer every part of the question.",
            )
            .replace(
                "call submit_answer immediately on Turn 1 without calling read_passage or extra searches",
                "reply directly in plain text with inline [xxxxxxxx] citations on Turn 1 without calling read_passage or extra searches",
            )
            .replace(
                "in the passages you cite in passage_ids — do NOT add extra background or facts from memory. When you use a fact from a neighbour passage returned by read_passage, include that neighbour's 8-char ID in passage_ids too",
                "in the passages you cite inline — do NOT add extra background or facts from memory. When you use a fact from a neighbour passage returned by read_passage, cite that neighbour's 8-char ID inline too",
            )
            .replace(
                "citing each factual sentence with exact 8-char passage IDs in square brackets like [a1b2c3d4], and list all cited IDs in passage_ids.",
                "citing each factual sentence with exact 8-char passage IDs in square brackets like [a1b2c3d4].",
            )
            .replace(
                "call submit_answer saying ONLY that the books do not contain this information (do not answer from outside knowledge), with no passage_ids.",
                "reply directly in plain text saying ONLY that the source texts do not contain this information (do not answer from outside knowledge), without citing unrelated passage IDs.",
            )
            .replace(
                "Supplying passage_ids alone does not cite a sentence. "
                "When calling submit_answer, include those inline citations inside the answer string and list the "
                "same IDs in passage_ids. ",
                "Reply directly in plain text when ready to answer (do not wrap your answer in a tool call). ",
            )
        )
    if getattr(settings, "prefill_gap_tool_escalation", False):
        prompt += (
            "\n\nPREFILL GAP ESCALATION RULE:\n"
            "- If the prefilled passages do NOT explicitly state a specific fine-grained detail requested by the question\n"
            "  (such as an exact name, date, number, verbatim quote, specific object, or precise attribute),\n"
            "  you MUST call semantic_search, keyword_search, or read_passage to find the exact supporting passage\n"
            "  before answering.\n"
            "- Do NOT guess, abstain, or answer from prefill alone when the specific detail is not explicitly stated\n"
            "  in the prefilled passages.\n"
            "- Escalation is required even if prefill appears topically relevant — relevance is not enough;\n"
            "  the passage must explicitly state the requested detail.\n"
            "- Only answer directly from prefill when the prefilled passages literally contain the exact requested detail\n"
            "  verbatim or in unambiguous equivalent wording."
        )
    if getattr(settings, "strict_out_of_corpus_abstention", False):
        prompt += (
            "\n\nSTRICT OUT-OF-CORPUS ABSTENTION RULE:\n"
            "- If the question asks about information that is NOT about the corpus documents\n"
            "  (e.g., general knowledge, scientific facts, historical events outside the books, current events),\n"
            "  you MUST abstain by stating ONLY that the source texts do not contain this information.\n"
            "- NEVER answer from pretraining memory, general knowledge, or outside information,\n"
            "  even if you are confident the answer is correct.\n"
            "- NEVER fabricate citations or claim that passages state something they do not.\n"
            "- If you are unsure whether the question is in-corpus or out-of-corpus,\n"
            "  search first; if no relevant passages are found, abstain."
        )
    if getattr(settings, "passage_strict_inline_citations", False):
        prompt += (
            "\n\nPASSAGE-STRICT INLINE CITATION RULE:\n"
            "- Every factual sentence in your answer MUST have an inline citation in the format [xxxxxxxx]\n"
            "  using the exact 8-character passage ID returned by the search/read_passage tools.\n"
            "- The cited passage must LITERALLY state the claim — not just be topically related.\n"
            "  If the passage only mentions the topic but doesn't state the specific fact (exact name,\n"
            "  number, date, quote), find another passage that does.\n"
            "- Do NOT paraphrase from scene summaries or teacher index prefill. Quote or closely follow\n"
            "  the exact wording of the cited passage.\n"
            "- For multi-claim answers, each claim must have its own supporting passage citation.\n"
            "- When using a fact from a neighbour passage returned by read_passage, cite that neighbour's\n"
            "  8-char ID inline at the specific sentence that uses it.\n"
            "- If no retrieved passage literally states a claim, omit that claim rather than citing a\n"
            "  loosely-related passage."
        )
    if getattr(settings, "concise_grounded_answers", False):
        prompt += (
            "\n\nCONCISE GROUNDED ANSWER RULE:\n"
            "- Answer directly in 2-4 crisp sentences (or compact bullets for multi-item lists).\n"
            "- Omit preamble, background not requested by the question, and repetitive recaps, while keeping every required fact and exact inline [xxxxxxxx] passage citation."
        )
    if getattr(settings, "teacher_hierarchy_tool", False):
        prompt += (
            "\n- For broad corpus/document overviews, plot summaries, or ambiguous high-level questions not already answered in prefill, call get_summary instead of searching passages; do NOT call get_summary for narrow factual details."
        )
    if getattr(settings, "teacher_events_tool", False):
        prompt += (
            "\n- For chronological order, before/after sequence, or tracing how a multi-step event unfolded when prefill lacks the timeline, call search_timeline instead of hopping across passages; do NOT call search_timeline for static factual details."
        )
    return prompt


def scene_context_for_passage(state: AgentState, full_passage_id: str) -> list[dict[str, Any]]:
    """Look up enclosing scene summaries in the scene index to disambiguate pronouns in read_passage."""
    if not getattr(state.settings, "smart_index_tools", False):
        return []
    backend_dedup = getattr(state.settings, "backend_dedup_fastpath", False)
    if backend_dedup and str(full_passage_id) in state.passage_scene_cache:
        return list(state.passage_scene_cache[str(full_passage_id)])
    try:
        from app.indexing.scenes import scene_collection
        from app.retrieval.search import qdrant_client
        from app.index_observability import qdrant_call, run_access
        from qdrant_client.http import models as qmodels

        from app.agent.tools.search import _collection_exists_cached
        scol = scene_collection(state.collection, state.config)
        client = qdrant_client()
        if not _collection_exists_cached(client, scol, use_cache=getattr(state.settings, "fast_retrieval_rerank", False)):
            return []
        points, _ = run_access(
            index_id=f"scene_collection:{scol}", access_method="scene_member_lookup",
            access_kind="member_read",
            operation=lambda: qdrant_call("scroll", scol, lambda: client.scroll(
                scol, scroll_filter=qmodels.Filter(
                    must=[qmodels.FieldCondition(key="members", match=qmodels.MatchValue(value=str(full_passage_id)))]
                ), limit=2, with_payload=True)),
            passage_ids=lambda result: list(dict.fromkeys(str(member) for point in result[0]
                                                          for member in (point.payload or {}).get("members", []))),
            index_ids=lambda result: [str(point.id) for point in result[0]],
            provenance=lambda result: {str(point.id): [str(pid) for pid in (point.payload or {}).get("members", [])]
                                       for point in result[0]})
        scenes = []
        for point in points:
            payload = point.payload or {}
            summary = str(payload.get("summary") or "").strip()
            if not summary:
                continue
            entry = {
                "scene_id": str(point.id)[:8],
                "summary": summary[:360] + ("…" if len(summary) > 360 else ""),
            }
            scenes.append(entry)
            if backend_dedup:
                for member in (payload.get("members") or []):
                    state.passage_scene_cache.setdefault(str(member), [])
                    if all(existing["scene_id"] != entry["scene_id"] for existing in state.passage_scene_cache[str(member)]):
                        state.passage_scene_cache[str(member)].append(entry)
        if backend_dedup:
            state.passage_scene_cache.setdefault(str(full_passage_id), scenes)
        return scenes
    except Exception:
        return []


def tool_specs_for(state: ExecutionState, default_specs_fn: Any) -> list[dict[str, Any]]:
    """Return compact 9-tool schemas when compact_tool_schemas is enabled, else the full released catalog."""
    if not getattr(state.settings, "compact_tool_schemas", False):
        return default_specs_fn()

    def spec(name: str, description: str, properties: dict[str, Any], required: list[str]) -> dict[str, Any]:
        return {
            "type": "function",
            "function": {
                "name": name,
                "description": description,
                "parameters": {"type": "object", "properties": properties, "required": required},
            },
        }

    q = {"type": "string", "description": "search query"}
    k = {"type": "integer", "description": "max hits (default 5, max 10)"}
    specs = [
        spec("keyword_search", "BM25 exact-word search for names, phrases, or rare terms.", {"query": q, "k": k}, ["query"]),
        spec("semantic_search", "Dense passage search with cross-encoder reranking.", {"query": q, "k": k}, ["query"]),
        spec("read_passage", "Read full passage by 8-char id with neighbours.",
             {"id": {"type": "string"}, "before": {"type": "integer"}, "after": {"type": "integer"}}, ["id"]),
        spec("search_scenes", "Search 6-passage scene summaries; pass people for two-person scenes, full=true for full passages.",
             {"query": q, "people": {"type": "array", "items": {"type": "string"}},
              "k": {"type": "integer"}, "full": {"type": "boolean"}}, []),
        spec("read_scene", "Read all passages of one scene by 8-char scene_id.",
             {"scene_id": {"type": "string"}}, ["scene_id"]),
        spec("true_account", "Find the true reveal behind an official account of a death, crime, or disappearance.",
             {"person": {"type": "string"}, "event": {"type": "string"}, "other_person": {"type": "string"}}, ["person"]),
    ]
    if not getattr(state.settings, "disable_unused_indexes", False):
        specs.extend([
            spec("entity_card", "Character/entity card: spelling, ranked facts, and links.",
                 {"name": {"type": "string"}, "about": {"type": "string"}}, ["name"]),
            spec("find_connections", "Entity-card facts and edges linking two people.",
                 {"person_a": {"type": "string"}, "person_b": {"type": "string"}}, ["person_a", "person_b"]),
        ])
    if getattr(state.settings, "teacher_hierarchy_tool", False):
        specs.append(
            spec("get_summary", "Read audited corpus, document, subplot, reversal, or chapter summaries with grounded passage IDs. Use only for broad overview, plot summary, or ambiguous high-level questions.",
                 {"scope": {"type": "string", "description": "corpus, document, subplots, reversals, or chapters (default corpus)"},
                  "query": {"type": "string", "description": "optional topic, title, or document ordinal"}}, []),
        )
    if getattr(state.settings, "teacher_events_tool", False):
        specs.append(
            spec("search_timeline", "Query audited chronological events with grounded passage IDs. Use only for event order, before/after sequence, or tracing how a multi-step plot event unfolded.",
                 {"query": {"type": "string", "description": "optional topic or event keywords"},
                  "people": {"type": "array", "items": {"type": "string"}, "description": "optional character/entity names"},
                  "limit": {"type": "integer", "description": "max events (default 6, max 12)"}}, []),
        )
    if not getattr(state.settings, "native_plain_text_answers", False):
        specs.append(
            spec("submit_answer", "Finish with a concise, complete cited answer and supporting 8-char passage_ids.",
                 {"answer": {"type": "string"}, "passage_ids": {"type": "array", "items": {"type": "string"}}}, ["answer"]),
        )
    return specs


def should_skip_coverage_rewrite(
    state: AgentState, answer: str, ids: list[str], covered: set[str]
) -> bool:
    """Skip redundant coverage rewrite when confrontation and outcome are already well-cited."""
    if getattr(state.settings, "teacher_compact_grounding", False):
        from app.evaluation.judges import is_explicit_abstention
        cited = bool(re.search(r"\[(?:E\d+|[0-9a-fA-F]{8})\]", answer or ""))
        if len(ids) >= 1 and cited and len((answer or "").strip()) >= 120 and not is_explicit_abstention(answer):
            return True
    if getattr(state.settings, "skip_wasted_coverage_rewrite", False):
        from app.evaluation.judges import is_explicit_abstention
        cited = bool(re.search(r"\[(?:E\d+|[0-9a-fA-F]{8})\]", answer or ""))
        if len(ids) >= 2 and cited and len((answer or "").strip()) >= 180 and not is_explicit_abstention(answer):
            return True
    if not getattr(state.settings, "skip_redundant_synthesis", False):
        return False
    return (
        len(ids) >= 3
        and "confrontation" in covered
        and "outcome" in covered
        and len((answer or "").strip()) >= 400
    )


def maybe_handle_verification(
    state: AgentState, answer: str, ids: list[str], extra_ids: list[str] | tuple[str, ...] = ()
) -> tuple[bool, str] | None:
    """Short-circuit or run compact gated verification according to state.settings.verification_mode.

    Returns None to fall through to the legacy _verify_submission implementation.
    """
    mode = getattr(state.settings, "verification_mode", "always")
    if mode == "always":
        return None
    if mode == "off":
        return True, "verification skipped (off)"

    # mode == "gated": skip verification for ordinary answers and explicit abstentions;
    # only verify high-risk false-premise/contradiction cases using compact single-passage snippets.
    from app.agent.submission import _looks_like_abstention
    if _looks_like_abstention(answer):
        return True, "verification skipped (abstention)"
    if not state.premise_evidence:
        return True, "verification skipped (low risk)"

    checked = list(dict.fromkeys([*ids[:4], *list(extra_ids)[:2]]))
    blocks = []
    for position, short in enumerate(checked, 1):
        row = state.evidence.get(short)
        if not row:
            continue
        blocks.append(
            f"[E{position}] id={short} | {row.get('book')} | {row.get('chapter')}\n"
            f"{(row.get('text') or '')[:700]}"
        )
    if not blocks:
        return True, "verification skipped (no passages)"
    prompt = (
        f"Question: {state.question}\n\nProposed answer: {answer}\n\nPassages:\n"
        + "\n\n".join(blocks)
        + "\n\nCheck for contradictions or false premises (e.g. claiming someone was killed if a passage shows "
          "they are alive). Reply with JSON only: {\"supported\": true or false, \"reason\": \"one sentence\"}"
    )
    try:
        reply = _tracked_agent_chat(
            state,
            [{"role": "system", "content": "You check whether evidence contradicts or fails to support an answer."},
             {"role": "user", "content": prompt}],
            None,
            "submission verification",
            num_predict=120,
        )
        content = ((reply.get("message") or {}).get("content") or "").strip()
        match = re.search(r"\{.*\}", content, re.S)
        verdict = json.loads(match.group(0)) if match else {}
        return bool(verdict.get("supported", False)), str(verdict.get("reason") or "")
    except (ValueError, TypeError, KeyError, AttributeError):
        return False, "verifier reply could not be parsed"
    except Exception as exc:
        if state.settings.provider == "openai":
            raise
        return False, f"verifier failed: {type(exc).__name__}"

