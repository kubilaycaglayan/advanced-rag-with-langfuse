"""Read-only source and scene pins, checked again before any extraction build."""
from app.entity_cards.contract import digest
from app.entity_cards.validation import source_inventory


def scene_inventory(qdrant, collection):
    points, offset = [], None
    while True:
        batch, offset = qdrant.scroll(collection_name=collection, offset=offset, limit=1000, with_payload=True, with_vectors=True)
        points.extend({"id": str(p.id), "payload": p.payload, "vector": p.vector} for p in batch)
        if offset is None:
            break
    return sorted(points, key=lambda p: p["id"])


def live_inventory(pipeline="v2.19"):
    from app.pipelines.resolver import resolve
    from app.indexing.scenes import passages_in_order, scene_collection
    from app.indexing.passages import index_identity
    from app.indexing.manifests import get_ready_manifest
    from app.retrieval.search import qdrant_client
    from app.corpus_config import corpus_id
    run = resolve(pipeline)
    collection = run.index["collection"]
    qdrant = qdrant_client()
    fingerprint = index_identity(run.config)[1]
    ready = get_ready_manifest(collection, fingerprint)
    if ready is None or not qdrant.collection_exists(collection):
        raise ValueError("inventory requires an existing ready passage index")
    source = source_inventory(passages_in_order(qdrant, collection))
    if len(source) != ready["actual_point_count"] or len(source) != ready["expected_point_count"]:
        raise ValueError("source count changed from ready manifest")
    scene_name = scene_collection(collection, run.config)
    if not qdrant.collection_exists(scene_name):
        raise ValueError("pinned scene index unavailable")
    scenes = scene_inventory(qdrant, scene_name)
    if not scenes:
        raise ValueError("empty scene index")
    return {"corpus": corpus_id(), "corpus_checksum": run.corpus_checksum, "collection": collection,
            "pipeline": pipeline, "scene_collection": scene_name, "scene_inventory_hash": digest(scenes),
            "source_inventory_hash": digest(list(source.values())), "scope": "full", "passages": list(source.values())}


def verify_live(inventory):
    actual = live_inventory(inventory["pipeline"])
    for key in ("corpus", "corpus_checksum", "collection", "scene_collection", "source_inventory_hash", "scene_inventory_hash"):
        if actual[key] != inventory[key]:
            raise ValueError("frozen build inventory changed: " + key)
    sources = source_inventory(actual["passages"])
    for row in inventory["passages"]:
        if row["id"] not in sources or digest(row) != digest(sources[row["id"]]):
            raise ValueError("sample source differs from frozen live inventory")
    return actual
