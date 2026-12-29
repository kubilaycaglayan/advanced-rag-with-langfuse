"""Persistent, approval-gated exact and semantic answer cache backed by Redis."""
from __future__ import annotations

import argparse
import base64
import hashlib
import json
import logging
import os
import threading
import time
from collections import defaultdict
from functools import lru_cache
from typing import Any
from urllib.parse import quote

import numpy as np

from app.cache import similarity
from app.identity import canonical_json

logger = logging.getLogger(__name__)
CACHE_FORMAT = 1
LAYERS = {"answer", "query", "embedding", "search", "rerank", "tool_read"}
PENDING_DAYS = 30
PENDING_SECONDS = PENDING_DAYS * 24 * 60 * 60
ANSWER_FIELDS = {
    "question", "answer", "citations", "reranked", "candidates", "baseline", "evidence",
    "generated_queries", "query_transformation_model", "agent_model", "agent_provider", "engine", "mode",
    "pipeline_id", "pipeline_version", "pipeline_derived", "pipeline_status", "corpus_id",
    "corpus_checksum", "profile_id", "profile_identity", "prompt_identity", "prompts",
}
KEY_ROOT = "answer-cache:v1"
SEMANTIC_MATCH_TYPES = frozenset({"semantic_slot", "semantic_nli"})
_MAX_NLI_CANDIDATES = 3

# Process-local cache of decoded semantic entries per scope, invalidated by Redis sem-rev token.
_LOCAL_SEM_LOCK = threading.Lock()
_LOCAL_SEM_CACHE: dict[str, tuple[str, list[dict[str, Any]]]] = {}
_LOCAL_SEM_CACHE_MAX = 16


def clear_local_semantic_cache() -> None:
    """Clear in-process decoded semantic index entries (useful on clear() and in tests)."""
    with _LOCAL_SEM_LOCK:
        _LOCAL_SEM_CACHE.clear()


@lru_cache(maxsize=1)
def _redis_client():
    import redis
    return redis.Redis.from_url(
        os.getenv("ANSWER_CACHE_REDIS_URL", "redis://127.0.0.1:6379/0"),
        decode_responses=True, socket_connect_timeout=0.25, socket_timeout=0.25,
        health_check_interval=30)


def normalize_layers(layers: list[str] | None) -> tuple[str, ...]:
    if layers is None:
        return tuple(sorted(LAYERS))
    if not isinstance(layers, list) or any(not isinstance(layer, str) for layer in layers):
        raise ValueError("cache_layers must be an array of strings")
    unknown = sorted(set(layers) - LAYERS)
    if unknown:
        raise ValueError(f"unsupported cache layer(s): {', '.join(unknown)}")
    return tuple(dict.fromkeys(layers))


def identity(*, project_id: str, corpus_id: str, pipeline_version: str,
             pipeline_fingerprint: str, pipeline_id: str, corpus_checksum: str,
             profile_id: str, profile_identity: str, prompt_identity: str,
             collection: str, question: str, config: dict[str, Any],
             agent_settings: dict[str, Any] | None,
             runtime_settings: dict[str, Any] | None = None,
             execution_identity: dict[str, Any] | None = None) -> dict[str, Any]:
    """Build the complete namespace and exact-input identity for one answer."""
    dimensions = {
        "cache_format": CACHE_FORMAT,
        "project_id": project_id,
        "corpus_id": corpus_id,
        "pipeline_version": pipeline_version,
        "pipeline_fingerprint": pipeline_fingerprint,
        "pipeline_id": pipeline_id,
        "corpus_checksum": corpus_checksum,
        "profile_id": profile_id,
        "profile_identity": profile_identity,
        "prompt_identity": prompt_identity,
        "collection": collection,
        "config": config,
        "agent_settings": agent_settings,
        "runtime_settings": runtime_settings,
        "question": question,
    }
    if execution_identity is not None:
        dimensions["execution_identity"] = execution_identity
    # Keep the submitted spelling for traceability and scoped cache clearing, but
    # make answer reuse insensitive to capitalization.
    key_dimensions = {**dimensions, "question": str(question).casefold()}
    return {**dimensions, "cache_key": hashlib.sha256(
        canonical_json(key_dimensions).encode("utf-8")).hexdigest()}


def _scope_prefix(scope: dict[str, Any]) -> str:
    project = quote(str(scope["project_id"]), safe="")
    corpus = quote(str(scope["corpus_id"]), safe="")
    pipeline = quote(str(scope["pipeline_version"]), safe="")
    return f"{KEY_ROOT}:project/{project}:corpus/{corpus}:pipeline/{pipeline}"


def _scope_hash(scope: dict[str, Any]) -> str:
    """Hash all cache scope dimensions except the question text and cache_key."""
    dimensions = {k: v for k, v in scope.items() if k not in {"question", "cache_key"}}
    return hashlib.sha256(canonical_json(dimensions).encode("utf-8")).hexdigest()


