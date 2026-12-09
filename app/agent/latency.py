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

_TOOL_SCHEMA_TOKEN_ESTIMATE = 2200


def maybe_append_final_turn_warning(state: ExecutionState) -> None:
    """Append a KV-cache-friendly reminder on the last allowed model turn."""
    if not state.settings.final_turn_warning:
        return
    if state.settings.max_turns <= 1 or state.turns != state.settings.max_turns:
        return
    if state.messages and state.messages[-1].get("content") == _FINAL_TURN_WARNING:
        return
    state.messages.append({"role": "user", "content": _FINAL_TURN_WARNING})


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

    # mode == "preserve_cache": keep exact tool_specs and append-only messages so Ollama
    # reuses the KV cache from the last turn instead of re-prefilling from token 0.
    final_messages = [dict(message) for message in state.messages]
    final_messages.append({"role": "user", "content": _PRESERVE_CACHE_BUDGET_PROMPT})
    reply = _tracked_agent_chat(
        state, final_messages, runtime.tool_specs or None, "forced answer",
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


def should_skip_abstention_synthesis(
    state: AgentState, answer: str, ids: list[str], stopped: str, cited: bool
) -> bool:
    """Skip redundant abstention synthesis for clean out-of-corpus abstentions and well-cited answers."""
    if not getattr(state.settings, "skip_redundant_synthesis", False):
        return False
    from app.agent.submission import _looks_like_abstention
    from app.evaluation.judges import is_explicit_abstention

    if stopped == "submit" and not ids and state.tool_calls >= 2 and _looks_like_abstention(answer):
        return True
    if len(ids) >= 2 and cited and len((answer or "").strip()) >= 200 and not is_explicit_abstention(answer):
        return True
    return False


def should_skip_coverage_rewrite(
    state: AgentState, answer: str, ids: list[str], covered: set[str]
) -> bool:
    """Skip redundant coverage rewrite when confrontation and outcome are already well-cited."""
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

