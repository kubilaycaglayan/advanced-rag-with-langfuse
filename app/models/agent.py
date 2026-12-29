"""models / agent responsibilities."""
from __future__ import annotations

from app.models.agent_context import measure_request, record_request
from app.models.keep_alive import agent_keep_alive_value
from app.answering.streaming import current_answer_stream
from app.ttft import measure_generation
from app.settings_definitions import runtime_limits
from app.agent.state import AgentSettings
from app.agent.state import AgentState
from app.context.conversation import _compact
from app.observability import observation
from app.observability import update as update_observation
from typing import Any, Iterator
import json
import logging
import os
import requests


logger = logging.getLogger(__name__)


def _emit_text(on_token: Any, on_content: Any, text: str, *, streamed: bool) -> None:
    """Notify TTFT measurement before preserving the existing token callback."""
    if on_content is not None:
        try:
            on_content(text, streamed=streamed)
        except Exception:
            pass
    if on_token is not None:
        on_token(text)


class _StreamUnavailable(Exception):
    pass


_STREAM_ERRORS = (requests.exceptions.ConnectionError, requests.exceptions.Timeout,
                  requests.exceptions.ChunkedEncodingError)
_STREAM_FALLBACK_ERRORS = _STREAM_ERRORS + (_StreamUnavailable,)


def _emit_output_delta(on_output_delta: Any) -> None:
    if on_output_delta is not None:
        try:
            on_output_delta()
        except Exception:
            pass


def _ollama_chat(messages: list[dict[str, Any]], tools: list[dict[str, Any]] | None, settings: AgentSettings,
                 *, compact: bool = True, num_predict: int | None = None,
                 on_tool_call: Any = None, on_token: Any = None,
                 _allow_stream: bool = True, on_content: Any = None,
                 on_output_delta: Any = None,
                 stream_for_measurement: bool = False) -> dict[str, Any]:
    base = os.getenv("OLLAMA_URL", "http://127.0.0.1:11434").rstrip("/")
    streaming_tools = bool(on_tool_call is not None and tools
                           and getattr(settings, "streaming_tool_pipeline", False))
    content_stream = bool(on_content is not None and stream_for_measurement)
    # Do not change tool-call semantics for pipelines that have not enabled the
    # established tool-streaming path.  Tool-free final answers can stream directly.
    token_stream = bool((on_token is not None or content_stream) and (not tools or streaming_tools))
    use_stream = bool(_allow_stream and (token_stream or streaming_tools))
    payload: dict[str, Any] = {"model": settings.model, "messages": messages, "stream": use_stream,
                               "think": settings.think,
                               "options": {"temperature": 0, "num_ctx": settings.context_length,
                                           "num_predict": settings.num_predict if num_predict is None else num_predict}}
    keep_alive = agent_keep_alive_value()
    if keep_alive is not None:
        payload["keep_alive"] = keep_alive
    if tools:
        payload["tools"] = tools
        if compact:
            from app.agent.latency import compaction_budget_for
            _compact(messages, budget=compaction_budget_for(settings))
    record_request(payload, messages, settings, "ollama")
    response = None
    emitted = False
    try:
        response = requests.post(base + "/api/chat", json=payload,
                                 timeout=(runtime_limits().http_connect_seconds, runtime_limits().ollama_read_seconds),
                                 stream=use_stream)
        response.raise_for_status()
        if not use_stream or not hasattr(response, "iter_lines") or _is_json_response(response):
            result = response.json()
            message = result.get("message") or {}
            # A non-streaming fallback still gives the UI one complete answer event.
            if (on_token is not None or on_content is not None) and not message.get("tool_calls"):
                content = message.get("content") or ""
                if content:
                    _emit_text(on_token, on_content, content, streamed=False)
            if (on_token is not None or use_stream) and on_tool_call is not None:
                for call in message.get("tool_calls") or []:
                    try:
                        on_tool_call(call)
                    except Exception:
                        pass
            return result
        content_parts: list[str] = []
        tool_calls: list[dict[str, Any]] = []
        final_chunk: dict[str, Any] = {}
        last_chunk: dict[str, Any] = {}
        for line in response.iter_lines(decode_unicode=False):
            if not line:
                continue
            if isinstance(line, bytes):
                line = line.decode("utf-8")
            chunk = json.loads(line)
            last_chunk = chunk
            msg = chunk.get("message") or {}
            if msg.get("content"):
                content = str(msg["content"])
                content_parts.append(content)
                emitted = True
                _emit_text(on_token, on_content, content, streamed=True)
            if msg.get("tool_calls"):
                _emit_output_delta(on_output_delta)
                for tc in msg["tool_calls"]:
                    tool_calls.append(tc)
                    emitted = True
                    if on_tool_call is not None:
                        try:
                            on_tool_call(tc)
                        except Exception:
                            pass
            if chunk.get("done"):
                final_chunk = chunk
        result = dict(final_chunk or last_chunk)
        result["message"] = {"role": "assistant", "content": "".join(content_parts), "tool_calls": tool_calls}
        return result
    except (requests.exceptions.ConnectionError, requests.exceptions.Timeout,
            requests.exceptions.ChunkedEncodingError):
        # Retry only before any output was emitted; a mid-stream retry could duplicate
        # answer text or tool side effects.
        if use_stream and (on_token is not None or content_stream) and not emitted and _allow_stream:
            return _ollama_chat(messages, tools, settings, compact=compact, num_predict=num_predict,
                                on_tool_call=on_tool_call, on_token=on_token, _allow_stream=False,
                                on_content=on_content, on_output_delta=on_output_delta,
                                stream_for_measurement=stream_for_measurement)
        raise
    finally:
        if response is not None:
            close = getattr(response, "close", None)
            if close is not None:
                close()


