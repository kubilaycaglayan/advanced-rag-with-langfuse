"""One loader and persisted provenance contract for tools, prechecks and UI."""
from __future__ import annotations

from functools import lru_cache
from copy import deepcopy

from app.entity_cards.artifacts import load_artifact
from app.index_observability import run_access as _run_access
from app.index_observability import access_parent as _access_parent
from app.index_observability import current as _current_index_context
from app.index_observability import record_access as _record_access
import time


def claim_text(claim, entities):
    def label(key):
        return entities.get(key, {}).get("label", "Unresolved referent")
    subject = label(claim["subject"])
    target = " " + label(claim["object"]) if claim["object"] else ""
    value = f"{claim['property'].replace('_', ' ')}: {claim['value']}" if claim["value"] is not None else claim["property"].replace("_", " ")
    unit = " " + claim["unit"] if claim["unit"] else ""
    when = " · time: " + claim["time"]["text"] + " (" + claim["time"]["certainty"] + ")" if claim["time"] else ""
    return f"{claim['qualification']} — {subject} {claim['predicate'].replace('_', ' ')}{target}; {value}{unit}{when}"


def project(manifest, data):
    entities = {e["id"]: e for e in data["entities"]}
    evidence = {e["id"]: e for e in data["evidence"]}
    claims = {c["id"]: c | {"text": claim_text(c, entities)} for c in data["claims"]}
    names = {}
    for eid, entity in entities.items():
        names.setdefault(entity["label"].casefold(), set()).add(eid)
    for name in data["names"]:
        if name["reference"] in entities and name["eligible_for_resolution"]:
            names.setdefault(name["text"].casefold(), set()).add(name["reference"])
    owned_claims = {}
    for claim in claims.values():
        for eid in set((claim["subject"], claim["object"])):
            owned_claims.setdefault(eid, []).append(claim)
    names_by_entity, aliases_by_entity, search_by_entity = {}, {}, {}
    for name in data["names"]:
        names_by_entity.setdefault(name["reference"], []).append(name)
        if name["usage"] in {"alias", "nickname", "handle"} and name["eligible_for_resolution"]:
            aliases_by_entity.setdefault(name["reference"], set()).add(name["text"])
    for name, ids in names.items():
        for eid in ids:
            search_by_entity.setdefault(eid, []).append(name)
    cards = []
    for eid, entity in entities.items():
        owned = owned_claims.get(eid, [])
        members = list(dict.fromkeys(evidence[s]["passage_id"] for claim in owned for s in claim["support"]))
        cards.append({"key": eid, "name": entity["label"], "text": entity["label"], "types": [entity["class"]],
                      "mentions": len(entity["mention_evidence"]), "members": members,
                      "claim_ids": [c["id"] for c in owned], "facts": [c["text"] for c in owned],
                      "aliases": sorted(aliases_by_entity.get(eid, [])),
                      "search_names": sorted(search_by_entity.get(eid, []))})
    edges = []
    for relation in data["relationships"]:
        members = list(dict.fromkeys(evidence[s]["passage_id"] for cid in relation["claims"] for s in claims[cid]["support"]))
        edges.append({"from": relation["subject"], "to": relation["object"], "relation": relation["label"],
                      "count": len(relation["claims"]), "text": relation["qualification"] + " — " + relation["label"],
                      "members": members, "names": [entities[relation["subject"]]["label"]], "types": [],
                      "relationship_id": relation["id"], "claim_ids": relation["claims"]})
    return {"format": "entity-claims-v2", "manifest": manifest, "data": data, "cards": cards, "edges": edges,
            "claims": claims, "evidence": evidence, "entities": entities,
            "cards_by_id": {c["key"]: c for c in cards}, "names_by_entity": names_by_entity,
            "relationships_by_id": {r["id"]: r for r in data["relationships"]}, "names_index": {k: sorted(v) for k, v in names.items()},
            "alias": {}, "mentions": {card["key"]: card["mentions"] for card in cards}}


@lru_cache(maxsize=8)
def _projection(artifact_id, path, manifest_checksum):
    from app.entity_cards.artifacts import _read_outputs
    import json
    from pathlib import Path
    manifest = json.loads((Path(path) / "manifest.json").read_text())
    manifest.update({"path": path, "manifest_checksum": manifest_checksum})
    return project(manifest, _read_outputs(path, manifest_checksum))