def _text_hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _answer_key(scope: dict[str, Any]) -> str:
    return f"{_scope_prefix(scope)}:answer/{scope['cache_key']}"


def _answer_key_for(scope: dict[str, Any], cache_key: str) -> str:
    return f"{_scope_prefix(scope)}:answer/{cache_key}"


def _surface_key(scope: dict[str, Any], surface: str) -> str:
    return f"{_scope_prefix(scope)}:surface/{_scope_hash(scope)}/{_text_hash(surface)}"


def _canonical_key(scope: dict[str, Any], canonical_text: str) -> str:
    return f"{_scope_prefix(scope)}:canonical/{_scope_hash(scope)}/{_text_hash(canonical_text)}"


def _sem_hash_key(scope: dict[str, Any]) -> str:
    return f"{_scope_prefix(scope)}:sem/{_scope_hash(scope)}"


def _sem_item_prefix(scope: dict[str, Any]) -> str:
    return f"{_scope_prefix(scope)}:sem-item/{_scope_hash(scope)}"


def _sem_rev_key(scope: dict[str, Any]) -> str:
    return f"{_scope_prefix(scope)}:sem-rev/{_scope_hash(scope)}"


def _block_key(scope: dict[str, Any], canonical_question: str, target_cache_key: str) -> str:
    pair_hash = _text_hash(f"{canonical_question}|{target_cache_key}")
    return f"{_scope_prefix(scope)}:sem-block/{_scope_hash(scope)}/{pair_hash}"


def _backfill_key(scope: dict[str, Any]) -> str:
    return f"{_scope_prefix(scope)}:sem-backfilled/{_scope_hash(scope)}"


def _encode_vec(vec: list[float] | np.ndarray | None) -> str | None:
    if vec is None:
        return None
    arr = np.asarray(vec, dtype=np.float32)
    if arr.ndim != 1 or arr.size == 0:
        return None
    return base64.b64encode(arr.tobytes()).decode("ascii")


def _decode_vec(encoded: str | None) -> np.ndarray | None:
    if not encoded:
        return None
    try:
        raw = base64.b64decode(encoded.encode("ascii"))
        arr = np.frombuffer(raw, dtype=np.float32)
        return arr.copy() if arr.size > 0 else None
    except Exception:
        return None


def _mget(client: Any, keys: list[str]) -> list[str | None]:
    if hasattr(client, "mget"):
        return list(client.mget(keys))
    return [client.get(k) for k in keys]


def _sem_hget(client: Any, scope: dict[str, Any], cache_key: str) -> str | None:
    if hasattr(client, "hget"):
        return client.hget(_sem_hash_key(scope), cache_key)
    return client.get(f"{_sem_item_prefix(scope)}/{cache_key}")


def _sem_hset(client: Any, scope: dict[str, Any], cache_key: str, value: str) -> None:
    if hasattr(client, "hset"):
        client.hset(_sem_hash_key(scope), cache_key, value)
    else:
        client.set(f"{_sem_item_prefix(scope)}/{cache_key}", value)


def _sem_hdel(client: Any, scope: dict[str, Any], cache_key: str) -> None:
    if hasattr(client, "hdel"):
        client.hdel(_sem_hash_key(scope), cache_key)
    else:
        client.delete(f"{_sem_item_prefix(scope)}/{cache_key}")


def _sem_hgetall(client: Any, scope: dict[str, Any]) -> dict[str, str]:
    if hasattr(client, "hgetall"):
        raw = client.hgetall(_sem_hash_key(scope))
        return dict(raw) if raw else {}
    prefix = f"{_sem_item_prefix(scope)}/"
    entries: dict[str, str] = {}
    for key in client.scan_iter(match=f"{prefix}*", count=200):
        val = client.get(key)
        if val is not None:
            entries[key[len(prefix):]] = val
    return entries


def _bump_sem_rev(client: Any, scope: dict[str, Any]) -> str:
    rev_key = _sem_rev_key(scope)
    sem_key = _sem_hash_key(scope)
    if hasattr(client, "incr"):
        token = str(client.incr(rev_key))
    else:
        token = f"{time.time_ns()}"
        client.set(rev_key, token)
    with _LOCAL_SEM_LOCK:
        _LOCAL_SEM_CACHE.pop(sem_key, None)
    return token


def _build_index_entry(
    question: str,
    semantic_context: similarity.SemanticContext,
    *,
    include_embedding: bool,
) -> dict[str, Any]:
    lexicon = semantic_context.resolve_lexicon()
    sig = similarity.parse_query(question, lexicon)
    vec_b64 = None
    if include_embedding and sig.slotted_text:
        vec = semantic_context.encode(sig.slotted_text)
        vec_b64 = _encode_vec(vec)
    return {
        "question": str(question),
        "sig": sig.to_dict(),
        "vec_b64": vec_b64,
        "emb_model": semantic_context.embedding_model,
        "emb_rev": semantic_context.embedding_revision,
    }