def _emit_buffered_answer(on_token: Any, message: dict[str, Any], on_content: Any = None) -> None:
    if (on_token is None and on_content is None) or message.get("tool_calls"):
        return
    content = message.get("content") or ""
    if content:
        _emit_text(on_token, on_content, content, streamed=False)


def _is_json_response(response: Any) -> bool:
    headers = getattr(response, "headers", {}) or {}
    return "application/json" in str(headers.get("content-type", "")).lower()


def _iter_sse_data(response: Any) -> Iterator[str]:
    if not hasattr(response, "iter_lines") or _is_json_response(response):
        raise _StreamUnavailable()
    data: list[str] = []
    for raw in response.iter_lines(decode_unicode=False):
        if not raw:
            if data:
                yield "\n".join(data)
                data = []
            continue
        line = raw.decode("utf-8") if isinstance(raw, bytes) else raw
        if line.startswith(":"):
            continue
        if line.startswith("data:"):
            data.append(line[5:].lstrip())
    if data:
        yield "\n".join(data)


def _normalize_responses_result(result: dict[str, Any], settings: AgentSettings) -> dict[str, Any]:
    text_parts: list[str] = []
    normalized_calls = []
    for output in result.get("output") or []:
        if output.get("type") == "function_call":
            try:
                arguments = json.loads(output.get("arguments") or "{}")
            except (json.JSONDecodeError, TypeError):
                arguments = {}
            normalized_calls.append({"id": output.get("call_id"), "function": {
                "name": output.get("name"), "arguments": arguments}})
        elif output.get("type") == "message":
            text_parts.extend(part.get("text", "") for part in output.get("content") or []
                              if part.get("type") == "output_text")
    usage = result.get("usage") or {}
    input_details = usage.get("input_tokens_details") or {}
    output_details = usage.get("output_tokens_details") or {}
    return {"message": {"content": "".join(text_parts), "tool_calls": normalized_calls},
            "provider_prompt_tokens_available": "input_tokens" in usage,
            "prompt_eval_count": usage.get("input_tokens", 0), "eval_count": usage.get("output_tokens", 0),
            "provider_usage": {"provider": "openai", "model": settings.model,
                               "prompt_tokens": usage.get("input_tokens", 0),
                               "completion_tokens": usage.get("output_tokens", 0),
                               "total_tokens": usage.get("total_tokens", 0),
                               "cached_prompt_tokens": input_details.get("cached_tokens", 0),
                               "reasoning_tokens": output_details.get("reasoning_tokens", 0)}}