def _selected_cards(collection, config):
    if config.entity_index:
        manifest, data = load_artifact(config.entity_index, collection=collection)
        if config.entity_index_checksum and manifest["manifest_checksum"] != config.entity_index_checksum:
            raise ValueError("selected entity manifest changed since run resolution")
        return _projection(config.entity_index, manifest["path"], manifest["manifest_checksum"])
    from app.indexing.entities import entity_cards_path
    from app.retrieval.search import entity_cards
    path = entity_cards_path(collection, config)
    return entity_cards(str(path)) if path.exists() else None


def selected_cards(collection, config):
    """Load the selected artifact and record its identity and evidence mappings."""
    artifact_id = config.entity_index or "local_entity_cards"
    checksum = config.entity_index_checksum
    if not config.entity_index:
        from app.indexing.entities import entity_cards_path
        artifact_id = str(entity_cards_path(collection, config))
    cache_status = ["memory_miss"]
    def load():
        if config.entity_index:
            cache = _projection
        else:
            from app.retrieval.search import entity_cards
            cache = entity_cards
        before = cache.cache_info()
        data = _selected_cards(collection, config)
        after = cache.cache_info()
        cache_status[0] = "memory_hit" if after.hits > before.hits else "memory_miss"
        if data:
            manifest = data.get("manifest") or {}
            identity = manifest.get("artifact_id") or artifact_id
            digest = manifest.get("manifest_checksum") or checksum
            return data, identity, digest
        return data, artifact_id, checksum
    result = _run_access(index_id=f"entity_cards:{artifact_id}@{checksum or 'local'}",
                         access_method="entity_card_artifact_read", access_kind="artifact_read",
                         operation=load,
                         cache_status=lambda: cache_status[0],
                         result_status=lambda value: "success" if value and value[0] is not None else "empty")
    return result[0] if result else None


def record_entity_lookup(*, index_ids, provenance, started, status="success"):
    """Record only the entity or claims selected from an already-loaded artifact."""
    context = _current_index_context()
    if context is None:
        return None
    recorder_started = time.perf_counter()
    source = next((event for event in reversed(context.events)
                   if event.get("access_method") in {
                       "entity_card_artifact_read", "entity_fact_source_artifact_read"}), None)
    passage_ids = list(dict.fromkeys(
        str(pid) for passages in provenance.values() for pid in passages))
    event = _record_access(
        index_id=(source.get("index_id") if source else "entity_cards:unknown"),
        access_method="entity_card_lookup", access_kind="in_memory_lookup",
        returned_index_ids=list(dict.fromkeys(str(value) for value in index_ids)),
        returned_passage_ids=passage_ids, provenance=provenance,
        cache_status="memory_hit", status=status, started=started, ended=time.perf_counter(),
        parent_access_id=source.get("access_id") if source else None)
    context.metrics_collection_ms += (time.perf_counter() - recorder_started) * 1000.0
    return event


def resolve_name(data, name):
    if name in data["entities"]:
        return name
    candidates = data["names_index"].get(str(name).strip().casefold(), [])
    return candidates[0] if len(candidates) == 1 else None


def claim_payload(data, claim):
    support = [data["evidence"][eid] for eid in claim["support"]]
    return {**claim, "evidence": support,
            "support_passage_ids": list(dict.fromkeys(e["passage_id"] for e in support)),
            "context_passage_ids": claim["context_passage_ids"], "extraction_context_ids": claim["extraction_context"],
            "note": "source_valid verifies source integrity only; semantic support is extraction-assessed; manual review is unreviewed unless recorded"}


def card_payload(data, key):
    card = data["cards_by_id"][key]
    claims = [claim_payload(data, data["claims"][cid]) for cid in card["claim_ids"]]
    relationship_ids = {rid for topic in data["data"]["views"][key]["topics"] for rid in topic["relationships"]}
    relationships = [deepcopy(data["relationships_by_id"][rid]) for rid in sorted(relationship_ids)]
    return {**card, "entity_id": key, "artifact_id": data["manifest"]["artifact_id"],
            "manifest_checksum": data["manifest"]["manifest_checksum"],
            "claims": claims, "name_records": [deepcopy(n) for n in data["names_by_entity"].get(key, [])], "topics": data["data"]["views"][key]["topics"], "relationships": relationships}