def _write_index_entry(
    client: Any,
    scope: dict[str, Any],
    entry: dict[str, Any],
    *,
    bump_rev: bool = True,
) -> None:
    cache_key = str(scope["cache_key"])
    sig_dict = entry.get("sig") or {}
    surface = str(sig_dict.get("surface") or "")
    canonical_text = str(sig_dict.get("canonical_text") or "")
    if surface:
        client.set(_surface_key(scope, surface), cache_key)
    if canonical_text:
        client.set(_canonical_key(scope, canonical_text), cache_key)
    _sem_hset(client, scope, cache_key, canonical_json(entry))
    if bump_rev:
        _bump_sem_rev(client, scope)


def _index_entry(
    client: Any,
    scope: dict[str, Any],
    *,
    semantic_context: similarity.SemanticContext | None = None,
    precomputed_entry: dict[str, Any] | None = None,
    bump_rev: bool = True,
) -> bool:
    if precomputed_entry is not None:
        _write_index_entry(client, scope, precomputed_entry, bump_rev=bump_rev)
        return True
    if semantic_context is None:
        return False
    entry = _build_index_entry(
        str(scope.get("question") or ""),
        semantic_context,
        include_embedding=semantic_context.uses_embeddings,
    )
    _write_index_entry(client, scope, entry, bump_rev=bump_rev)
    return True


def _unindex_entry(
    client: Any,
    scope: dict[str, Any],
    cache_key: str,
    *,
    extra_canonical: str | None = None,
) -> None:
    try:
        raw = _sem_hget(client, scope, cache_key)
        if raw:
            entry = json.loads(raw)
            sig_dict = entry.get("sig") or {}
            surface = str(sig_dict.get("surface") or "")
            canonical_text = str(sig_dict.get("canonical_text") or "")
            if surface:
                skey = _surface_key(scope, surface)
                if client.get(skey) == cache_key:
                    client.delete(skey)
            if canonical_text:
                ckey = _canonical_key(scope, canonical_text)
                if client.get(ckey) == cache_key:
                    client.delete(ckey)
        if extra_canonical:
            ekey = _canonical_key(scope, extra_canonical)
            if client.get(ekey) == cache_key:
                client.delete(ekey)
        _sem_hdel(client, scope, cache_key)
        _bump_sem_rev(client, scope)
    except Exception as exc:
        logger.warning("Answer cache secondary unindex failed for %s: %s", cache_key, exc)


def _backfill_scope(
    client: Any,
    scope: dict[str, Any],
    semantic_context: similarity.SemanticContext,
    *,
    force: bool = False,
) -> int:
    """Index pre-existing approved exact answers belonging to this exact scope_hash."""
    target_hash = _scope_hash(scope)
    prefix = _scope_prefix(scope)
    existing = {} if force else _sem_hgetall(client, scope)
    indexed = 0
    for key in client.scan_iter(match=f"{prefix}:answer/*", count=200):
        raw = client.get(key)
        if not raw:
            continue
        try:
            record = json.loads(raw)
        except (TypeError, ValueError):
            continue
        rec_scope = record.get("scope")
        payload = record.get("payload")
        if (
            not isinstance(rec_scope, dict)
            or not isinstance(payload, dict)
            or not isinstance(payload.get("answer"), str)
            or not payload["answer"].strip()
        ):
            continue
        if _scope_hash(rec_scope) != target_hash:
            continue
        rec_cache_key = str(rec_scope.get("cache_key") or "")
        if rec_cache_key and rec_cache_key in existing:
            try:
                prev = json.loads(existing[rec_cache_key])
                has_sig = isinstance(prev.get("sig"), dict)
                has_vec = (
                    bool(prev.get("vec_b64"))
                    and prev.get("emb_model") == semantic_context.embedding_model
                    and prev.get("emb_rev") == semantic_context.embedding_revision
                )
                if has_sig and (not semantic_context.uses_embeddings or has_vec):
                    continue
            except (TypeError, ValueError):
                pass
        entry = _build_index_entry(
            str(rec_scope.get("question") or ""),
            semantic_context,
            include_embedding=semantic_context.uses_embeddings,
        )
        _write_index_entry(client, rec_scope, entry, bump_rev=False)
        indexed += 1
    if indexed or not client.get(_sem_rev_key(scope)):
        _bump_sem_rev(client, scope)
    marker = "phase2" if semantic_context.uses_embeddings else "phase1"
    client.set(_backfill_key(scope), marker)
    return indexed