def _normalize_chat_result(result: dict[str, Any], settings: AgentSettings) -> dict[str, Any]:
    choice = (result.get("choices") or [{}])[0]
    message = choice.get("message") or {}
    normalized_calls = []
    for call in message.get("tool_calls") or []:
        function = call.get("function") or {}
        arguments = function.get("arguments") or "{}"
        try:
            arguments = json.loads(arguments) if isinstance(arguments, str) else arguments
        except (json.JSONDecodeError, TypeError):
            arguments = {}
        normalized_calls.append({"id": call.get("id"), "function": {
            "name": function.get("name"), "arguments": arguments}})
    usage = result.get("usage") or {}
    prompt_details = usage.get("prompt_tokens_details") or {}
    completion_details = usage.get("completion_tokens_details") or {}
    return {"message": {"content": message.get("content") or "", "tool_calls": normalized_calls},
            "provider_prompt_tokens_available": "prompt_tokens" in usage,
            "prompt_eval_count": usage.get("prompt_tokens", 0),
            "eval_count": usage.get("completion_tokens", 0),
            "provider_usage": {"provider": "openai", "model": settings.model,
                               "prompt_tokens": usage.get("prompt_tokens", 0),
                               "completion_tokens": usage.get("completion_tokens", 0),
                               "total_tokens": usage.get("total_tokens", 0),
                               "cached_prompt_tokens": prompt_details.get("cached_tokens", 0),
                               "reasoning_tokens": completion_details.get("reasoning_tokens", 0)}}


def _openai_responses_stream(url: str, payload: dict[str, Any], headers: dict[str, str],
                             timeout: Any, settings: AgentSettings, on_token: Any,
                             on_content: Any = None, on_output_delta: Any = None) -> dict[str, Any]:
    response = requests.post(url, json=payload, headers=headers, timeout=timeout, stream=True)
    try:
        if not response.ok:
            try:
                detail = (response.json().get("error") or {}).get("message")
            except (ValueError, AttributeError):
                detail = None
            raise RuntimeError(f"OpenAI Responses query-agent request failed (HTTP {response.status_code}): {detail or 'no error detail returned'}")
        result = None
        output_items: dict[str, dict[str, Any]] = {}
        text_parts: list[str] = []
        usage: dict[str, Any] = {}
        emitted = False
        for data in _iter_sse_data(response):
            if data.strip() == "[DONE]":
                break
            event = json.loads(data)
            kind = event.get("type", "")
            if kind == "response.output_text.delta":
                text = event.get("delta") or ""
                if text:
                    text_parts.append(text)
                    emitted = True
                    _emit_output_delta(on_output_delta)
                    _emit_text(on_token, on_content, text, streamed=True)
            elif kind == "response.function_call_arguments.delta":
                if event.get("delta"):
                    _emit_output_delta(on_output_delta)
            elif kind in {"response.output_item.added", "response.output_item.done"}:
                item = event.get("item") or {}
                if item:
                    if kind == "response.output_item.added" and item.get("type") == "function_call":
                        _emit_output_delta(on_output_delta)
                    key = str(item.get("id") or item.get("call_id") or f"index-{len(output_items)}")
                    output_items[key] = item
            elif kind == "response.completed":
                result = event.get("response") or result
                usage = (event.get("response") or {}).get("usage") or usage
            elif event.get("usage"):
                usage = event["usage"]
        if result is None:
            output = list(output_items.values())
            if text_parts and not any(item.get("type") == "message" for item in output):
                output.append({"type": "message", "content": [{"type": "output_text", "text": "".join(text_parts)}]})
            result = {"output": output, "usage": usage}
        normalized = _normalize_responses_result(result, settings)
        if not emitted:
            _emit_buffered_answer(on_token, normalized["message"], on_content)
        return normalized
    finally:
        close = getattr(response, "close", None)
        if close is not None:
            close()


