"""Read existing passage text only. Never build passages, scenes or embeddings."""
from app.entity_cards.validation import source_inventory


def live_inventory(pipeline='v2.19'):
    from app.pipelines.resolver import resolve
    from app.indexing.scenes import passages_in_order
    from app.indexing.passages import index_identity
    from app.indexing.manifests import get_ready_manifest
    from app.retrieval.search import qdrant_client
    run = resolve(pipeline)
    collection, fingerprint, _, _ = index_identity(run.config)
    ready = get_ready_manifest(collection, fingerprint)
    qdrant = qdrant_client()
    if ready is None or not qdrant.collection_exists(collection):
        raise ValueError('requires an existing ready passage collection')
    sources = source_inventory(passages_in_order(qdrant, collection))
    if len(sources) != ready['expected_point_count'] or len(sources) != ready['actual_point_count']:
        raise ValueError('passage count changed')
    return {'corpus': run.corpus_id, 'corpus_checksum': run.corpus_checksum, 'collection': collection,
            'pipeline': pipeline, 'passages': list(sources.values())}
