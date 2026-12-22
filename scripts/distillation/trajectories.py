"""Turn the exact v2.33 conversation into assistant targets after evaluation."""
import re
from copy import deepcopy

from app.evaluation.judges import is_explicit_abstention

HEX_ID = re.compile(r"\[([0-9a-fA-F]{8})\]")
DISPLAY_ID = re.compile(r"\[E(\d+)\]")
SEARCH = {"semantic_search", "keyword_search", "search_scenes"}


def quality_error(question, output, scores):
    correct = scores["answer_correctness_v2"]
    support = scores.get("citation_support_v1")
    if correct < 0.9:
        return "correctness"
    if question["kind"] == "unanswerable":
        explicit = is_explicit_abstention(output["answer"]) or bool(re.fullmatch(
            r"(?:the )?(?:source texts?|sources?) (?:do|does) not contain "
            r"(?:this|the requested) information[.!]?", output["answer"].strip(), re.IGNORECASE))
        if (explicit and not output["citations"]
                and (support == 1 or scores.get("citation_support_v1_status") == "not_applicable")):
            return None
        return "unverified_abstention"
    if support != 1:
        return "support"
    if not output["citations"]:
        return "uncited"
    return None


def clean(turns, output):
    """Keep only successful actions and the exact evaluated answer with original passage IDs."""
    if not turns or turns[-1]["purpose"] not in ("tool selection and answer", "forced answer"):
        return None, "alternate_finalizer"
    if any(step.get("error") for step in output["agent_trace"]):
        return None, "tool_error"
    last = turns[-1]
    if last["response"]["message"].get("tool_calls") or not last["request"].get("tools"):
        return None, "missing_final_answer"
    messages = deepcopy(last["request"]["messages"])
    tools = last["request"]["tools"]
    allowed = {tool["function"]["name"] for tool in tools}
    pending = []
    actions = 0
    for message in messages:
        if message["role"] == "assistant":
            calls = message.get("tool_calls")
            if not calls or pending:
                return None, "rejected_draft"
            message["content"] = ""
            actions += 1
            for call in calls:
                function = call["function"]
                if function["name"] not in allowed or not isinstance(function.get("arguments"), dict):
                    return None, "invalid_action"
                pending.append(call["id"])
        elif message["role"] == "tool" and (not pending or pending.pop(0) != message.get("tool_call_id")):
            return None, "unpaired_result"
    if pending or actions != len(turns) - 1:
        return None, "incomplete_history"

    # Reconstruct only the answer actually scored. Display labels index the
    # ordered passage IDs returned by the same run, starting at one.
    ids = output["passage_ids"]
    answer = output["answer"].strip()
    if any(not 1 <= int(i) <= len(ids) for i in DISPLAY_ID.findall(answer)):
        return None, "invalid_label"
    answer = DISPLAY_ID.sub(lambda m: f"[{ids[int(m[1]) - 1]}]", answer)
    answer = re.sub(r"^(?:Certainly|Of course|Sure)[!.:,]\s+", "", answer, flags=re.IGNORECASE)
    if not answer or re.search(r"</?(?:think|tool_call|tool_response)>|<\|im_", answer):
        return None, "protocol_leak"
    referenced = {x.lower() for x in HEX_ID.findall(answer)}
    observed = "\n".join(m.get("content", "") for m in messages if m["role"] in ("tool", "user"))
    quoted_ids = {x.lower() for x in HEX_ID.findall(last["response"]["message"]["content"])}
    if (not referenced.issubset(quoted_ids) or referenced != set(ids)
            or any(pid not in observed.lower() for pid in referenced)):
        return None, "unsupported_id"
    messages.append({"role": "assistant", "content": answer})
    return {"messages": messages, "tools": tools}, None


def independent_batch(example):
    """Only combine searches that can be formed entirely from the first prompt."""
    messages = example["messages"]
    indices = [i for i, m in enumerate(messages) if m["role"] == "assistant"]
    if len(indices) < 3:
        return None
    first, second = indices[:2]
    if any(m["role"] != "tool" for m in messages[first + 1:second]):
        return None
    calls = messages[first]["tool_calls"] + messages[second]["tool_calls"]
    if any(c["function"]["name"] not in SEARCH for c in calls):
        return None
    initial = " ".join(m["content"] for m in messages[:first] if m["role"] == "user")
    available = set(re.findall(r"\w+", initial.casefold()))
    for call in messages[second]["tool_calls"]:
        args = call["function"]["arguments"]
        if not set(args) <= {"query", "k", "people", "full"}:
            return None
        query = args.get("query")
        people = args.get("people", [])
        if not isinstance(query, str) or not query.strip() or not isinstance(people, list):
            return None
        words = re.findall(r"\w+", (query + " " + " ".join(map(str, people))).casefold())
        if not set(words) <= available:
            return None
    # Replay supplies fresh tool results and call IDs, including later dependent reads.
    batch = [{"function": deepcopy(c["function"])} for c in calls]
    return [{"role": "assistant", "content": "", "tool_calls": batch},
            *(m for m in messages[second + 1:] if m["role"] == "assistant")]