def _openai_chat_stream(url: str, payload: dict[str, Any], headers: dict[str, str],
                        timeout: Any, settings: AgentSettings, on_token: Any,
                        on_content: Any = None, on_output_delta: Any = None) -> dict[str, Any]:
    response = requests.post(url, json=payload, headers=headers, timeout=timeout, stream=True)
    try:
        if not response.ok:
            try:
                detail = (response.json().get("error") or {}).get("message")
            except (ValueError, AttributeError):
                detail = None
            raise RuntimeError(f"OpenAI query-agent request failed (HTTP {response.status_code}): {detail or 'no error detail returned'}")
        content_parts: list[str] = []
        calls: dict[int, dict[str, Any]] = {}
        usage: dict[str, Any] = {}
        final_message = None
        emitted = False
        for data in _iter_sse_data(response):
            if data.strip() == "[DONE]":
                break
            chunk = json.loads(data)
            if chunk.get("usage"):
                usage = chunk["usage"]
            choices = chunk.get("choices") or []
            if not choices:
                continue
            choice = choices[0]
            if choice.get("message"):
                final_message = choice["message"]
            delta = choice.get("delta") or {}
            content = delta.get("content") or ""
            if content:
                content_parts.append(content)
                emitted = True
                _emit_output_delta(on_output_delta)
                _emit_text(on_token, on_content, content, streamed=True)
            for call in delta.get("tool_calls") or []:
                _emit_output_delta(on_output_delta)
                index = call.get("index")
                if not isinstance(index, int):
                    index = len(calls)
                current = calls.setdefault(index, {"id": None, "function": {"name": "", "arguments": ""}})
                if call.get("id"):
                    current["id"] = call["id"]
                function = call.get("function") or {}
                if function.get("name"):
                    current["function"]["name"] = function["name"]
                arguments = function.get("arguments")
                if arguments:
                    if not isinstance(arguments, str):
                        arguments = json.dumps(arguments, ensure_ascii=False)
                    current["function"]["arguments"] += arguments
        if final_message is not None and not content_parts and not calls:
            message = final_message
        else:
            message = {"content": "".join(content_parts),
                       "tool_calls": [calls[index] for index in sorted(calls)]}
        normalized = _normalize_chat_result({"choices": [{"message": message}], "usage": usage}, settings)
        if not emitted:
            _emit_buffered_answer(on_token, normalized["message"], on_content)
        return normalized
    finally:
        close = getattr(response, "close", None)
        if close is not None:
            close()


