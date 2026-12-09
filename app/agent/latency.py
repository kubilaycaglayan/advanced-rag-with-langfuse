"""Opt-in latency optimization helpers kept outside released instruction fingerprints."""
from __future__ import annotations

from app.agent.protocol import _parse_text_tool
from app.agent.state import AgentRuntime, AgentState, ExecutionState
from app.agent.submission import _synthesize, draft_budget_answer
from app.models.agent import _tracked_agent_chat
from typing import Any
import json
import re


_FINAL_TURN_WARNING = (
    "Final turn: this is your last step before the budget limit. Do not run more searches. "
    "Call submit_answer now with a concise, complete answer (1 short paragraph, 3-5 sentences covering all key facts "
    "and people) using the evidence already gathered. Cite only exact 8-character passage IDs from the tool results "
    "above in square brackets [xxxxxxxx]. If the passages do not contain the answer, call submit_answer saying so with no passage_ids."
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
    """Allow submit_answer on the final turn without failing min_tool_calls."""
    return (
        state.settings.final_turn_warning
        and state.settings.max_turns > 0
        and state.turns >= state.settings.max_turns
    )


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