def _load_scope_entries(
    client: Any,
    scope: dict[str, Any],
    rev_token: str | None,
) -> list[dict[str, Any]]:
    sem_key = _sem_hash_key(scope)
    if rev_token is not None:
        with _LOCAL_SEM_LOCK:
            cached = _LOCAL_SEM_CACHE.get(sem_key)
            if cached is not None and cached[0] == rev_token:
                return cached[1]
    raw_map = _sem_hgetall(client, scope)
    entries: list[dict[str, Any]] = []
    for cache_key, raw_entry in raw_map.items():
        try:
            data = json.loads(raw_entry)
            sig_dict = data.get("sig")
            if not isinstance(sig_dict, dict):
                continue
            question = str(data.get("question") or "")
            sig = similarity.QuerySignature.from_dict(sig_dict, raw=question)
            entries.append({
                "cache_key": str(cache_key),
                "question": question,
                "sig": sig,
                "vec": _decode_vec(data.get("vec_b64")),
                "emb_model": data.get("emb_model"),
                "emb_rev": data.get("emb_rev"),
            })
        except Exception:
            continue
    if rev_token is not None:
        with _LOCAL_SEM_LOCK:
            if len(_LOCAL_SEM_CACHE) >= _LOCAL_SEM_CACHE_MAX:
                _LOCAL_SEM_CACHE.pop(next(iter(_LOCAL_SEM_CACHE)))
            _LOCAL_SEM_CACHE[sem_key] = (rev_token, entries)
    return entries


def _load_valid_answer(
    client: Any,
    scope: dict[str, Any],
    target_cache_key: str,
) -> tuple[dict[str, Any], str | None, str | None] | None:
    """Load and validate an approved answer record for target_cache_key inside the same scope_hash."""
    key = _answer_key_for(scope, target_cache_key)
    encoded = client.get(key)
    if not encoded:
        return None
    try:
        record = json.loads(encoded)
    except (TypeError, ValueError):
        return None
    payload = record.get("payload")
    rec_scope = record.get("scope")
    if (
        not isinstance(payload, dict)
        or not isinstance(payload.get("answer"), str)
        or not isinstance(rec_scope, dict)
        or _scope_hash(rec_scope) != _scope_hash(scope)
    ):
        return None
    return payload, record.get("source_trace_id"), str(rec_scope.get("question") or "")


def _same_identity_ignoring_question_case(candidate: dict[str, Any], scope: dict[str, Any]) -> bool:
    def normalized(value: dict[str, Any]) -> dict[str, Any]:
        dimensions = {key: item for key, item in value.items() if key != "cache_key"}
        dimensions["question"] = str(dimensions.get("question", "")).casefold()
        return dimensions

    return canonical_json(normalized(candidate)) == canonical_json(normalized(scope))


def _answer_payload(payload: dict[str, Any]) -> dict[str, Any]:
    return {key: value for key, value in payload.items() if key in ANSWER_FIELDS}


def _set_match(match_out: dict[str, Any] | None, **fields: Any) -> None:
    if match_out is not None:
        match_out.update(fields)