def _agent_chat(messages: list[dict[str, Any]], tools: list[dict[str, Any]] | None,
                settings: AgentSettings, *, compact: bool = True, num_predict: int | None = None,
                on_tool_call: Any = None, on_token: Any = None,
                _allow_stream: bool = True, on_content: Any = None,
                on_output_delta: Any = None,
                stream_for_measurement: bool = False) -> dict[str, Any]:
    """Call the configured query-agent provider and normalize its response to the Ollama chat shape."""
    content_stream = bool(on_content is not None and stream_for_measurement)
    if settings.provider == "ollama":
        return _ollama_chat(messages, tools, settings, compact=compact, num_predict=num_predict,
                            on_tool_call=on_tool_call, on_token=on_token, _allow_stream=_allow_stream,
                            on_content=on_content, on_output_delta=on_output_delta,
                            stream_for_measurement=stream_for_measurement)
    if settings.provider != "openai":
        raise ValueError(f"unsupported query-agent provider {settings.provider!r}")
    api_key = os.getenv("OPENAI_API_KEY", "").strip()
    if not api_key:
        raise RuntimeError("OPENAI_API_KEY is required for the OpenAI query agent")
    if tools and compact:
        from app.agent.latency import compaction_budget_for
        _compact(messages, budget=compaction_budget_for(settings))
    if settings.reasoning_effort != "none":
        response_input: list[dict[str, Any]] = []
        for item in messages:
            role = item.get("role")
            if role == "tool":
                call_id = item.get("tool_call_id")
                if call_id:
                    response_input.append({"type": "function_call_output", "call_id": call_id,
                                           "output": item.get("content") or ""})
                else:
                    response_input.append({"role": "user", "content": f"Tool result: {item.get('content') or ''}"})
            elif role == "assistant" and item.get("tool_calls"):
                if item.get("content"):
                    response_input.append({"role": "assistant", "content": item["content"]})
                for call in item["tool_calls"]:
                    function = call.get("function") or {}
                    arguments = function.get("arguments") or {}
                    if not isinstance(arguments, str):
                        arguments = json.dumps(arguments, ensure_ascii=False)
                    response_input.append({"type": "function_call", "call_id": call.get("id"),
                                           "name": function.get("name"), "arguments": arguments})
            else:
                response_input.append({"role": role, "content": item.get("content") or ""})
        payload: dict[str, Any] = {"model": settings.model, "input": response_input,
                                   "max_output_tokens": settings.num_predict,
                                   "reasoning": {"effort": settings.reasoning_effort}}
        if settings.disable_provider_prompt_cache:
            # Explicit-only mode with no prompt_cache_breakpoint disables both
            # implicit provider-cache reads and writes on GPT-5.6+ APIs.
            payload["prompt_cache_options"] = {"mode": "explicit"}
        if tools:
            payload["parallel_tool_calls"] = False
            payload["tools"] = [{"type": "function", **(tool.get("function") or {}), "strict": False}
                                for tool in tools]
            payload["tool_choice"] = "auto"
        if (on_token is not None or content_stream) and _allow_stream:
            payload["stream"] = True
            record_request(payload, messages, settings, "responses")
            emitted = False

            def emit(text: str) -> None:
                nonlocal emitted
                emitted = True
                if on_token is not None:
                    on_token(text)

            try:
                return _openai_responses_stream(
                    "https://api.openai.com/v1/responses", payload,
                    {"Authorization": f"Bearer {api_key}"},
                    (runtime_limits().http_connect_seconds, runtime_limits().openai_responses_read_seconds),
                    settings, emit, on_content, on_output_delta)
            except _STREAM_FALLBACK_ERRORS:
                if not emitted:
                    return _agent_chat(messages, tools, settings, compact=compact, num_predict=num_predict,
                                       on_tool_call=on_tool_call, on_token=on_token, _allow_stream=False,
                                       on_content=on_content, on_output_delta=on_output_delta,
                                       stream_for_measurement=stream_for_measurement)
                raise
        record_request(payload, messages, settings, "responses")
        response = requests.post("https://api.openai.com/v1/responses", json=payload,
                                 headers={"Authorization": f"Bearer {api_key}"}, timeout=(runtime_limits().http_connect_seconds, runtime_limits().openai_responses_read_seconds))
        if not response.ok:
            try:
                detail = (response.json().get("error") or {}).get("message")
            except (ValueError, AttributeError):
                detail = None
            raise RuntimeError(f"OpenAI Responses query-agent request failed (HTTP {response.status_code}): {detail or 'no error detail returned'}")
        result = response.json()
        normalized = _normalize_responses_result(result, settings)
        _emit_buffered_answer(on_token, normalized["message"], on_content)
        return normalized
    payload: dict[str, Any] = {
        "model": settings.model,
        "messages": [],
        "temperature": 0,
        "max_completion_tokens": settings.num_predict,
        # GPT-6 Luna supports Chat Completions tool calling with reasoning disabled.
        "reasoning_effort": "none",
    }
    if settings.disable_provider_prompt_cache:
        # Explicit-only mode with no prompt_cache_breakpoint disables both
        # implicit provider-cache reads and writes on GPT-5.6+ APIs.
        payload["prompt_cache_options"] = {"mode": "explicit"}
    for item in messages:
        copied = dict(item)
        if copied.get("role") == "assistant" and copied.get("tool_calls"):
            calls = []
            for call in copied["tool_calls"]:
                function = dict(call.get("function") or {})
                arguments = function.get("arguments") or {}
                if not isinstance(arguments, str):
                    arguments = json.dumps(arguments, ensure_ascii=False)
                function["arguments"] = arguments
                calls.append({"id": call.get("id"), "type": "function", "function": function})
            copied["tool_calls"] = calls
        payload["messages"].append(copied)
    if tools:
        payload["parallel_tool_calls"] = False
        payload["tools"] = tools
        payload["tool_choice"] = "auto"
    if (on_token is not None or content_stream) and _allow_stream:
        payload["stream"] = True
        payload["stream_options"] = {"include_usage": True}
        record_request(payload, messages, settings, "chat_completions")
        emitted = False

        def emit(text: str) -> None:
            nonlocal emitted
            emitted = True
            if on_token is not None:
                on_token(text)

        try:
            return _openai_chat_stream(
                "https://api.openai.com/v1/chat/completions", payload,
                {"Authorization": f"Bearer {api_key}"},
                (runtime_limits().http_connect_seconds, runtime_limits().openai_chat_read_seconds),
                settings, emit, on_content, on_output_delta)
        except _STREAM_FALLBACK_ERRORS:
            if not emitted:
                return _agent_chat(messages, tools, settings, compact=compact, num_predict=num_predict,
                                   on_tool_call=on_tool_call, on_token=on_token, _allow_stream=False,
                                   on_content=on_content, on_output_delta=on_output_delta,
                                   stream_for_measurement=stream_for_measurement)
            raise
    record_request(payload, messages, settings, "chat_completions")
    response = requests.post("https://api.openai.com/v1/chat/completions", json=payload,
                             headers={"Authorization": f"Bearer {api_key}"}, timeout=(runtime_limits().http_connect_seconds, runtime_limits().openai_chat_read_seconds))
    if not response.ok:
        try:
            detail = (response.json().get("error") or {}).get("message")
        except (ValueError, AttributeError):
            detail = None
        raise RuntimeError(f"OpenAI query-agent request failed (HTTP {response.status_code}): {detail or 'no error detail returned'}")
    result = response.json()
    normalized = _normalize_chat_result(result, settings)
    _emit_buffered_answer(on_token, normalized["message"], on_content)
    return normalized


