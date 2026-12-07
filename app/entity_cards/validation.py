"""Deterministic structure and source integrity, NOT semantic verification."""
from __future__ import annotations

from jsonschema import Draft202012Validator
import math
import json

from app.entity_cards.contract import SCHEMA_VERSION, digest, schema, stable_id


class IncompleteWindow(ValueError):
    pass


def parse_response(text):
    def unique(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise IncompleteWindow("duplicate JSON object key: " + key)
            result[key] = value
        return result
    def reject_constant(value):
        raise IncompleteWindow("non-finite JSON number: " + value)
    return json.loads(text, object_pairs_hook=unique, parse_constant=reject_constant)


def source_inventory(passages):
    """Freeze source text and existing boundary metadata without changing passage indexes."""
    result = {}
    for passage in passages:
        row = dict(passage.payload) | {"id": str(passage.id)} if hasattr(passage, "payload") else dict(passage)
        text = row["text"]
        if not isinstance(text, str) or not text:
            raise ValueError("empty source text")
        row["id"] = str(row["id"])
        row["text_checksum"] = digest(text)
        # Existing immutable IDs are retained; text checksums detect mutable payloads.
        row["source_id"] = row.get("source_id") or stable_id("source", {"id": row["id"], "text": text})
        if not row["id"] or not isinstance(row["source_id"], str) or not row["source_id"]:
            raise ValueError("nonempty string source and passage IDs required")
        if row["id"] in result:
            raise ValueError("duplicate passage ID")
        result[row["id"]] = row
    return result


def validate_span(span, sources):
    row = sources.get(span["passage_id"])
    if row is None:
        return "unknown passage_id"
    if span["source_id"] != row["source_id"]:
        return "source_id mismatch"
    start, end = span["start"], span["end"]
    if not 0 <= start < end <= len(row["text"]):
        return "offset out of range"
    if row["text"][start:end] != span["quote"]:
        return "quotation mismatch"
    return None


def validate_window(payload, sources, window_id):
    errors = sorted(Draft202012Validator(schema()).iter_errors(payload), key=lambda error: str(error.path))
    if errors:
        raise IncompleteWindow("schema: " + "; ".join(f"{list(e.path)}: {e.message}" for e in errors[:10]))
    if payload["schema_version"] != SCHEMA_VERSION or not payload["complete"]:
        raise IncompleteWindow("extraction marked incomplete")
    for key in ("entities", "references", "claims"):
        ids = [row["id"] for row in payload[key]]
        if len(ids) != len(set(ids)):
            raise IncompleteWindow(f"duplicate local IDs in {key}")
    entities = {row["id"]: row for row in payload["entities"]}
    references = {row["id"]: row for row in payload["references"]}
    for ref in references.values():
        if ref["entity"] is not None and ref["entity"] not in entities:
            raise IncompleteWindow("dangling entity reference")
        if ref["entity"] is None and ref["reason"] is None:
            raise IncompleteWindow("unresolved reference requires reason")
    for claim in payload["claims"]:
        if type(claim["value"]) in (int, float) and not math.isfinite(claim["value"]):
            raise IncompleteWindow("claim value must be finite")
        attr = claim["attribution"]
        used = [claim["subject"], claim["object"], attr["asserted_by"], attr["apparent_author"], attr["established_author"]]
        if any(ref is not None and ref not in references for ref in used):
            raise IncompleteWindow("dangling claim reference")
        if (claim["kind"] == "property") != (claim["object"] is None):
            raise IncompleteWindow("properties require null object; relationships require reference object")
        if any(member not in sources for member in claim["context_passage_ids"]):
            raise IncompleteWindow("unknown context passage ID")
    claim_map = {c["id"]: c for c in payload["claims"]}
    for name in payload["names"]:
        if name["reference"] not in references:
            raise IncompleteWindow("dangling name reference")
        linked = claim_map.get(name["claim_id"])
        if name["claim_id"] is not None and linked is None:
            raise IncompleteWindow("dangling name claim")
        if name["usage"] in {"alias", "nickname", "handle"}:
            expected = {"alias": "adopted_alias", "nickname": "nickname", "handle": "handle"}[name["usage"]]
            if linked is None or linked["kind"] != "property" or linked["property"] != expected or linked["value"] != name["text"] or linked["subject"] != name["reference"]:
                raise IncompleteWindow("adopted name requires a matching qualified property claim")

    invalid = []
    evidence = {}

    def spans(items, owner):
        accepted = []
        for span in items:
            error = validate_span(span, sources)
            if error:
                invalid.append({"window_id": window_id, "owner": owner, "span": span, "error": error})
                continue
            eid = stable_id("evidence", span)
            evidence[eid] = {"id": eid, **span, "validation": "source_valid", "manual_review": "unreviewed", "extraction_windows": [window_id]}
            accepted.append(eid)
        return sorted(set(accepted))

    entity_map = {}
    accepted_entities = []
    for local, entity in entities.items():
        ids = spans(entity["mentions"], local)
        if not ids:
            continue
        # Source anchor, not label: display renames cannot break identity.
        anchor = min((evidence[eid]["source_id"], evidence[eid]["start"], evidence[eid]["end"]) for eid in ids)
        entity_id = stable_id("entity", {"anchor": anchor, "class": entity["class"]})
        entity_map[local] = entity_id
        accepted_entities.append({"id": entity_id, "label": entity["label"], "class": entity["class"], "mention_evidence": ids})
    accepted_refs = []
    ref_map = {}
    for local, ref in references.items():
        rid = stable_id("reference", {"window": window_id, "local": local})
        entity_id = entity_map.get(ref["entity"])
        ref_map[local] = entity_id or rid
        accepted_refs.append({**ref, "id": rid, "entity": entity_id,
                              "reason": ref["reason"] if entity_id else ref["reason"] or "entity mention failed source validation"})
    claims = []
    for claim in payload["claims"]:
        prior_invalid = len(invalid)
        support = spans(claim["support"], claim["id"])
        all_support_valid = len(invalid) == prior_invalid
        attribution = {key: ref_map.get(value, value) if key in {"asserted_by", "apparent_author", "established_author"} else value
                       for key, value in claim["attribution"].items()}
        claims.append({**claim, "subject": ref_map[claim["subject"]],
                       "object": ref_map.get(claim["object"]), "attribution": attribution,
                       "support": support, "validation": "source_valid" if support and all_support_valid else "partially_invalid" if support else "unverified",
                       "accepted": bool(support) and all_support_valid and claim["support_assessment"]["status"] != "unsupported",
                       "manual_review": "unreviewed", "extraction_context": list(sources),
                       "provenance": [{"window_id": window_id, "local_claim_id": claim["id"]}]})
    names = []
    for name in payload["names"]:
        prior_invalid = len(invalid)
        support = spans(name["support"], "name:" + name["reference"])
        if support:
            names.append({**name, "reference": ref_map[name["reference"]], "support": support,
                          "validation": "source_valid" if len(invalid) == prior_invalid else "partially_invalid"})
    return {"window_id": window_id, "entities": accepted_entities, "references": accepted_refs, "names": names,
            "claims": claims, "evidence": list(evidence.values()), "invalid": invalid, "context": list(sources)}