def _semantic_lookup(
    client: Any,
    scope: dict[str, Any],
    semantic_context: similarity.SemanticContext,
    match_out: dict[str, Any] | None,
) -> tuple[dict[str, Any] | None, str, str | None]:
    lexicon = semantic_context.resolve_lexicon()
    sig = similarity.parse_query(str(scope.get("question") or ""), lexicon)
    _set_match(
        match_out,
        semantic_mode=semantic_context.mode,
        canonical_question=sig.canonical_text,
        slotted_question=sig.slotted_text,
    )
    if not sig.surface:
        return None, "miss", None

    backfill_k = _backfill_key(scope)
    surface_k = _surface_key(scope, sig.surface)
    canonical_k = _canonical_key(scope, sig.canonical_text)
    rev_k = _sem_rev_key(scope)

    fetched = _mget(client, [backfill_k, surface_k, canonical_k, rev_k])
    backfill_marker, surface_target, canonical_target, rev_token = fetched

    needs_backfill = (
        backfill_marker != "phase2"
        if semantic_context.uses_embeddings
        else backfill_marker not in {"phase1", "phase2"}
    )
    if needs_backfill:
        _backfill_scope(client, scope, semantic_context)
        surface_target, canonical_target, rev_token = _mget(client, [surface_k, canonical_k, rev_k])

    # Tier 0: Surface normalized exact match (<0.1 ms)
    if surface_target:
        loaded = _load_valid_answer(client, scope, surface_target)
        if loaded is not None:
            payload, source_trace_id, matched_q = loaded
            _set_match(
                match_out,
                match_type="surface",
                matched_cache_key=surface_target,
                matched_question=matched_q,
            )
            return payload, "hit", source_trace_id
        client.delete(surface_k)

    # Tier 1: Corpus-entity + guarded 1-edit typo canonical match (<0.1 ms)
    if canonical_target:
        loaded = _load_valid_answer(client, scope, canonical_target)
        if loaded is not None:
            payload, source_trace_id, matched_q = loaded
            _set_match(
                match_out,
                match_type="canonical",
                matched_cache_key=canonical_target,
                matched_question=matched_q,
            )
            return payload, "hit", source_trace_id
        client.delete(canonical_k)

    if not semantic_context.uses_embeddings:
        return None, "miss", None

    # Tier 2: Entity-slotted dense similarity + strict hard guards
    entries = _load_scope_entries(client, scope, rev_token)
    guarded: list[dict[str, Any]] = []
    for entry in entries:
        ok, _reason = similarity.passes_hard_guards(sig, entry["sig"])
        if ok:
            guarded.append(entry)
    if not guarded:
        return None, "miss", None

    # Encode query ONLY when at least one approved entry passed all structural guards.
    query_vec_list = semantic_context.encode(sig.slotted_text)
    if not query_vec_list:
        return None, "miss", None
    q_vec = np.asarray(query_vec_list, dtype=np.float32)

    scored: list[tuple[float, dict[str, Any]]] = []
    for entry in guarded:
        e_vec = entry.get("vec")
        if e_vec is None or e_vec.shape != q_vec.shape:
            # Lazily compute vector if an entry was indexed without embeddings.
            vec_list = semantic_context.encode(entry["sig"].slotted_text)
            if not vec_list:
                continue
            e_vec = np.asarray(vec_list, dtype=np.float32)
            if e_vec.shape != q_vec.shape:
                continue
            entry["vec"] = e_vec
        cos = float(np.dot(q_vec, e_vec))
        scored.append((cos, entry))

    if not scored:
        return None, "miss", None
    scored.sort(key=lambda item: item[0], reverse=True)

    # Check Tier 2 high-confidence slotted cosine threshold (>= 0.90)
    for cos, entry in scored:
        if cos < semantic_context.slot_cos_threshold:
            break
        target_key = entry["cache_key"]
        if client.get(_block_key(scope, sig.canonical_text, target_key)):
            continue
        loaded = _load_valid_answer(client, scope, target_key)
        if loaded is None:
            _unindex_entry(client, scope, target_key)
            continue
        payload, source_trace_id, matched_q = loaded
        _set_match(
            match_out,
            match_type="semantic_slot",
            matched_cache_key=target_key,
            matched_question=matched_q,
            slot_cos=round(cos, 4),
        )
        return payload, "hit", source_trace_id

    # Tier 3: Optional bidirectional NLI verification (phase2b / phase2b_shadow)
    if semantic_context.uses_nli:
        nli_checked = 0
        for cos, entry in scored:
            if cos < semantic_context.nli_candidate_threshold or nli_checked >= _MAX_NLI_CANDIDATES:
                break
            target_key = entry["cache_key"]
            if client.get(_block_key(scope, sig.canonical_text, target_key)):
                continue
            nli_checked += 1
            nli_score = semantic_context.score_nli(sig.canonical_text, entry["sig"].canonical_text)
            if nli_score >= semantic_context.nli_threshold:
                if semantic_context.mode == "phase2b_shadow":
                    _set_match(
                        match_out,
                        shadow_hit=True,
                        shadow_matched_cache_key=target_key,
                        shadow_matched_question=entry["question"],
                        shadow_slot_cos=round(cos, 4),
                        shadow_nli_score=round(nli_score, 4),
                    )
                    return None, "miss", None
                loaded = _load_valid_answer(client, scope, target_key)
                if loaded is None:
                    _unindex_entry(client, scope, target_key)
                    continue
                payload, source_trace_id, matched_q = loaded
                _set_match(
                    match_out,
                    match_type="semantic_nli",
                    matched_cache_key=target_key,
                    matched_question=matched_q,
                    slot_cos=round(cos, 4),
                    nli_score=round(nli_score, 4),
                )
                return payload, "hit", source_trace_id

    _set_match(match_out, best_guarded_slot_cos=round(scored[0][0], 4))
    return None, "miss", None