def _record_agent_usage(state: AgentState, reply: dict[str, Any], purpose: str) -> dict[str, Any]:
    usage = reply.get("provider_usage") or {
        "provider": state.settings.provider, "model": state.settings.model,
        "prompt_tokens": int(reply.get("prompt_eval_count") or 0),
        "completion_tokens": int(reply.get("eval_count") or 0),
        "total_tokens": int(reply.get("prompt_eval_count") or 0) + int(reply.get("eval_count") or 0),
        "cached_prompt_tokens": 0, "reasoning_tokens": 0,
    }
    prompt = int(usage.get("prompt_tokens") or 0)
    completion = int(usage.get("completion_tokens") or 0)
    cached = min(prompt, int(usage.get("cached_prompt_tokens") or 0))
    cost = None
    if usage.get("provider") == "openai" and usage.get("model") == "gpt-6-luna":
        cost = ((prompt - cached) * 0.10 + cached * 0.01 + completion * 0.50) / 1_000_000
        cost = round(cost, 10)
    if not state.usage:
        state.usage = {"provider": state.settings.provider, "model": state.settings.model,
                       "reasoning_effort": state.settings.reasoning_effort,
                       "calls": 0, "prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0,
                       "cached_prompt_tokens": 0, "reasoning_tokens": 0,
                       "estimated_cost_usd": 0.0, "call_details": []}
    state.usage["calls"] += 1
    for key in ("prompt_tokens", "completion_tokens", "total_tokens", "cached_prompt_tokens", "reasoning_tokens"):
        state.usage[key] += int(usage.get(key) or 0)
    if cost is not None:
        state.usage["estimated_cost_usd"] = round(state.usage["estimated_cost_usd"] + cost, 10)
    detail = {"purpose": purpose, **usage,
              "reasoning_effort": state.settings.reasoning_effort,
              "endpoint": ("responses" if state.settings.provider == "openai" and state.settings.reasoning_effort != "none"
                           else "chat_completions" if state.settings.provider == "openai" else "ollama"),
              "estimated_cost_usd": cost}
    if reply.get("total_duration") is not None:
        detail["total_ms"] = round(int(reply.get("total_duration") or 0) / 1_000_000, 1)
        detail["load_ms"] = round(int(reply.get("load_duration") or 0) / 1_000_000, 1)
        detail["prompt_eval_ms"] = round(int(reply.get("prompt_eval_duration") or 0) / 1_000_000, 1)
        detail["eval_ms"] = round(int(reply.get("eval_duration") or 0) / 1_000_000, 1)
        eval_duration_ns = int(reply.get("eval_duration") or 0)
        if completion > 0 and eval_duration_ns > 0:
            detail["decode_tokens_per_second"] = round(completion * 1_000_000_000 / eval_duration_ns, 4)
    state.usage["call_details"].append(detail)
    if usage.get("provider") == "openai":
        logger.info("OpenAI query-agent usage purpose=%s model=%s input_tokens=%d output_tokens=%d cached_input_tokens=%d reasoning_tokens=%d estimated_cost_usd=%s",
                    purpose, usage.get("model"), prompt, completion, cached,
                    int(usage.get("reasoning_tokens") or 0), cost)
    return detail


