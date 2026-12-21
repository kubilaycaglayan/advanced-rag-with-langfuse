"""Qwen3 assistant-only training examples using native non-thinking turn boundaries."""
import json
import re
from dataclasses import dataclass

import torch

TOOL = re.compile(r"<tool_call>\n(.*?)\n</tool_call>", re.DOTALL)


@dataclass
class Turn:
    input_ids: torch.Tensor
    labels: torch.Tensor
    start: int
    tool_turn: bool

    @property
    def targets(self):
        return self.labels.numel() - self.start


def tool_objects(text):
    return [json.loads(value) for value in TOOL.findall(text)]


def render(tokenizer, messages, tools, *, prompt):
    return tokenizer.apply_chat_template(
        messages, tools=tools, tokenize=False, add_generation_prompt=prompt, enable_thinking=False,
    )


def completion(tokenizer, messages, tools, index):
    """Render the exact prefix seen when generating this turn, including the blank thinking block."""
    prefix = render(tokenizer, messages[:index], tools, prompt=True)
    chat = render(tokenizer, messages[:index + 1], tools, prompt=False)
    if not chat.startswith(prefix) or not prefix.endswith("<think>\n\n</think>\n\n"):
        raise ValueError("Native non-thinking assistant prefix mismatch")
    target = chat[len(prefix):].removesuffix("\n")
    if not target.endswith("<|im_end|>") or "<think>" in target:
        raise ValueError("Unexpected assistant boundary")
    message = messages[index]
    calls = message.get("tool_calls") or []
    body = target.removesuffix("<|im_end|>")
    if calls:
        functions = [{"name": call["function"]["name"], "arguments": call["function"]["arguments"]}
                     for call in calls]
        if TOOL.sub("", body).strip() or tool_objects(body) != functions:
            raise ValueError("Tool target contains prose or changed the structured calls")
    elif body != message["content"]:
        raise ValueError("Native template changed the answer")
    return prefix, target


def encode(tokenizer, example, context=16384):
    messages, tools = example["messages"], example["tools"]
    turns = []
    for index, message in enumerate(messages):
        if message["role"] != "assistant":
            continue
        prompt, target = completion(tokenizer, messages, tools, index)
        before = tokenizer.encode(prompt, add_special_tokens=False)
        after = tokenizer.encode(target, add_special_tokens=False)
        ids = before + after
        if len(ids) > context:
            raise ValueError(f"Context overflow in {example['teacher_trace']}: {len(ids)} tokens")
        if after[-1] != tokenizer.eos_token_id or tokenizer.decode(ids) != prompt + target:
            raise ValueError("Tokenizer round trip failed")
        # Every assistant turn has its own inference prefix. Previous replies
        # contribute exactly once, as targets of their own examples.
        inputs = torch.tensor(ids, dtype=torch.long)
        labels = inputs.clone()
        labels[:len(before)] = -100
        turns.append(Turn(inputs, labels, len(before), bool(message.get("tool_calls"))))
    if not turns or turns[-1].tool_turn:
        raise ValueError("Missing final target")
    return turns