def lookup(
    scope: dict[str, Any],
    *,
    semantic_context: similarity.SemanticContext | None = None,
    match_out: dict[str, Any] | None = None,
) -> tuple[dict[str, Any] | None, str, str | None]:
    try:
        client = _redis_client()
        key = _answer_key(scope)
        encoded = client.get(key)
        if encoded is not None:
            record = json.loads(encoded)
            payload = record.get("payload")
            if not isinstance(payload, dict) or not isinstance(payload.get("answer"), str):
                client.delete(key)
                return None, "miss", None
            rec_scope = record.get("scope") or {}
            _set_match(
                match_out,
                match_type="exact",
                matched_cache_key=scope["cache_key"],
                matched_question=str(rec_scope.get("question") or scope.get("question") or ""),
            )
            return payload, "hit", record.get("source_trace_id")

        if semantic_context is not None and semantic_context.mode != "off":
            try:
                payload, status, source_trace_id = _semantic_lookup(client, scope, semantic_context, match_out)
                if payload is not None:
                    return payload, status, source_trace_id
                _set_match(match_out, match_type="miss")
                return None, "miss", None
            except Exception as exc:
                logger.warning("Semantic answer cache lookup failed open: %s", exc)
                _set_match(match_out, match_type="miss", semantic_error=type(exc).__name__)
                return None, "miss", None

        # Legacy exact-mode fallback: existing entries keyed with original question casing.
        prefix = _scope_prefix(scope)
        for legacy_key in client.scan_iter(match=f"{prefix}:answer/*", count=200):
            legacy_encoded = client.get(legacy_key)
            try:
                legacy_record = json.loads(legacy_encoded or "{}")
            except (TypeError, ValueError):
                continue
            legacy_scope = legacy_record.get("scope")
            if (legacy_key != key and isinstance(legacy_scope, dict)
                    and _same_identity_ignoring_question_case(legacy_scope, scope)):
                encoded = legacy_encoded
                client.set(key, encoded)
                break
        if encoded is None:
            _set_match(match_out, match_type="miss")
            return None, "miss", None
        record = json.loads(encoded)
        payload = record.get("payload")
        if not isinstance(payload, dict) or not isinstance(payload.get("answer"), str):
            client.delete(key)
            return None, "miss", None
        rec_scope = record.get("scope") or {}
        _set_match(
            match_out,
            match_type="legacy_exact",
            matched_cache_key=scope["cache_key"],
            matched_question=str(rec_scope.get("question") or scope.get("question") or ""),
        )
        return payload, "hit", record.get("source_trace_id")
    except Exception as exc:
        logger.warning("Answer cache lookup failed: %s", exc)
        _set_match(match_out, match_type="unavailable")
        return None, "unavailable", None


def stage_candidate(
    scope: dict[str, Any],
    payload: dict[str, Any],
    *,
    trace_id: str | None,
    owner_id: str | None,
    semantic_context: similarity.SemanticContext | None = None,
) -> bool:
    if not trace_id or not owner_id or not isinstance(payload.get("answer"), str) or not payload["answer"].strip():
        return False
    candidate: dict[str, Any] = {"scope": scope, "payload": _answer_payload(payload), "owner_id": owner_id}
    if semantic_context is not None and semantic_context.mode != "off":
        try:
            candidate["semantic_entry"] = _build_index_entry(
                str(scope.get("question") or ""),
                semantic_context,
                include_embedding=semantic_context.uses_embeddings,
            )
        except Exception as exc:
            logger.warning("Semantic staging index build failed open: %s", exc)
    try:
        _redis_client().set(f"{KEY_ROOT}:pending/{trace_id}", canonical_json(candidate), ex=PENDING_SECONDS)
        return True
    except Exception as exc:
        logger.warning("Answer cache candidate write failed: %s", exc)
        return False


def mark_served(
    *,
    trace_id: str | None,
    scope: dict[str, Any],
    owner_id: str | None,
    source_trace_id: str | None,
    match_info: dict[str, Any] | None = None,
) -> bool:
    if not trace_id or not owner_id:
        return False
    try:
        served: dict[str, Any] = {
            "scope": scope,
            "owner_id": owner_id,
            "source_trace_id": source_trace_id,
        }
        if match_info:
            if match_info.get("match_type"):
                served["match_type"] = str(match_info["match_type"])
            if match_info.get("matched_cache_key"):
                served["matched_cache_key"] = str(match_info["matched_cache_key"])
            if match_info.get("canonical_question"):
                served["canonical_question"] = str(match_info["canonical_question"])
        _redis_client().set(f"{KEY_ROOT}:served/{trace_id}", canonical_json(served), ex=PENDING_SECONDS)
        return True
    except Exception as exc:
        logger.warning("Answer cache served-answer write failed: %s", exc)
        return False


def store_approved(
    scope: dict[str, Any],
    payload: dict[str, Any],
    *,
    trace_id: str | None,
    approval_source: str,
    correctness_score: float | None = None,
    semantic_context: similarity.SemanticContext | None = None,
    precomputed_entry: dict[str, Any] | None = None,
) -> bool:
    if approval_source == "correctness":
        if correctness_score is None or correctness_score < 0.90:
            return False
    elif approval_source != "thumbs_up":
        raise ValueError("approval_source must be correctness or thumbs_up")
    if not isinstance(payload.get("answer"), str) or not payload["answer"].strip():
        return False
    value = {"scope": scope, "payload": _answer_payload(payload), "source_trace_id": trace_id,
             "approval_source": approval_source, "correctness_score": correctness_score}
    try:
        client = _redis_client()
        client.set(_answer_key(scope), canonical_json(value))
        try:
            indexed = _index_entry(
                client,
                scope,
                semantic_context=semantic_context,
                precomputed_entry=precomputed_entry,
            )
            if not indexed:
                # Mark backfill stale so a future semantic lookup picks up this approved answer.
                client.delete(_backfill_key(scope))
        except Exception as exc:
            logger.warning("Approved answer secondary indexing failed open: %s", exc)
            try:
                client.delete(_backfill_key(scope))
            except Exception:
                pass
        return True
    except Exception as exc:
        logger.warning("Approved answer cache write failed: %s", exc)
        return False


