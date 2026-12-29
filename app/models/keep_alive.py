"""Visitor-presence Ollama keep-alive and on-demand UI model warm-up."""
from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar
import logging
import os
import re
import threading
import time
from typing import Any, Iterator

import requests

logger = logging.getLogger(__name__)

_DURATION_RE = re.compile(r"^(?:\d+(?:\.\d+)?(?:ns|us|µs|ms|s|m|h))+$")
_OLLAMA_KEEP_ALIVE: ContextVar[int | str | None] = ContextVar("ollama_keep_alive", default=None)

_WARM_LOCK = threading.Lock()
_IN_FLIGHT = False
_LAST_WARM_KEY: tuple[str, int] | None = None
_LAST_WARM_AT = 0.0
_LAST_FAILURE_AT = 0.0
_FAILURE_BACKOFF_SECONDS = 10.0


def parse_keep_alive(raw: str | int | None) -> int | str | None:
    """Parse an Ollama keep_alive setting (integer seconds, -1, 0, or Go duration string)."""
    if raw is None:
        return None
    if isinstance(raw, bool):
        raise ValueError("keep_alive must be an integer or duration string")
    if isinstance(raw, int):
        return raw
    text = str(raw).strip()
    if not text:
        return None
    if text == "-1" or text.isdigit() or (text.startswith("-") and text[1:].isdigit()):
        return int(text)
    if _DURATION_RE.fullmatch(text):
        return text
    raise ValueError(f"invalid Ollama keep_alive value: {raw!r}")


def ui_keep_alive_enabled() -> bool:
    return os.getenv("UI_KEEP_ALIVE_ENABLED", "").strip().lower() in {"1", "true", "yes", "on"}


def ui_keep_alive_value() -> int | str | None:
    if not ui_keep_alive_enabled():
        return None
    raw = os.getenv("UI_OLLAMA_KEEP_ALIVE")
    if raw is not None and raw.strip():
        return parse_keep_alive(raw)
    return "3m"


def agent_keep_alive_value() -> int | str | None:
    """Return the active keep_alive override for _ollama_chat, or None to omit the field."""
    scoped = _OLLAMA_KEEP_ALIVE.get()
    if scoped is not None:
        return scoped
    raw = os.getenv("OLLAMA_AGENT_KEEP_ALIVE")
    if raw is not None and raw.strip():
        return parse_keep_alive(raw)
    return None


@contextmanager
def ollama_keep_alive(value: int | str | None) -> Iterator[None]:
    """Scope an Ollama keep_alive value to the current interactive request."""
    if value is None:
        yield
        return
    token = _OLLAMA_KEEP_ALIVE.set(value)
    try:
        yield
    finally:
        _OLLAMA_KEEP_ALIVE.reset(token)


def _model_names_match(loaded_name: str, target_model: str) -> bool:
    if loaded_name == target_model:
        return True
    if ":" not in target_model and loaded_name == f"{target_model}:latest":
        return True
    return False


def is_ollama_model_loaded(base_url: str, model: str, context_length: int) -> bool:
    """Check whether Ollama currently holds the target model at the expected context length."""
    try:
        response = requests.get(f"{base_url}/api/ps", timeout=(1, 2))
        response.raise_for_status()
        models = response.json().get("models") or []
    except Exception:
        return False
    for entry in models:
        name = str(entry.get("name") or entry.get("model") or "")
        if not _model_names_match(name, model):
            continue
        loaded_ctx = entry.get("context_length")
        if loaded_ctx is None or int(loaded_ctx) == int(context_length):
            return True
    return False


def _warm_ollama_model(base_url: str, model: str, context_length: int, keep_alive: int | str) -> None:
    response = requests.post(
        f"{base_url}/api/chat",
        json={
            "model": model,
            "messages": [],
            "keep_alive": keep_alive,
            "options": {"num_ctx": context_length},
        },
        timeout=(5, 180),
    )
    response.raise_for_status()


