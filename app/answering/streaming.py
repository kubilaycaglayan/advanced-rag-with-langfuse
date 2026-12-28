"""Request-scoped live answer events for the streaming UI endpoint.

The agent can produce and revise more than one candidate answer.  A stream session
keeps the currently displayed candidate separate from the final result so callers
can replace a draft instead of accidentally appending a second answer.
"""
from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar
from typing import Any, Callable, Iterator
import threading

from app.ttft import Timestamp, answers_match, current_ttft, timestamp


AnswerEvent = dict[str, Any]
EventEmitter = Callable[[AnswerEvent], None]


class AnswerStream:
    """Serialize token deltas and full-answer replacements for one request."""

    def __init__(self, emit: EventEmitter) -> None:
        self._emit = emit
        self._lock = threading.Lock()
        self._text = ""
        self._ever_emitted = False
        self._closed = False
        self._candidate_id = 0
        self._candidate_first: Timestamp | None = None
        self._candidate_live = False
        self._candidate_buffered = False
        self._live_answer: dict[str, Any] | None = None

    @property
    def text(self) -> str:
        with self._lock:
            return self._text

    @property
    def live_answer(self) -> dict[str, Any] | None:
        return self._live_answer

    def token(self, text: str) -> None:
        """Append a provider delta to the currently displayed candidate."""
        if not text:
            return
        with self._lock:
            if self._closed:
                return
            if text.strip() and not self._candidate_buffered:
                self._candidate_live = True
                if self._candidate_first is None:
                    self._candidate_first = timestamp()
            self._text += text
            self._ever_emitted = True
            self._emit({"type": "token", "text": text})

    def replace(self, text: str) -> None:
        """Replace the complete visible candidate, including with an empty string."""
        with self._lock:
            if self._closed:
                return
            self._candidate_buffered = True
            self._candidate_live = False
            self._candidate_first = None
            self._text = text
            self._ever_emitted = True
            self._emit({"type": "answer_replace", "text": text})

    def mark_buffered(self) -> None:
        """Mark the current candidate as buffered, even if a fallback used token()."""
        with self._lock:
            self._candidate_buffered = True
            self._candidate_live = False
            self._candidate_first = None

    def start_candidate(self) -> None:
        """Clear a previous draft before a new answer-producing model call."""
        with self._lock:
            if self._closed:
                return
            self._candidate_id += 1
            self._candidate_first = None
            self._candidate_live = False
            self._candidate_buffered = False
            if not self._text:
                return
            self._text = ""
            self._emit({"type": "answer_replace", "text": ""})

    def finish(self, final_text: str) -> None:
        """Make the visible text equal the final result, then close the session.

        If the provider never emitted a delta, send one ordinary token event.  This
        keeps buffered fallback compatible with existing NDJSON consumers.
        """
        with self._lock:
            if self._closed:
                return
            live = False
            if not self._ever_emitted:
                if final_text:
                    self._text = final_text
                    self._ever_emitted = True
                    self._emit({"type": "token", "text": final_text})
            elif self._text != final_text:
                citation_only = answers_match(self._text, final_text)
                self._text = final_text
                self._emit({"type": "answer_replace", "text": final_text})
                live = bool(
                    citation_only and self._candidate_live
                    and self._candidate_first is not None and not self._candidate_buffered
                )
            elif self._candidate_live and self._candidate_first is not None and not self._candidate_buffered:
                live = True
            self._closed = True
            if live:
                self._live_answer = {"first": self._candidate_first, "candidate_id": self._candidate_id}
                request = current_ttft()
                if request is not None:
                    request.set_live_answer(self._candidate_first)
            else:
                self._live_answer = None


_active_stream: ContextVar[AnswerStream | None] = ContextVar(
    "millennium_answer_stream", default=None
)


def current_answer_stream() -> AnswerStream | None:
    return _active_stream.get()


@contextmanager
def answer_stream(emit: EventEmitter) -> Iterator[AnswerStream]:
    """Install a stream session in the current request thread/context."""
    stream = AnswerStream(emit)
    token = _active_stream.set(stream)
    try:
        yield stream
    finally:
        _active_stream.reset(token)