def _tracked_agent_chat(state: AgentState, messages: list[dict[str, Any]],
                        tools: list[dict[str, Any]] | None, purpose: str, *,
                        compact: bool = True, num_predict: int | None = None) -> dict[str, Any]:
    if (num_predict is None and purpose == "tool selection and answer"
            and getattr(state.settings, "final_turn_warning", False)
            and state.settings.max_turns > 1 and state.turns == state.settings.max_turns):
        num_predict = min(state.settings.num_predict, 750)
    initial_metadata = {
        "provider": state.settings.provider, "purpose": purpose,
        "reasoning_effort": state.settings.reasoning_effort,
        "endpoint": "responses" if state.settings.provider == "openai" and state.settings.reasoning_effort != "none" else "chat_completions" if state.settings.provider == "openai" else "ollama",
    }
    with observation(f"query agent model: {purpose}", as_type="generation",
                     input=json.dumps(messages, ensure_ascii=False),
                     model=state.settings.model, metadata=initial_metadata) as generation:
        with measure_generation(generation, purpose, metadata=initial_metadata) as generation_measurement, \
                measure_request(generation) as context_measurements:
            on_tc = None
            if (purpose == "tool selection and answer" and tools
                    and getattr(state.settings, "streaming_tool_pipeline", False)):
                from app.agent.latency import submit_streamed_tool_prefetch
                on_tc = lambda call: submit_streamed_tool_prefetch(state, call)
            stream = current_answer_stream()
            stream_token = None
            if stream is not None and purpose in {"tool selection and answer", "forced answer", "answer synthesis"}:
                stream.start_candidate()
                stream_token = stream.token
            chat_kwargs: dict[str, Any] = {"on_tool_call": on_tc}
            if stream_token is not None:
                chat_kwargs["on_token"] = stream_token
            if generation_measurement is not None:
                chat_kwargs["on_content"] = generation_measurement.on_content
                chat_kwargs["on_output_delta"] = generation_measurement.on_output_delta
                chat_kwargs["stream_for_measurement"] = generation_measurement.request.measurement_streaming
            reply = _agent_chat(messages, tools, state.settings, compact=compact, num_predict=num_predict,
                                **chat_kwargs)
            if generation_measurement is not None:
                generation_measurement.finish(reply)
                if (not generation_measurement.streamed and stream is not None
                        and stream_token is not None):
                    stream.mark_buffered()
            if stream is not None and stream_token is not None and (reply.get("message") or {}).get("tool_calls"):
                # Tool selection is not answer text.  Clear any optimistic content
                # delta before the tool runs; the final result will replace it if needed.
                stream.start_candidate()
        usage = _record_agent_usage(state, reply, purpose)
        if generation_measurement is not None:
            if "decode_tokens_per_second" not in usage and generation_measurement.decode_tokens_per_second is not None:
                usage["decode_tokens_per_second"] = generation_measurement.decode_tokens_per_second
            if generation_measurement.effective_output_tokens_per_second is not None:
                usage["effective_output_tokens_per_second"] = generation_measurement.effective_output_tokens_per_second
        message = reply.get("message") or {}
        generation_metadata = {
            **context_measurements, "provider": state.settings.provider, "purpose": purpose,
            "provider_prompt_tokens": usage["prompt_tokens"],
            "provider_prompt_tokens_available": reply.get("provider_prompt_tokens_available", "prompt_eval_count" in reply),
            "reasoning_effort": state.settings.reasoning_effort,
            "cached_prompt_tokens": usage["cached_prompt_tokens"],
            "reasoning_tokens": usage["reasoning_tokens"],
        }
        if generation_measurement is not None:
            generation_metadata = generation_measurement.metadata(generation_metadata)
        update_observation(generation,
                           output={"content": (message.get("content") or "")[:2000],
                                   "tool_calls": message.get("tool_calls")},
                           usage_details={"input": usage["prompt_tokens"], "output": usage["completion_tokens"],
                                          "total": usage["total_tokens"]},
                           cost_details=({"input": round((usage["prompt_tokens"] - usage["cached_prompt_tokens"]) * 0.10 / 1_000_000
                                                            + usage["cached_prompt_tokens"] * 0.01 / 1_000_000, 10),
                                         "output": round(usage["completion_tokens"] * 0.50 / 1_000_000, 10),
                                         "total": usage["estimated_cost_usd"]}
                                        if usage["estimated_cost_usd"] is not None else None),
                           metadata=generation_metadata)
    return reply
