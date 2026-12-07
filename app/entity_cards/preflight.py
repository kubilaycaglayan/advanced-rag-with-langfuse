"""Read-only readiness checks for evaluation: never call the general index builder."""
from app.entity_cards.artifacts import load_artifact, verify_sources
from app.entity_cards.validation import source_inventory


def selected_index_preflight(resolved):
    from app.indexing.passages import index_identity
    from app.indexing.manifests import get_ready_manifest
    from app.indexing.scenes import passages_in_order, scene_collection
    from app.retrieval.search import qdrant_client
    collection, fingerprint, _, _ = index_identity(resolved.config)
    manifest = get_ready_manifest(collection, fingerprint)
    if manifest is None:
        raise ValueError("selected artifact requires a ready existing passage index")
    qdrant = qdrant_client()
    if not qdrant.collection_exists(collection) or qdrant.count(collection_name=collection, exact=True).count != manifest["actual_point_count"]:
        raise ValueError("pinned passage collection is missing or changed")
    scenes = scene_collection(collection, resolved.config)
    if not qdrant.collection_exists(scenes):
        raise ValueError("pinned scene collection is missing")
    artifact, data = load_artifact(resolved.config.entity_index, collection=collection, corpus_checksum=resolved.corpus_checksum)
    if artifact["manifest_checksum"] != resolved.config.entity_index_checksum:
        raise ValueError("selected entity artifact changed after resolution")
    verify_sources(data, source_inventory(passages_in_order(qdrant, collection)))
    return {"collection": collection, "fingerprint": fingerprint, "already_indexed": True,
            "scenes": {"collection": scenes}, "entities": {"artifact_id": artifact["artifact_id"],
            "manifest_checksum": artifact["manifest_checksum"]}}


def comparison_preflight(resolved, protocol, snapshot, evaluators):
    """Freeze baseline and new variants against the same read-only source/scene state."""
    from app.entity_cards.contract import digest
    from app.experiments.metadata import _jsonable
    from app.indexing.entities import entity_cards_path
    from app.indexing.scenes import passages_in_order, scene_collection
    from app.indexing.manifests import get_ready_manifest
    from app.indexing.passages import index_identity
    from app.retrieval.search import qdrant_client
    config = resolved.config.manifest()
    config.pop("entity_index", None)
    config.pop("entity_index_checksum", None)
    from app.prompt_assets import ManagedJudgePrompt
    from app.evaluation.specs import JUDGE_MODELS, DEFAULT_CORRECTNESS
    from app.pipelines.config import resolve_ollama_model
    import os
    correctness = protocol.get("correctness_evaluator", DEFAULT_CORRECTNESS)
    if correctness in JUDGE_MODELS:
        raise ValueError("comparison requires an explicitly bounded evaluator executor")
    evaluator_url = (os.getenv("EVALUATOR_OLLAMA_URL") or os.getenv("OLLAMA_URL", "http://127.0.0.1:11434")).rstrip("/")
    actual_models = {}
    for name in (correctness, "citation_support_v1"):
        model = ManagedJudgePrompt(evaluators[name]).model or os.getenv("EVALUATOR_MODEL", "qwen3:8b")
        identity = resolve_ollama_model(model, base_url=evaluator_url)
        actual_models[name] = {"provider": "ollama", "model": identity.name, "digest": identity.digest, "url": evaluator_url}
    expected = {"evaluator_models": actual_models, "dataset_snapshot_sha256": snapshot["sha256"], "evaluators_hash": digest(_jsonable(evaluators)),
                "pipeline_config_hash": digest(config), "agent_settings_hash": digest(resolved.agent_settings.__dict__)}
    for key, value in expected.items():
        if protocol[key] != value:
            raise ValueError(f"frozen comparison {key} changed")
    qdrant = qdrant_client()
    collection, fingerprint, _, _ = index_identity(resolved.config)
    ready = get_ready_manifest(collection, fingerprint)
    if ready is None or not qdrant.collection_exists(collection):
        raise ValueError("comparison requires existing ready passage collection")
    sources = source_inventory(passages_in_order(qdrant, collection))
    if len(sources) != ready["actual_point_count"] or digest(list(sources.values())) != protocol["source_inventory_hash"]:
        raise ValueError("frozen comparison source inventory changed")
    scene_name = scene_collection(collection, resolved.config)
    points, offset = [], None
    while True:
        batch, offset = qdrant.scroll(collection_name=scene_name, offset=offset, limit=1000, with_payload=True, with_vectors=True)
        points.extend({"id": str(p.id), "payload": p.payload, "vector": p.vector} for p in batch)
        if offset is None:
            break
    if digest(sorted(points, key=lambda p: p["id"])) != protocol["scene_inventory_hash"]:
        raise ValueError("frozen comparison scene inventory changed")
    if resolved.config.entity_index:
        return selected_index_preflight(resolved)
    path = entity_cards_path(collection, resolved.config)
    if not path.exists():
        raise ValueError("retained baseline is unavailable; evaluation never builds it")
    return {"collection": collection, "fingerprint": fingerprint, "already_indexed": True,
            "scenes": {"collection": scene_name}, "entities": {"path": str(path)}}
