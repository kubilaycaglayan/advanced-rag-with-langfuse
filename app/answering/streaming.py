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

    @property
    def text(self) -> str:
        with self._lock:
            return self._text

    def token(self, text: str) -> None:
        """Append a provider delta to the currently displayed candidate."""
        if not text:
            return
        with self._lock:
            if self._closed:
                return
            self._text += text
            self._ever_emitted = True
            self._emit({"type": "token", "text": text})

    def replace(self, text: str) -> None:
        """Replace the complete visible candidate, including with an empty string."""
        with self._lock:
            if self._closed:
                return
            self._text = text
            self._ever_emitted = True
            self._emit({"type": "answer_replace", "text": text})

    def start_candidate(self) -> None:
        """Clear a previous draft before a new answer-producing model call."""
        with self._lock:
            if self._closed or not self._text:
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
            if not self._ever_emitted:
                if final_text:
                    self._text = final_text
                    self._ever_emitted = True
                    self._emit({"type": "token", "text": final_text})
            elif self._text != final_text:
                self._text = final_text
                self._emit({"type": "answer_replace", "text": final_text})
            self._closed = True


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