def tool_card(state, args, data):
    lookup_started = time.perf_counter()
    key = resolve_name(data, str(args.get("name") or "").strip())
    if key is None:
        choices = data["names_index"].get(str(args.get("name") or "").casefold(), [])
        record_entity_lookup(index_ids=choices, provenance={}, started=lookup_started,
                             status="empty")
        return {"error": "entity name missing or ambiguous; use an exact unambiguous name or entity ID",
                "choices": choices}
    payload = card_payload(data, key)
    # Rank structured claims without discarding qualifications or direct provenance.
    from app.retrieval.search import keywords
    words = set(keywords(str(args.get("about") or state.question)))
    payload["claims"].sort(key=lambda c: -len(words & set(keywords(c["text"]))))
    payload["claim_count"] = len(payload["claims"])
    payload["claims"] = payload["claims"][:8]
    shown = {c["id"] for c in payload["claims"]}
    payload["relationships"] = [r | {"claims": [cid for cid in r["claims"] if cid in shown]}
                                 for r in payload["relationships"] if shown.intersection(r["claims"])]
    relations = {r["id"] for r in payload["relationships"]}
    payload["topics"] = [t | {"claims": [cid for cid in t["claims"] if cid in shown],
                              "relationships": [rid for rid in t["relationships"] if rid in relations]} for t in payload["topics"]]
    payload["topics"] = [t for t in payload["topics"] if t["claims"] or t["relationships"] or t["names"]]
    claim_provenance = {str(claim["id"]): list(claim["support_passage_ids"])
                        for claim in payload["claims"]}
    selected_index_ids = [key, *(claim["id"] for claim in payload["claims"]),
                          *(relationship.get("relationship_id") or relationship.get("id")
                            for relationship in payload["relationships"])]
    record_entity_lookup(index_ids=selected_index_ids, provenance=claim_provenance,
                         started=lookup_started)
    remember_support(state, payload["claims"], data)
    # The answering model needs selected claims, not a duplicate dump of the entire card.
    for field in ("facts", "claim_ids", "members", "name_records", "search_names"):
        payload.pop(field, None)
    return payload


def remember_support(state, claims, data):
    from app.retrieval.passages import passage_access
    members = list(dict.fromkeys(pid for claim in claims for pid in claim["support_passage_ids"]))
    # Actual supporting passages first; context is available explicitly through read_passage.
    def read_support(rows):
        by_id = {str(row["id"]): row for row in rows}
        return [{**by_id[pid], "id": str(pid)} for pid in members if pid in by_id]
    context = _current_index_context()
    parent_id = next((event["access_id"] for event in reversed(context.events)
                      if event.get("access_method") == "entity_card_lookup"), None) if context else None
    with _access_parent(parent_id):
        rows = passage_access(state.collection, read_support, access_kind="entity_support_read")
    state.remember(rows)


def tool_connections(state, args, data):
    lookup_started = time.perf_counter()
    first = resolve_name(data, str(args.get("person_a") or ""))
    second = resolve_name(data, str(args.get("person_b") or ""))
    if first is None or second is None:
        record_entity_lookup(index_ids=[value for value in (first, second) if value],
                             provenance={}, started=lookup_started, status="empty")
        return {"error": "missing or ambiguous entity reference"}
    claims = [claim_payload(data, c) for c in data["claims"].values() if {c["subject"], c["object"]} == {first, second}]
    claim_provenance = {str(claim["id"]): list(claim["support_passage_ids"]) for claim in claims}
    record_entity_lookup(index_ids=[first, second, *(claim["id"] for claim in claims)],
                         provenance=claim_provenance, started=lookup_started,
                         status="success" if claims else "empty")
    remember_support(state, claims, data)
    return {"person_a": data["entities"][first]["label"], "person_b": data["entities"][second]["label"],
            "artifact_id": data["manifest"]["artifact_id"], "manifest_checksum": data["manifest"]["manifest_checksum"],
            "claims": claims, "facts": [{"fact": c["text"], "claim_id": c["id"],
                "passage_ids": [pid[:8] for pid in c["support_passage_ids"]]} for c in claims], "edges": []}