def record_feedback(*, trace_id: str, owner_id: str, helpful: bool) -> str:
    """Promote a held answer on thumbs-up, or invalidate/blocklist a served answer on thumbs-down."""
    client = _redis_client()
    pending_key, served_key = f"{KEY_ROOT}:pending/{trace_id}", f"{KEY_ROOT}:served/{trace_id}"
    pending_raw, served_raw = client.get(pending_key), client.get(served_key)
    pending = json.loads(pending_raw) if pending_raw else None
    served = json.loads(served_raw) if served_raw else None
    record = pending or served
    if record is None:
        return "not_found"
    if record.get("owner_id") != owner_id:
        raise PermissionError("answer does not belong to this browser session")
    if helpful and pending:
        scope = pending["scope"]
        precomputed = pending.get("semantic_entry") if isinstance(pending.get("semantic_entry"), dict) else None
        if not store_approved(
            scope,
            pending["payload"],
            trace_id=trace_id,
            approval_source="thumbs_up",
            precomputed_entry=precomputed,
        ):
            raise RuntimeError("approved answer could not be written to cache")
        client.delete(pending_key)
        client.set(served_key, canonical_json({"scope": scope, "owner_id": owner_id,
                    "source_trace_id": trace_id, "match_type": "exact",
                    "matched_cache_key": scope["cache_key"]}), ex=PENDING_SECONDS)
        return "promoted"
    if not helpful and served:
        scope = served["scope"]
        match_type = str(served.get("match_type") or "exact")
        matched_cache_key = str(served.get("matched_cache_key") or scope["cache_key"])
        key = _answer_key_for(scope, matched_cache_key)
        current = client.get(key)
        source_trace_id = json.loads(current).get("source_trace_id") if current else None
        if current and source_trace_id == served.get("source_trace_id"):
            if match_type in SEMANTIC_MATCH_TYPES:
                canon_q = str(
                    served.get("canonical_question")
                    or similarity.parse_query(str(scope.get("question") or "")).canonical_text
                )
                client.set(_block_key(scope, canon_q, matched_cache_key), "1")
                client.delete(served_key)
                return "blocklisted"
            client.delete(key)
            _unindex_entry(
                client,
                scope,
                matched_cache_key,
                extra_canonical=served.get("canonical_question"),
            )
            client.delete(served_key)
            return "invalidated"
        client.delete(served_key)
        return "not_approved"
    return "not_approved"


def _matches(scope: dict[str, Any], project_id: str, corpus_id: str,
             pipeline_version: str | None, question: str | None) -> bool:
    return (scope.get("project_id") == project_id and scope.get("corpus_id") == corpus_id
            and (pipeline_version is None or scope.get("pipeline_version") == pipeline_version)
            and (question is None or str(scope.get("question", "")).casefold() == str(question).casefold()))


def _scan(match: str) -> list[str]:
    return list(_redis_client().scan_iter(match=match, count=200))


def clear(*, project_id: str | None, selected_corpus_id: str | None,
          pipeline_version: str | None, question: str | None, all_entries: bool = False) -> int:
    client = _redis_client()
    if all_entries:
        keys = _scan(f"{KEY_ROOT}:*")
        approved_count = sum(":answer/" in key for key in keys)
        if keys:
            client.delete(*keys)
        clear_local_semantic_cache()
        return approved_count
    if not project_id or not selected_corpus_id:
        raise ValueError("scoped cache clearing requires --project-id and --corpus-id; use --all for a whole-cache clear")
    prefix = (f"{KEY_ROOT}:project/{quote(project_id, safe='')}:"
              f"corpus/{quote(selected_corpus_id, safe='')}:pipeline/")
    pipe_part = quote(pipeline_version, safe="") if pipeline_version else "*"
    answer_pattern = f"{prefix}{pipe_part}:answer/*"
    keys_to_delete: set[str] = set()
    unindex_targets: list[tuple[dict[str, Any], str]] = []
    for key in _scan(answer_pattern):
        try:
            record = json.loads(client.get(key) or "{}")
            scope = record.get("scope") or {}
            if question is None or str(scope.get("question", "")).casefold() == str(question).casefold():
                keys_to_delete.add(key)
                if question is not None and isinstance(scope, dict) and scope.get("cache_key"):
                    unindex_targets.append((scope, str(scope["cache_key"])))
        except (TypeError, ValueError):
            keys_to_delete.add(key)
    if question is None:
        for sec_kind in ("surface", "canonical", "sem", "sem-rev", "sem-block", "sem-backfilled", "sem-item"):
            keys_to_delete.update(_scan(f"{prefix}{pipe_part}:{sec_kind}/*"))
    for kind in ("pending", "served"):
        for key in _scan(f"{KEY_ROOT}:{kind}/*"):
            try:
                record = json.loads(client.get(key) or "{}")
                scope = record.get("scope") or {}
                if _matches(scope, project_id, selected_corpus_id, pipeline_version, question):
                    keys_to_delete.add(key)
            except (TypeError, ValueError):
                continue
    answer_count = sum(":answer/" in key for key in keys_to_delete)
    if keys_to_delete:
        client.delete(*keys_to_delete)
    for rec_scope, cache_key in unindex_targets:
        _unindex_entry(client, rec_scope, cache_key)
    clear_local_semantic_cache()
    return answer_count


