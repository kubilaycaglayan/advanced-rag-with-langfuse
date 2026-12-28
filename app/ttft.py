"""Corpus-agnostic time-to-first-token measurements.

The recorder has two deliberately separate levels:

* generation measurements feed Langfuse's native ``completion_start_time`` /
  ``timeToFirstToken`` metrics;
* request measurements describe the accepted answer, or a no-LLM shortcut.

A buffered response is never promoted to live TTFT merely because its complete
answer was emitted at the end of generation.
"""
from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from datetime import datetime, timezone
import json
import math
import re
import statistics
import time
from typing import Any, Iterator


TTFT_VERSION = "ttft-v1"
ANSWER_PURPOSES = frozenset({
    "tool selection and answer", "forced answer", "answer synthesis",
    "direct model answer", "full corpus model answer",
})


@dataclass(frozen=True)
class Timestamp:
    monotonic: float
    utc: datetime


def timestamp() -> Timestamp:
    """Return compatible monotonic and wall-clock readings for one event."""
    return Timestamp(time.perf_counter(), datetime.now(timezone.utc))


def _number(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    value = float(value)
    return value if math.isfinite(value) else None


def _seconds(value: float | None) -> float | None:
    return round(max(0.0, value), 6) if value is not None else None


# The agent protocol uses opaque passage IDs and numeric evidence labels.  Keep
# citation count significant, but treat a label rewrite as the same answer for
# TTFT matching.  Trailing citation-only lines are also ignored because final
# answer preparation removes them.
_CITATION_TOKEN = r"\[(?:[A-Za-z0-9]{8}|E\d+)\]"
_CITATION_RE = re.compile(_CITATION_TOKEN, re.IGNORECASE)
_OPAQUE_CITATION_RE = re.compile(r"\[(?!E\d+\])[A-Za-z0-9]{8}\]", re.IGNORECASE)
_LABEL_CITATION_RE = re.compile(r"\[E\d+\]", re.IGNORECASE)
_TRAILING_CITATIONS_RE = re.compile(
    r"\n+\s*(?:" + _CITATION_TOKEN + r"\s*)+$", re.IGNORECASE
)
_CITATION_FREE_PUNCTUATION_RE = re.compile(r"\s+([.,;:!?])")


def answer_match_key(value: Any) -> str:
    """Canonicalize formatting/citation labels without hiding text revisions."""
    text = _TRAILING_CITATIONS_RE.sub("", str(value or ""))
    text = _CITATION_RE.sub("[citation-label]", text)
    return " ".join(text.split())


def _citation_cleanup_key(value: Any) -> str:
    """Remove citation metadata and normalize spacing left by finalization."""
    text = _CITATION_RE.sub("", str(value or ""))
    text = _CITATION_FREE_PUNCTUATION_RE.sub(r"\1", text)
    return " ".join(text.split())


def answers_match(left: Any, right: Any) -> bool:
    """Return whether two answers differ only in citations or whitespace.

    Final answer preparation can remove unsupported or duplicate opaque passage
    IDs while retaining numeric evidence labels.  That cleanup is citation-only
    when the remaining non-citation text is identical.  Keep the fallback narrow:
    it requires an opaque-to-label rewrite, does not allow citation additions or
    an uncited final answer, and never hides a substantive text revision.
    """
    left_text = str(left or "")
    right_text = str(right or "")
    if left_text.strip() == right_text.strip():
        return True
    left_key = answer_match_key(left_text)
    right_key = answer_match_key(right_text)
    if left_key and left_key == right_key:
        return True
    left_opaque = _OPAQUE_CITATION_RE.findall(left_text)
    right_labels = _LABEL_CITATION_RE.findall(right_text)
    if (left_opaque and right_labels and len(right_labels) <= len(left_opaque)
            and not _OPAQUE_CITATION_RE.search(right_text)):
        left_clean = _citation_cleanup_key(left_text)
        right_clean = _citation_cleanup_key(right_text)
        return bool(left_clean) and left_clean == right_clean
    return False


def _safe_update(observation: Any, **fields: Any) -> None:
    if observation is None:
        return
    try:
        observation.update(**fields)
    except Exception:
        # Telemetry must never change the answer path.
        return


def _rate(tokens: int | float | None, seconds: float | None) -> float | None:
    if tokens is None or seconds is None:
        return None
    if tokens <= 0 or seconds <= 0:
        return None
    value = float(tokens) / float(seconds)
    return round(value, 4) if math.isfinite(value) else None


def _nonneg_int(value: Any) -> int:
    if isinstance(value, bool) or value is None:
        return 0
    try:
        parsed = int(value)
    except (TypeError, ValueError):
        return 0
    return parsed if parsed > 0 else 0


MIN_CLIENT_DECODE_TOKENS = 2
MIN_CLIENT_DECODE_SECONDS = 0.01
MIN_EFFECTIVE_SECONDS = 0.001


@dataclass
class GenerationMeasurement:
    observation: Any
    purpose: str
    started: Timestamp
    request: "RequestTTFT"
    metadata_base: dict[str, Any] = field(default_factory=dict)
    content_parts: list[str] = field(default_factory=list)
    content_text: str = ""
    first_content: Timestamp | None = None
    first_output: Timestamp | None = None
    ended: Timestamp | None = None
    streamed_content: bool = False
    buffered_content: bool = False
    tool_calls: bool = False
    observation_id: str | None = None
    error: str | None = None
    closed: bool = False
    _completion_set: bool = False
    completion_tokens: int = 0
    reasoning_tokens: int = 0
    decode_tokens: int = 0
    decode_seconds: float | None = None
    decode_tokens_per_second: float | None = None
    decode_status: str = "unavailable"
    decode_source: str = "unavailable"
    call_seconds: float | None = None
    effective_output_tokens_per_second: float | None = None

    @property
    def streamed(self) -> bool:
        return self.streamed_content and self.first_content is not None

    @property
    def ttft_seconds(self) -> float | None:
        if self.first_content is None:
            return None
        return _seconds(self.first_content.monotonic - self.started.monotonic)

    def on_output_delta(self) -> None:
        """Record the first streamed output delta (content or tool call) without affecting TTFT."""
        if self.first_output is None:
            self.first_output = timestamp()

    def on_content(self, text: str, *, streamed: bool) -> None:
        """Record answer content, never tool calls or reasoning/thinking."""
        if not text:
            return
        text = str(text)
        self.content_parts.append(text)
        if streamed:
            self.streamed_content = True
            now: Timestamp | None = None
            if self.first_output is None:
                now = timestamp()
                self.first_output = now
            if self.first_content is None and text.strip():
                self.first_content = now or timestamp()
                self._set_completion(self.first_content.utc)
        elif text.strip():
            self.buffered_content = True

    def _set_completion(self, value: datetime) -> None:
        if self._completion_set:
            return
        _safe_update(self.observation, completion_start_time=value)
        self._completion_set = True

    def _compute_throughput(self, reply: dict[str, Any] | None) -> None:
        reply = reply or {}
        provider_usage = reply.get("provider_usage") or {}
        completion_tokens = _nonneg_int(
            provider_usage.get("completion_tokens")
            if "completion_tokens" in provider_usage
            else reply.get("eval_count")
        )
        reasoning_tokens = _nonneg_int(provider_usage.get("reasoning_tokens"))
        self.completion_tokens = completion_tokens
        self.reasoning_tokens = reasoning_tokens

        if self.ended is not None:
            elapsed = self.ended.monotonic - self.started.monotonic
            if elapsed >= MIN_EFFECTIVE_SECONDS:
                self.call_seconds = _seconds(elapsed)
                if completion_tokens > 0:
                    self.effective_output_tokens_per_second = _rate(completion_tokens, elapsed)

        eval_duration_ns = _number(reply.get("eval_duration"))
        if eval_duration_ns is not None and eval_duration_ns > 0 and completion_tokens > 0:
            eval_seconds = eval_duration_ns / 1_000_000_000.0
            self.decode_tokens = completion_tokens
            self.decode_seconds = _seconds(eval_seconds)
            self.decode_tokens_per_second = _rate(completion_tokens, eval_seconds)
            self.decode_status = "measured"
            self.decode_source = "provider_eval_duration"
            return

        if self.first_output is not None and self.ended is not None:
            visible_tokens = max(0, completion_tokens - reasoning_tokens)
            window = self.ended.monotonic - self.first_output.monotonic
            if visible_tokens >= MIN_CLIENT_DECODE_TOKENS and window >= MIN_CLIENT_DECODE_SECONDS:
                self.decode_tokens = visible_tokens
                self.decode_seconds = _seconds(window)
                self.decode_tokens_per_second = _rate(visible_tokens, window)
                self.decode_status = "measured"
                self.decode_source = "client_stream_visible" if reasoning_tokens > 0 else "client_stream"
            elif visible_tokens > 0:
                self.decode_status = "insufficient_tokens"
                self.decode_source = "client_stream_visible" if reasoning_tokens > 0 else "client_stream"
            else:
                self.decode_status = "no_output_tokens"
                self.decode_source = "unavailable"
            return

        if completion_tokens > 0:
            self.decode_status = "buffered"
            self.decode_source = "buffered"
        elif self.error:
            self.decode_status = "error"
            self.decode_source = "error"
        else:
            self.decode_status = "unavailable"
            self.decode_source = "unavailable"

    def finish(self, reply: dict[str, Any] | None) -> None:
        if self.closed:
            return
        self.ended = timestamp()
        message = (reply or {}).get("message") or {}
        self.tool_calls = bool(message.get("tool_calls"))
        content = message.get("content")
        # Some providers return an empty final message after streaming deltas.
        # Prefer the accumulated deltas in that case so exact-answer matching
        # remains possible without inventing a second live timestamp.
        self.content_text = str(content) if content else "".join(self.content_parts)
        self.observation_id = getattr(self.observation, "id", None)
        if self.first_content is not None:
            self._set_completion(self.first_content.utc)
        self._compute_throughput(reply)
        self.closed = True
        self._update_metadata()

    def fail(self, exc: BaseException) -> None:
        self.error = f"{type(exc).__name__}: {exc}"
        self.decode_status = "error"
        self.decode_source = "error"

    def close(self) -> None:
        if not self.closed:
            self.ended = self.ended or timestamp()
            self.content_text = "".join(self.content_parts)
            self.observation_id = getattr(self.observation, "id", None)
            if self.error:
                self.decode_status = "error"
                self.decode_source = "error"
            self.closed = True
            self._update_metadata()

    def matches(self, answer: str) -> bool:
        return bool(str(answer or "").strip()) and answers_match(self.content_text, answer)

    def merge_metadata(self, base: dict[str, Any]) -> None:
        """Accumulate metadata from request and provider observation updates."""
        if base:
            self.metadata_base.update(base)

    def metadata(self, base: dict[str, Any] | None = None) -> dict[str, Any]:
        """Return the complete metadata mapping for an observation update.

        Langfuse observation updates replace the supplied metadata mapping.  Keep
        an accumulated base so an intermediate request update cannot erase TTFT
        fields (or vice versa), including on error paths.
        """
        if self.error:
            status, source = "error", "error"
        elif self.streamed:
            status, source = "measured", "provider_stream"
        elif self.buffered_content or self.content_text:
            status, source = "buffered", "buffered"
        else:
            status, source = "no_content", "unavailable"
        metadata: dict[str, Any] = dict(self.metadata_base)
        metadata.update(base or {})
        metadata.update({
            "ttft_generation_status": status,
            "ttft_generation_source": source,
            "ttft_generation_id": self.observation_id,
            "decode_tps_status": self.decode_status,
            "decode_tps_source": self.decode_source,
        })
        if self.ttft_seconds is not None:
            metadata["generation_ttft_seconds"] = self.ttft_seconds
        if self.decode_tokens_per_second is not None:
            metadata["generation_decode_tokens_per_second"] = self.decode_tokens_per_second
            metadata["generation_decode_tokens"] = self.decode_tokens
            metadata["generation_decode_seconds"] = self.decode_seconds
        if self.effective_output_tokens_per_second is not None:
            metadata["generation_effective_tokens_per_second"] = self.effective_output_tokens_per_second
        if self.error:
            metadata["ttft_generation_error"] = self.error[:200]
        return {key: value for key, value in metadata.items() if value is not None}

    def _update_metadata(self) -> None:
        _safe_update(self.observation, metadata=self.metadata())


@dataclass
class RequestTTFT:
    started: Timestamp
    clock_start: str
    measurement_streaming: bool = False
    agent_started: Timestamp | None = None
    generations: list[GenerationMeasurement] = field(default_factory=list)
    live_answer: dict[str, Any] | None = None
    shortcut: dict[str, Any] | None = None
    replay: bool = False
    _finalized: dict[str, Any] | None = None

    def mark_agent_started(self, started: Timestamp | None = None) -> None:
        if self.agent_started is None:
            self.agent_started = started or timestamp()

    def set_live_answer(self, first: Timestamp, *, generation_id: str | None = None,
                        source: str = "answer_stream", delivery: str = "live") -> None:
        self.live_answer = {"first": first, "generation_id": generation_id,
                            "source": source, "delivery": delivery}

    def set_shortcut(self, source: str, first: Timestamp | None = None, *, delivery: str = "buffered") -> None:
        self.shortcut = {"source": source, "first": first or timestamp(), "delivery": delivery}

    def _matching_generation(self, answer: str) -> GenerationMeasurement | None:
        # This fallback is only for explicit measurement-only experiment streams.
        # Interactive buffered/replayed output must never use it to invent TTFT.
        if not self.measurement_streaming or not answer.strip():
            return None
        for generation in reversed(self.generations):
            if (generation.purpose in ANSWER_PURPOSES and generation.streamed
                    and not generation.tool_calls and generation.matches(answer)):
                return generation
        return None

    def _matching_answer_generation_for_tps(self, answer: str, generation_id: str | None) -> GenerationMeasurement | None:
        if generation_id:
            for generation in reversed(self.generations):
                if generation.observation_id == generation_id:
                    return generation
        if not answer.strip():
            return None
        for generation in reversed(self.generations):
            if (generation.purpose in ANSWER_PURPOSES and not generation.tool_calls
                    and generation.matches(answer)):
                return generation
        return None

    def _summarize_throughput(self, answer_text: str, generation_id: str | None, *,
                              error: Any = None, replay: bool = False) -> dict[str, Any]:
        if replay or self.replay:
            return {
                "decode_tokens_per_second": None,
                "decode_tokens_per_second_avg": None,
                "answer_decode_tokens_per_second": None,
                "effective_output_tokens_per_second": None,
                "decode_tokens": None,
                "decode_seconds": None,
                "decode_generation_count": 0,
                "tps_status": "not_applicable_replay",
                "tps_source": "replay",
            }
        measured = [
            g for g in self.generations
            if g.decode_tokens_per_second is not None and g.decode_tokens > 0
            and g.decode_seconds is not None and g.decode_seconds > 0
        ]
        effective_gens = [
            g for g in self.generations
            if g.completion_tokens > 0 and g.call_seconds is not None and g.call_seconds >= MIN_EFFECTIVE_SECONDS
        ]
        effective_tps = (
            _rate(sum(g.completion_tokens for g in effective_gens), sum(g.call_seconds or 0.0 for g in effective_gens))
            if effective_gens else None
        )
        if self.shortcut is not None and not measured:
            return {
                "decode_tokens_per_second": None,
                "decode_tokens_per_second_avg": None,
                "answer_decode_tokens_per_second": None,
                "effective_output_tokens_per_second": effective_tps,
                "decode_tokens": None,
                "decode_seconds": None,
                "decode_generation_count": 0,
                "tps_status": "no_llm_shortcut",
                "tps_source": str(self.shortcut.get("source") or "shortcut"),
            }
        if error and not measured:
            return {
                "decode_tokens_per_second": None,
                "decode_tokens_per_second_avg": None,
                "answer_decode_tokens_per_second": None,
                "effective_output_tokens_per_second": effective_tps,
                "decode_tokens": None,
                "decode_seconds": None,
                "decode_generation_count": 0,
                "tps_status": "error",
                "tps_source": "error",
            }
        if measured:
            total_tokens = sum(g.decode_tokens for g in measured)
            total_seconds = sum(g.decode_seconds or 0.0 for g in measured)
            weighted_tps = _rate(total_tokens, total_seconds)
            avg_tps = round(statistics.mean(g.decode_tokens_per_second for g in measured if g.decode_tokens_per_second is not None), 4)
            answer_gen = self._matching_answer_generation_for_tps(answer_text, generation_id)
            answer_tps = answer_gen.decode_tokens_per_second if answer_gen is not None else None
            sources = {g.decode_source for g in measured}
            tps_source = next(iter(sources)) if len(sources) == 1 else "mixed"
            return {
                "decode_tokens_per_second": weighted_tps,
                "decode_tokens_per_second_avg": avg_tps,
                "answer_decode_tokens_per_second": answer_tps,
                "effective_output_tokens_per_second": effective_tps,
                "decode_tokens": total_tokens,
                "decode_seconds": _seconds(total_seconds),
                "decode_generation_count": len(measured),
                "tps_status": "measured",
                "tps_source": tps_source,
            }
        statuses = {g.decode_status for g in self.generations}
        if "buffered" in statuses:
            tps_status, tps_source = "buffered", "buffered"
        elif "insufficient_tokens" in statuses:
            tps_status, tps_source = "insufficient_tokens", "client_stream"
        elif "error" in statuses:
            tps_status, tps_source = "error", "error"
        else:
            tps_status, tps_source = "unavailable", "unavailable"
        return {
            "decode_tokens_per_second": None,
            "decode_tokens_per_second_avg": None,
            "answer_decode_tokens_per_second": None,
            "effective_output_tokens_per_second": effective_tps,
            "decode_tokens": None,
            "decode_seconds": None,
            "decode_generation_count": 0,
            "tps_status": tps_status,
            "tps_source": tps_source,
        }

    def finalize(self, answer: Any = "", *, stopped: str | None = None,
                 error: Any = None, replay: bool = False) -> dict[str, Any]:
        if self._finalized is not None:
            return dict(self._finalized)
        answer_text = str(answer or "")
        suppressed = bool(error or replay or self.replay or self.shortcut is not None)
        live = None if suppressed else self.live_answer
        generation_id = live.get("generation_id") if live else None
        source = live.get("source") if live else None
        delivery = live.get("delivery") if live else None
        first = live.get("first") if live else None
        if live is None and not suppressed:
            generation = self._matching_generation(answer_text)
            if generation is not None:
                first = generation.first_content
                generation_id = generation.observation_id
                source = "provider_stream_measurement" if self.measurement_streaming else "provider_stream"
                delivery = "measurement_stream"
        if live is not None and generation_id is None:
            for generation in reversed(self.generations):
                if (generation.observation_id and generation.streamed
                        and generation.purpose in ANSWER_PURPOSES
                        and not generation.tool_calls and generation.matches(answer_text)):
                    generation_id = generation.observation_id
                    break
        answer_seconds = None
        agent_seconds = None
        if first is not None:
            answer_seconds = _seconds(first.monotonic - self.started.monotonic)
            if self.agent_started is not None:
                agent_seconds = _seconds(first.monotonic - self.agent_started.monotonic)
            status = "measured"
        elif replay or self.replay:
            status, source, delivery = "not_applicable_replay", "replay", "replay"
        elif error:
            status, source, delivery = "error", "error", "error"
        elif self.shortcut is not None:
            shortcut = self.shortcut
            first = shortcut["first"]
            answer_seconds = None
            status = "no_llm_shortcut"
            source = shortcut["source"]
            delivery = shortcut.get("delivery", "buffered")
        elif not answer_text:
            status, source, delivery = "no_answer", "unavailable", "unavailable"
        elif stopped and str(stopped).startswith("submit"):
            status, source, delivery = "submit_answer_buffered", "submit_answer", "buffered"
        else:
            status, source, delivery = "buffered", "buffered", "buffered"
        shortcut_seconds = None
        if status == "no_llm_shortcut" and first is not None:
            shortcut_seconds = _seconds(first.monotonic - self.started.monotonic)
        throughput = self._summarize_throughput(
            answer_text, generation_id if status == "measured" else None,
            error=error, replay=replay,
        )
        summary = {
            "answer_ttft_seconds": answer_seconds if status == "measured" else None,
            "agent_ttft_seconds": agent_seconds if status == "measured" else None,
            "shortcut_ttft_seconds": shortcut_seconds,
            "ttft_status": status,
            "ttft_source": source,
            "ttft_delivery": delivery,
            "ttft_generation_id": generation_id if status == "measured" else None,
            "ttft_clock_start": self.clock_start,
            "ttft_measurement_version": TTFT_VERSION,
            **throughput,
        }
        self._finalized = summary
        return dict(summary)


_active_request: ContextVar[RequestTTFT | None] = ContextVar("corpus_ttft_request", default=None)
_active_generation: ContextVar[GenerationMeasurement | None] = ContextVar("corpus_ttft_generation", default=None)


@contextmanager
def ttft_request(*, clock_start: str, measurement_streaming: bool = False,
                 started: Timestamp | None = None) -> Iterator[RequestTTFT]:
    """Install one request/item clock; copied contexts share the same recorder."""
    recorder = RequestTTFT(started or timestamp(), clock_start, measurement_streaming)
    token = _active_request.set(recorder)
    try:
        yield recorder
    finally:
        _active_request.reset(token)


def current_ttft() -> RequestTTFT | None:
    return _active_request.get()


def current_generation_ttft() -> GenerationMeasurement | None:
    return _active_generation.get()


def result_shortcut_source(result: dict[str, Any]) -> str | None:
    """Identify an answer produced without a model call.

    Agent results always carry ``agent_usage``; an empty mapping is the normal
    no-model-call result, while a missing mapping means that usage is unknown.
    """
    if not str(result.get("answer") or "").strip():
        return None
    if result.get("cache_hit"):
        return "cache"
    usage = result.get("agent_usage")
    if isinstance(usage, dict) and (not usage or _number(usage.get("calls")) == 0):
        return "deterministic"
    return None


def mark_shortcut(source: str, *, first: Timestamp | None = None,
                  delivery: str = "buffered") -> None:
    """Record the first no-LLM answer timestamp without affecting the answer path."""
    request = current_ttft()
    if request is None or request.shortcut is not None:
        return
    try:
        request.set_shortcut(source, first, delivery=delivery)
    except Exception:
        pass


def mark_agent_started(started_monotonic: float | None = None) -> None:
    request = current_ttft()
    if request is not None:
        started = (Timestamp(started_monotonic, datetime.now(timezone.utc))
                   if started_monotonic is not None else timestamp())
        request.mark_agent_started(started)


@contextmanager
def measure_generation(observation: Any, purpose: str, *,
                       metadata: dict[str, Any] | None = None) -> Iterator[GenerationMeasurement | None]:
    """Measure one generation when a request recorder is active."""
    request = current_ttft()
    if request is None:
        yield None
        return
    measurement = GenerationMeasurement(observation, purpose, timestamp(), request,
                                        metadata_base=dict(metadata or {}))
    request.generations.append(measurement)
    token = _active_generation.set(measurement)
    try:
        yield measurement
    except BaseException as exc:
        measurement.fail(exc)
        raise
    finally:
        measurement.close()
        _active_generation.reset(token)


def apply_result(result: dict[str, Any], request: RequestTTFT, *, stopped: str | None = None,
                 error: Any = None, shortcut_source: str | None = None,
                 replay: bool = False) -> dict[str, Any]:
    """Attach a compact summary to a result without changing its answer/latency."""
    if shortcut_source is not None and request.shortcut is None:
        request.set_shortcut(shortcut_source)
    if replay:
        request.replay = True
    summary = request.finalize(result.get("answer", ""), stopped=stopped, error=error, replay=replay)
    result.update(summary)
    result["ttft"] = dict(summary)
    timings = dict(result.get("timings") or {})
    for key in ("answer_ttft_seconds", "agent_ttft_seconds", "shortcut_ttft_seconds"):
        timings.pop(key, None)
        if summary.get(key) is not None:
            timings[key] = summary[key]
    result["timings"] = timings
    return result


def mark_replay_result(result: dict[str, Any], *, source_trace_id: str | None = None) -> dict[str, Any]:
    """Mark a saved/rescore result as replay, never as a new TTFT measurement."""
    result = dict(result)
    summary = {
        "answer_ttft_seconds": None,
        "agent_ttft_seconds": None,
        "shortcut_ttft_seconds": None,
        "ttft_status": "not_applicable_replay",
        "ttft_source": "replay",
        "ttft_delivery": "replay",
        "ttft_generation_id": None,
        "ttft_clock_start": "replay",
        "ttft_measurement_version": TTFT_VERSION,
        "decode_tokens_per_second": None,
        "decode_tokens_per_second_avg": None,
        "answer_decode_tokens_per_second": None,
        "effective_output_tokens_per_second": None,
        "decode_tokens": None,
        "decode_seconds": None,
        "decode_generation_count": 0,
        "tps_status": "not_applicable_replay",
        "tps_source": "replay",
    }
    result.update(summary)
    result["ttft"] = dict(summary)
    timings = dict(result.get("timings") or {})
    for key in ("answer_ttft_seconds", "agent_ttft_seconds", "shortcut_ttft_seconds"):
        timings.pop(key, None)
    result["timings"] = timings
    if source_trace_id:
        result["source_trace_id"] = source_trace_id
    return result


def observation_metadata(result: dict[str, Any]) -> dict[str, str]:
    """Return short scalar metadata safe for Langfuse propagation."""
    summary = result.get("ttft") if isinstance(result.get("ttft"), dict) else result
    keys = (
        "answer_ttft_seconds", "agent_ttft_seconds", "shortcut_ttft_seconds",
        "ttft_status", "ttft_source", "ttft_delivery", "ttft_generation_id",
        "ttft_clock_start", "ttft_measurement_version",
        "decode_tokens_per_second", "decode_tokens_per_second_avg",
        "answer_decode_tokens_per_second", "effective_output_tokens_per_second",
        "decode_tokens", "decode_seconds", "decode_generation_count",
        "tps_status", "tps_source",
    )
    metadata: dict[str, str] = {}
    for key in keys:
        value = summary.get(key)
        if value is not None:
            metadata[key] = str(value)[:200]
    return metadata


def packed_observation_metadata(result: dict[str, Any]) -> dict[str, str]:
    """Pack TTFT observation metadata into one JSON attribute to stay within OTel span limits."""
    return {
        "ttft_json": json.dumps(
            observation_metadata(result), ensure_ascii=False, sort_keys=True, separators=(",", ":")
        )
    }


def finalize_experiment_result(result: dict[str, Any], request: RequestTTFT, client: Any) -> dict[str, Any]:
    """Finalize an experiment item and update, but never score, its SDK task span."""
    apply_result(result, request,
                 stopped=result.get("agent_stopped") or result.get("stopped"),
                 error=result.get("error"), shortcut_source=result_shortcut_source(result))
    if client is not None and hasattr(client, "update_current_span"):
        try:
            client.update_current_span(metadata=packed_observation_metadata(result))
        except Exception:
            pass
    return result


def ttft_score(output: Any) -> dict[str, Any]:
    """Return one numeric TTFT score, or a categorical status when unavailable."""
    if not isinstance(output, dict):
        output = {}
    values = output
    if isinstance(output.get("ttft"), dict):
        values = {**output, **output["ttft"]}
    for name in ("answer_ttft_seconds", "shortcut_ttft_seconds"):
        value = _number(values.get(name))
        if value is not None:
            return {
                "name": name, "value": value, "data_type": "NUMERIC",
                "comment": str(values.get("ttft_status") or ""),
                "metadata": observation_metadata(output),
            }
    status = str(values.get("ttft_status") or "not_recorded")
    return {
        "name": "ttft_status", "value": status, "data_type": "CATEGORICAL",
        "comment": "TTFT was not measured for this answer path",
        "metadata": observation_metadata(output),
    }


def throughput_scores(output: Any) -> list[dict[str, Any]]:
    """Return numeric decode tok/s scores (weighted, simple avg, final answer), or tps_status."""
    if not isinstance(output, dict):
        output = {}
    values = output
    if isinstance(output.get("ttft"), dict):
        values = {**output, **output["ttft"]}
    meta = observation_metadata(output)
    scores: list[dict[str, Any]] = []
    weighted = _number(values.get("decode_tokens_per_second"))
    if weighted is not None:
        scores.append({
            "name": "decode_tokens_per_second", "value": weighted, "data_type": "NUMERIC",
            "comment": f"token-weighted all-turns decode tok/s ({values.get('tps_source') or 'measured'})",
            "metadata": meta,
        })
        avg_tps = _number(values.get("decode_tokens_per_second_avg"))
        if avg_tps is not None:
            scores.append({
                "name": "decode_tokens_per_second_avg", "value": avg_tps, "data_type": "NUMERIC",
                "comment": "unweighted average decode tok/s across measured turns",
                "metadata": meta,
            })
        answer_tps = _number(values.get("answer_decode_tokens_per_second"))
        if answer_tps is not None:
            scores.append({
                "name": "answer_decode_tokens_per_second", "value": answer_tps, "data_type": "NUMERIC",
                "comment": "final accepted answer generation decode tok/s",
                "metadata": meta,
            })
        return scores
    status = str(values.get("tps_status") or "not_recorded")
    return [{
        "name": "tps_status", "value": status, "data_type": "CATEGORICAL",
        "comment": "Decode tokens/second was not measured for this answer path",
        "metadata": meta,
    }]


def score_current_result(client: Any, result: dict[str, Any]) -> None:
    """Score interactive TTFT and throughput values/statuses on the current root span."""
    if client is None or not hasattr(client, "score_current_span"):
        return
    try:
        client.score_current_span(**ttft_score(result))
    except Exception:
        # Scoring is telemetry and must never change the answer path.
        pass
    has_tps = (isinstance(result, dict)
               and ("tps_status" in result
                    or (isinstance(result.get("ttft"), dict) and "tps_status" in result["ttft"])))
    if has_tps:
        for score in throughput_scores(result):
            try:
                client.score_current_span(**score)
            except Exception:
                pass


def experiment_ttft_evaluator(*, output: Any, **kwargs: Any) -> dict[str, Any]:
    """Emit exactly one experiment-item score: numeric TTFT or its status.

    The SDK attaches this evaluator's score to ``experiment-item-task``. Do not
    also call ``score_current_span`` in experiment tasks.
    """
    return ttft_score(output)


def experiment_throughput_evaluator(*, output: Any, **kwargs: Any) -> list[dict[str, Any]]:
    """Emit per-item decode tok/s scores (weighted, avg, final answer) or tps_status."""
    return throughput_scores(output)


def _percentile(values: list[float], percentile: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    rank = max(0, math.ceil(percentile * len(ordered)) - 1)
    return ordered[rank]


def _stats(values: list[float], total: int) -> dict[str, Any]:
    return {
        "count": len(values),
        "missing_count": max(0, total - len(values)),
        "mean_seconds": round(statistics.mean(values), 6) if values else None,
        "p50_seconds": _seconds(_percentile(values, 0.50)),
        "p95_seconds": _seconds(_percentile(values, 0.95)),
    }


def summarize_ttft(rows: list[Any]) -> dict[str, Any]:
    """Aggregate local rows or SDK ``ExperimentItemResult`` objects.

    Answer and shortcut values remain separate so a no-LLM answer can never be
    included in the model TTFT distribution.
    """
    outputs: list[dict[str, Any]] = []
    for row in rows:
        if isinstance(row, dict):
            output = row.get("output")
            if not isinstance(output, dict):
                output = row
        else:
            output = getattr(row, "output", None)
            if not isinstance(output, dict):
                output = {}
        outputs.append(output)
    answer_values: list[float] = []
    shortcut_values: list[float] = []
    statuses: dict[str, int] = {}
    sources: dict[str, int] = {}
    for output in outputs:
        answer = _number(output.get("answer_ttft_seconds"))
        shortcut = _number(output.get("shortcut_ttft_seconds"))
        if answer is not None:
            answer_values.append(answer)
        if shortcut is not None:
            shortcut_values.append(shortcut)
        status = str(output.get("ttft_status") or "not_recorded")
        source = str(output.get("ttft_source") or "unavailable")
        statuses[status] = statuses.get(status, 0) + 1
        sources[source] = sources.get(source, 0) + 1
    total = len(outputs)
    return {
        "question_count": total,
        "answer": _stats(answer_values, total),
        "shortcut": _stats(shortcut_values, total),
        "status_counts": statuses,
        "source_counts": sources,
    }


def experiment_ttft_run_evaluator(*, item_results: list[Any], **kwargs: Any) -> list[dict[str, Any]]:
    """Return run-level TTFT scores for Langfuse's dataset-run score API.

    The SDK calls this with ``ExperimentItemResult`` objects after all item
    evaluators finish.  Numeric aggregates are emitted only when a value exists;
    counts and categorical distributions are retained even for empty runs.
    """
    summary = summarize_ttft(item_results)
    evaluations: list[dict[str, Any]] = []

    def add(name: str, value: Any, *, data_type: str = "NUMERIC", comment: str) -> None:
        if value is None:
            return
        evaluations.append({
            "name": name,
            "value": value,
            "data_type": data_type,
            "comment": comment,
            "metadata": {"ttft_measurement_version": TTFT_VERSION},
        })

    for kind in ("answer", "shortcut"):
        stats = summary[kind]
        for key, label in (("mean_seconds", "mean"), ("p50_seconds", "p50"), ("p95_seconds", "p95")):
            add(f"ttft_{kind}_{label}_seconds", stats.get(key),
                comment=f"Run-level {kind} TTFT {label}; seconds")
        add(f"ttft_{kind}_count", stats.get("count"),
            comment=f"Run-level {kind} TTFT measurement count")
    add("ttft_question_count", summary["question_count"],
        comment="Number of experiment items in the TTFT summary")
    add("ttft_status_counts", json.dumps(summary["status_counts"], sort_keys=True, separators=(",", ":")),
        data_type="CATEGORICAL", comment="Run-level TTFT status distribution")
    add("ttft_source_counts", json.dumps(summary["source_counts"], sort_keys=True, separators=(",", ":")),
        data_type="CATEGORICAL", comment="Run-level TTFT source distribution")
    return evaluations


def _tps_stats(values: list[float], total: int) -> dict[str, Any]:
    p50 = _percentile(values, 0.50)
    p95 = _percentile(values, 0.95)
    return {
        "count": len(values),
        "missing_count": max(0, total - len(values)),
        "mean_tps": round(statistics.mean(values), 4) if values else None,
        "p50_tps": round(p50, 4) if p50 is not None else None,
        "p95_tps": round(p95, 4) if p95 is not None else None,
    }


def summarize_throughput(rows: list[Any]) -> dict[str, Any]:
    """Aggregate per-item decode and end-to-end throughput without mixing shortcuts/replays."""
    outputs: list[dict[str, Any]] = []
    for row in rows:
        if isinstance(row, dict):
            output = row.get("output")
            if not isinstance(output, dict):
                output = row
        else:
            output = getattr(row, "output", None)
            if not isinstance(output, dict):
                output = {}
        outputs.append(output)
    weighted_values: list[float] = []
    avg_turn_values: list[float] = []
    answer_values: list[float] = []
    effective_values: list[float] = []
    total_tokens = 0
    total_seconds = 0.0
    statuses: dict[str, int] = {}
    sources: dict[str, int] = {}
    for output in outputs:
        values = {**output, **output["ttft"]} if isinstance(output.get("ttft"), dict) else output
        weighted = _number(values.get("decode_tokens_per_second"))
        avg_turn = _number(values.get("decode_tokens_per_second_avg"))
        answer_tps = _number(values.get("answer_decode_tokens_per_second"))
        effective = _number(values.get("effective_output_tokens_per_second"))
        tokens = _nonneg_int(values.get("decode_tokens"))
        seconds = _number(values.get("decode_seconds"))
        if weighted is not None:
            weighted_values.append(weighted)
        if avg_turn is not None:
            avg_turn_values.append(avg_turn)
        if answer_tps is not None:
            answer_values.append(answer_tps)
        if effective is not None:
            effective_values.append(effective)
        if tokens > 0 and seconds is not None and seconds > 0:
            total_tokens += tokens
            total_seconds += seconds
        status = str(values.get("tps_status") or "not_recorded")
        source = str(values.get("tps_source") or "unavailable")
        statuses[status] = statuses.get(status, 0) + 1
        sources[source] = sources.get(source, 0) + 1
    total = len(outputs)
    all_turns = _tps_stats(weighted_values, total)
    all_turns["weighted_tps"] = _rate(total_tokens, total_seconds) if total_tokens > 0 and total_seconds > 0 else None
    all_turns["avg_turn_mean_tps"] = round(statistics.mean(avg_turn_values), 4) if avg_turn_values else None
    all_turns["total_decode_tokens"] = total_tokens
    all_turns["total_decode_seconds"] = _seconds(total_seconds) if total_seconds > 0 else 0.0
    return {
        "question_count": total,
        "all_turns": all_turns,
        "answer": _tps_stats(answer_values, total),
        "effective_output": _tps_stats(effective_values, total),
        "status_counts": statuses,
        "source_counts": sources,
    }


def experiment_throughput_run_evaluator(*, item_results: list[Any], **kwargs: Any) -> list[dict[str, Any]]:
    """Return run-level decode tok/s aggregates for Langfuse's dataset-run score API."""
    summary = summarize_throughput(item_results)
    evaluations: list[dict[str, Any]] = []

    def add(name: str, value: Any, *, data_type: str = "NUMERIC", comment: str) -> None:
        if value is None:
            return
        evaluations.append({
            "name": name,
            "value": value,
            "data_type": data_type,
            "comment": comment,
            "metadata": {"ttft_measurement_version": TTFT_VERSION},
        })

    all_turns = summary["all_turns"]
    add("tps_decode_weighted", all_turns.get("weighted_tps"),
        comment="Run-level token-weighted decode tok/s across all measured generations")
    add("tps_decode_mean", all_turns.get("mean_tps"),
        comment="Run-level mean of per-question token-weighted decode tok/s")
    add("tps_decode_avg_turn_mean", all_turns.get("avg_turn_mean_tps"),
        comment="Run-level mean of per-question unweighted average turn decode tok/s")
    add("tps_decode_p50", all_turns.get("p50_tps"),
        comment="Run-level p50 of per-question decode tok/s")
    add("tps_decode_p95", all_turns.get("p95_tps"),
        comment="Run-level p95 of per-question decode tok/s")
    add("tps_measured_count", all_turns.get("count"),
        comment="Number of experiment items with measured decode tok/s")

    answer = summary["answer"]
    add("tps_answer_mean", answer.get("mean_tps"),
        comment="Run-level mean final-answer generation decode tok/s")
    add("tps_answer_p50", answer.get("p50_tps"),
        comment="Run-level p50 final-answer generation decode tok/s")
    add("tps_answer_p95", answer.get("p95_tps"),
        comment="Run-level p95 final-answer generation decode tok/s")
    add("tps_answer_count", answer.get("count"),
        comment="Number of experiment items with measured final-answer decode tok/s")

    add("tps_status_counts", json.dumps(summary["status_counts"], sort_keys=True, separators=(",", ":")),
        data_type="CATEGORICAL", comment="Run-level decode tok/s status distribution")
    add("tps_source_counts", json.dumps(summary["source_counts"], sort_keys=True, separators=(",", ":")),
        data_type="CATEGORICAL", comment="Run-level decode tok/s source distribution")
    return evaluations