def _warm_retrieval_models(resolved: Any) -> None:
    try:
        from app.models.retrieval import embedder, reranker, retrieval_runtime

        config = resolved.config
        quantized = bool(
            getattr(resolved.agent_settings, "parallel_retrieval_fastpath", False)
            or getattr(resolved.agent_settings, "fast_retrieval_rerank", False)
        )
        with retrieval_runtime(onnx=config.onnx_retrieval_runtime):
            embedder(config.embedding_model.name, config.embedding_model.revision)
            reranker(config.reranker_model.name, config.reranker_model.revision, quantized=quantized)
        try:
            from app.cache.similarity import build_semantic_context, nli_model

            collection = (getattr(resolved, "index", None) or {}).get("collection")
            sem_ctx = build_semantic_context(resolved, collection)
            if sem_ctx is not None:
                sem_ctx.resolve_lexicon()
                if sem_ctx.uses_nli:
                    nli_model()
        except Exception as exc:
            logger.warning("UI semantic cache warm-up failed: %s", exc)
    except Exception as exc:
        logger.warning("UI retrieval model warm-up failed: %s", exc)


def reset_warm_state() -> None:
    """Reset in-memory warm-up debounce state (for tests)."""
    global _IN_FLIGHT, _LAST_WARM_KEY, _LAST_WARM_AT, _LAST_FAILURE_AT
    with _WARM_LOCK:
        _IN_FLIGHT = False
        _LAST_WARM_KEY = None
        _LAST_WARM_AT = 0.0
        _LAST_FAILURE_AT = 0.0


def trigger_warm(pipeline: str | None = None, *, async_run: bool = True) -> dict[str, Any]:
    """Trigger or refresh a non-blocking warm-up for the interactive UI pipeline."""
    global _IN_FLIGHT, _LAST_WARM_KEY, _LAST_WARM_AT, _LAST_FAILURE_AT

    if not ui_keep_alive_enabled():
        return {"status": "disabled"}

    from app.api.access import is_ask_slot_busy
    from app.experiments.queue import has_active_execution
    from app.pipelines.resolver import resolve

    if has_active_execution():
        return {"status": "skipped", "reason": "experiment_active"}
    if is_ask_slot_busy():
        return {"status": "busy"}

    target_pipeline = pipeline or os.getenv("UI_WARMUP_PIPELINE", "").strip() or None
    resolved = resolve(target_pipeline)
    settings = resolved.agent_settings
    if settings.provider != "ollama":
        return {"status": "skipped", "reason": "non_ollama_provider"}

    keep_alive = ui_keep_alive_value()
    if keep_alive is None or keep_alive == 0:
        return {"status": "disabled"}

    base_url = os.getenv("OLLAMA_URL", "http://127.0.0.1:11434").rstrip("/")
    min_interval = max(0.0, float(os.getenv("UI_WARM_MIN_INTERVAL_SECONDS", "30")))
    key = (settings.model, int(settings.context_length))
    now = time.monotonic()

    with _WARM_LOCK:
        if _IN_FLIGHT:
            return {"status": "warming", "model": settings.model}
        if _LAST_FAILURE_AT and (now - _LAST_FAILURE_AT) < _FAILURE_BACKOFF_SECONDS:
            return {"status": "backoff", "model": settings.model}
        recently_warmed = _LAST_WARM_KEY == key and (now - _LAST_WARM_AT) < min_interval

    if recently_warmed and is_ollama_model_loaded(base_url, settings.model, settings.context_length):
        return {"status": "warm", "model": settings.model}

    with _WARM_LOCK:
        if _IN_FLIGHT:
            return {"status": "warming", "model": settings.model}
        _IN_FLIGHT = True

    def _run() -> None:
        global _IN_FLIGHT, _LAST_WARM_KEY, _LAST_WARM_AT, _LAST_FAILURE_AT
        try:
            _warm_ollama_model(base_url, settings.model, settings.context_length, keep_alive)
            _warm_retrieval_models(resolved)
            with _WARM_LOCK:
                _LAST_WARM_KEY = key
                _LAST_WARM_AT = time.monotonic()
                _LAST_FAILURE_AT = 0.0
        except Exception as exc:
            logger.warning("UI Ollama warm-up failed for %s: %s", settings.model, exc)
            with _WARM_LOCK:
                _LAST_FAILURE_AT = time.monotonic()
        finally:
            with _WARM_LOCK:
                _IN_FLIGHT = False

    if async_run:
        threading.Thread(target=_run, name="ui-model-warm", daemon=True).start()
        return {"status": "warming", "model": settings.model, "keep_alive": keep_alive}

    _run()
    with _WARM_LOCK:
        ok = _LAST_FAILURE_AT == 0.0 and _LAST_WARM_KEY == key
    return {"status": "warm" if ok else "error", "model": settings.model, "keep_alive": keep_alive}