def reindex(
    *,
    project_id: str | None = None,
    selected_corpus_id: str | None = None,
    pipeline_version: str | None = None,
    mode: str | None = None,
) -> dict[str, Any]:
    """Explicitly rebuild secondary semantic indexes for existing approved answer entries."""
    from app.pipelines.resolver import resolve

    active_mode = similarity.semantic_mode() if mode is None else mode.strip().lower()
    if active_mode == "off":
        return {"reindexed": 0, "scopes": 0, "mode": active_mode}
    client = _redis_client()
    pattern = f"{KEY_ROOT}:project/*:corpus/*:pipeline/*:answer/*"
    scopes_seen: dict[str, dict[str, Any]] = {}
    for key in _scan(pattern):
        try:
            record = json.loads(client.get(key) or "{}")
            scope = record.get("scope") or {}
            if project_id and scope.get("project_id") != project_id:
                continue
            if selected_corpus_id and scope.get("corpus_id") != selected_corpus_id:
                continue
            if pipeline_version and scope.get("pipeline_version") != pipeline_version:
                continue
            sh = _scope_hash(scope)
            if sh not in scopes_seen:
                scopes_seen[sh] = scope
        except (TypeError, ValueError):
            continue

    reindexed = 0
    for scope in scopes_seen.values():
        try:
            resolved = resolve(scope.get("pipeline_version"))
            ctx = similarity.build_semantic_context(resolved, scope.get("collection"), mode=active_mode)
            if ctx is not None:
                reindexed += _backfill_scope(client, scope, ctx, force=True)
        except Exception as exc:
            logger.warning("Reindex skipped pipeline %s: %s", scope.get("pipeline_version"), exc)
    clear_local_semantic_cache()
    return {"reindexed": reindexed, "scopes": len(scopes_seen), "mode": active_mode}


def stats() -> list[dict[str, Any]]:
    grouped: dict[tuple[str, str, str], dict[str, int]] = defaultdict(lambda: {"entries": 0, "payload_bytes": 0})
    client = _redis_client()
    for key in _scan(f"{KEY_ROOT}:project/*:corpus/*:pipeline/*:answer/*"):
        try:
            record = json.loads(client.get(key) or "{}")
            scope = record.get("scope") or {}
            group = grouped[(scope["project_id"], scope["corpus_id"], scope["pipeline_version"])]
            group["entries"] += 1
            group["payload_bytes"] += len(canonical_json(record).encode("utf-8"))
        except (TypeError, ValueError, KeyError):
            continue
    return [{"project_id": project, "corpus_id": corpus, "pipeline_version": pipeline, **counts}
            for (project, corpus, pipeline), counts in sorted(grouped.items())]


def cli() -> int:
    parser = argparse.ArgumentParser(description="Inspect, clear, or reindex approved answer cache entries")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("stats", help="show approved entries grouped by project, corpus and pipeline")
    remove = commands.add_parser("clear", help="clear a scoped cache or explicitly clear all entries")
    remove.add_argument("--project-id")
    remove.add_argument("--corpus-id")
    remove.add_argument("--pipeline-version")
    remove.add_argument("--question")
    remove.add_argument("--all", action="store_true", dest="all_entries")
    idx = commands.add_parser("reindex", help="rebuild secondary semantic cache indexes for approved entries")
    idx.add_argument("--project-id")
    idx.add_argument("--corpus-id")
    idx.add_argument("--pipeline-version")
    idx.add_argument("--mode")
    args = parser.parse_args()
    if args.command == "stats":
        print(json.dumps(stats(), ensure_ascii=False, indent=2))
    elif args.command == "reindex":
        print(json.dumps(reindex(
            project_id=args.project_id,
            selected_corpus_id=args.corpus_id,
            pipeline_version=args.pipeline_version,
            mode=args.mode,
        ), ensure_ascii=False, indent=2))
    else:
        print(json.dumps({"deleted": clear(project_id=args.project_id,
                selected_corpus_id=args.corpus_id, pipeline_version=args.pipeline_version,
                question=args.question, all_entries=args.all_entries)}))
    return 0


if __name__ == "__main__":
    raise SystemExit(cli())
