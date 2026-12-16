"""agent / tools / submission responsibilities."""
from __future__ import annotations

from app.agent.state import AgentState
from app.agent.tools.coverage import _coverage_gap
from app.agent.straightforward import is_straightforward_question
from typing import Any
import re


def minimum_tool_calls(state: AgentState, *, for_submission: bool = False) -> int:
    """Effective investigation floor, with an optional wording-based simple path."""
    if (getattr(state.settings, "final_turn_warning", False)
            and getattr(state.settings, "max_turns", 0) > 0
            and getattr(state, "turns", 0) >= state.settings.max_turns):
        return 0
    minimum = state.settings.min_tool_calls
    if (is_straightforward_question(state.question)
            and state.settings.straightforward_min_tool_calls < minimum):
        minimum = state.settings.straightforward_min_tool_calls
    if for_submission and state.speech_hint:
        minimum = min(minimum, 1)
    if (for_submission and getattr(state.settings, "prefill_turn1_fastpath", False)
            and state.evidence):
        minimum = min(minimum, 1)
    if (not for_submission and getattr(state.settings, "concise_decode_budget", False)
            and state.evidence):
        if getattr(state.settings, "prefill_turn1_fastpath", False):
            minimum = 0
        else:
            minimum = max(0, minimum - 1)
    return minimum


def _tool_submit_answer(state: AgentState, args: dict[str, Any]) -> tuple[dict[str, Any], bool]:
    answer = str(args.get("answer") or "").strip()
    if not answer:
        return {"error": "answer is required"}, False
    raw_ids = args.get("passage_ids") or []
    if isinstance(raw_ids, str):
        raw_ids = re.split(r"[\s,]+", raw_ids)
    ids: list[str] = []
    unknown: list[str] = []
    for wanted in raw_ids:
        text = str(wanted).strip().strip("[]")
        if not text:
            continue
        short = text[:8].casefold()
        if short in state.evidence:
            if short not in ids:
                ids.append(short)
        else:
            unknown.append(text)
    if not state.evidence and not ids:
        return {"error": "no evidence yet: search the books before answering"}, False
    minimum = minimum_tool_calls(state, for_submission=True)
    if state.tool_calls < minimum:
        return {"error": f"submission rejected: make at least {minimum} tool calls before answering "
                         f"(you have made {state.tool_calls})"}, False
    if unknown and not (ids and state.settings.final_turn_warning
                        and state.settings.max_turns > 0 and state.turns >= state.settings.max_turns):
        return {"error": f"unknown passage ids: {unknown}. Use the 8-character ids the tools returned."}, False
    gap = _coverage_gap(state, answer)
    if gap:
        return gap, False
    labels = {short: f"[E{position}]" for position, short in enumerate(ids, 1)}
    cited = re.findall(r"\[([0-9a-fA-F]{8})\]", answer)

    def replace(match: re.Match[str]) -> str:
        short = match.group(1).casefold()
        return labels.get(short, match.group(0))

    rewritten = re.sub(r"\[([0-9a-fA-F]{8})\]", replace, answer)
    return {"answer": rewritten, "raw_answer": answer, "passage_ids": ids,
            "cited_ids": list(dict.fromkeys(item.casefold() for item in cited)),
            "uncited": bool(ids) and not any(item.casefold() in ids for item in cited)}, True
