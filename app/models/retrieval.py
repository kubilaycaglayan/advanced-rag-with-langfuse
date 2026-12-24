"""models / retrieval responsibilities."""
from __future__ import annotations

from app.cache.intermediate import cache_value as _cache_value
from app.pipelines.config import ResolvedPipelineConfig, RetrievalRuntime
from contextlib import contextmanager, nullcontext
from contextvars import ContextVar
from functools import lru_cache
from sentence_transformers import CrossEncoder
from sentence_transformers import SentenceTransformer
from typing import Any
import threading

_MODEL_LOAD_LOCK = threading.Lock()
_ONNX = ContextVar[RetrievalRuntime]("onnx_retrieval_runtime", default=False)


def _enabled(component: str) -> bool:
    runtime = _ONNX.get()
    return runtime is True or runtime == component


def load_int8(model_cls, name: str, revision: str | None):
    try:
        from app.models.onnx_retrieval import load_int8 as load
    except ImportError as exc:
        raise RuntimeError("ONNX retrieval requires the app image built with INSTALL_ONNX=true") from exc
    return load(model_cls, name, revision)


@contextmanager
def retrieval_runtime(*, onnx: RetrievalRuntime):
    """Scope the backend to a question, including its copied prefetch contexts."""
    token = _ONNX.set(onnx)
    try:
        yield
    finally:
        _ONNX.reset(token)


def initial_reranking():
    """Limit experimental scoring to retrieval before tool scores enter the prompt."""
    return retrieval_runtime(onnx="reranker") if _ONNX.get() == "prefill" else nullcontext()


@lru_cache(maxsize=4)
def _embedder_unlocked(name: str, revision: str | None, onnx: bool) -> SentenceTransformer:
    if onnx:
        return load_int8(SentenceTransformer, name, revision)
    return SentenceTransformer(name, device="cpu", revision=revision)


def embedder(name: str, revision: str | None = None) -> SentenceTransformer:
    with _MODEL_LOAD_LOCK:
        return _embedder_unlocked(name, revision, _enabled("embedder"))


@lru_cache(maxsize=8)
def _reranker_unlocked(name: str, revision: str | None, *, quantized: bool, onnx: bool) -> Any:
    class CachedCrossEncoder:
        def __init__(self) -> None:
            if onnx:
                self.model = load_int8(CrossEncoder, name, revision)
                return
            self.model = CrossEncoder(name, device="cpu", revision=revision)
            if quantized:
                import warnings
                import torch
                with warnings.catch_warnings():
                    warnings.simplefilter("ignore")
                    self.model.model = torch.ao.quantization.quantize_dynamic(
                        self.model.model, {torch.nn.Linear}, dtype=torch.qint8
                    )

        def predict(self, pairs: Any, **kwargs: Any) -> Any:
            normalized = [[str(query), str(text)] for query, text in pairs]
            cache_key = {"model": name, "revision": revision, "pairs": normalized, "parameters": kwargs}
            if onnx:
                cache_key["onnx_int8"] = True
            elif quantized:
                cache_key["quantized"] = True
            values = _cache_value("rerank", "cross_encoder", cache_key,
                input={"model": name, "revision": revision, "pairs": normalized},
                compute=lambda: [float(score) for score in self.model.predict(normalized, **kwargs)])
            import numpy as np
            return np.asarray(values)

    return CachedCrossEncoder()


def reranker(name: str, revision: str | None = None, *, quantized: bool = False) -> Any:
    with _MODEL_LOAD_LOCK:
        onnx = _enabled("reranker")
        return _reranker_unlocked(name, revision, quantized=quantized or onnx, onnx=onnx)


def encode_query(text: str, model: str, revision: str | None = None) -> list[float]:
    key = {"text": text, "model": model, "revision": revision, "normalize": True}
    if _enabled("embedder"):
        key["onnx_int8"] = True
    return _cache_value("embedding", "query", key, input={"text": text, "model": model, "revision": revision},
                        compute=lambda: embedder(model, revision).encode(
                            text, normalize_embeddings=True, show_progress_bar=False).tolist())


def prepare_onnx(config: ResolvedPipelineConfig) -> None:
    """Surface missing graphs or dependencies before the agent's fail-open tool paths."""
    if _enabled("embedder"):
        embedder(config.embedding_model.name, config.embedding_model.revision)
    with initial_reranking():
        if _enabled("reranker"):
            reranker(config.reranker_model.name, config.reranker_model.revision)
