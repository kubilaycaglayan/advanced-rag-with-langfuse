"""Exact qualified merging and fixed-topic views, with no model adjudication."""
from __future__ import annotations

from collections import defaultdict
from copy import deepcopy

from app.entity_cards.contract import TOPICS, stable_id

# Deliberate taxonomy configuration. Unconfigured predicates/properties go to Other.
PROPERTY_TOPICS = {"age": "Identity", "birth_date": "Identity", "nationality": "Identity",
                   "name": "Identity", "adopted_alias": "Identity", "nickname": "Identity", "handle": "Identity", "language": "Skills", "ability": "Skills", "skill": "Skills",
                   "professional_role": "Work"}
RELATION_TOPICS = {
    "employment": {"person": "Work", "organization": "People"},
    "shareholder_of": {"person": "Work", "organization": "Ownership"},
    "board_member_of": {"person": "Work", "organization": "People"},
    "colleague_of": {"person": "Work"},
    "spouse_of": {"person": "Relationships"}, "family_of": {"person": "Relationships"},
    "friend_of": {"person": "Relationships"}, "affiliated_with": {"person": "Relationships", "organization": "People"},
    "lives_at": {"person": "Places", "place": "People"},
    "located_at": {"organization": "Locations", "object": "Locations", "place": "Organizations"},
    "owns": {"person": "Possessions", "object": "Ownership", "organization": "Ownership", "publication": "Ownership"},
    "participated_in": {"person": "Events", "organization": "Events", "event": "Participants"},
    "published_by": {"organization": "Publications", "publication": "Publications"},
    "impersonates": {"person": "Identity"}, "authored": {"person": "Work", "publication": "People"},
    "apparent_sender_of": {"person": "Identity"},
}


def topics_for(claim, entity_class):
    allowed = TOPICS[entity_class]
    if claim["kind"] == "property":
        topic = PROPERTY_TOPICS.get(claim["property"], "Other")
    else:
        topic = RELATION_TOPICS.get(claim["predicate"], {}).get(entity_class, "Other")
    result = [topic if topic in allowed else "Other"]
    # Additional placement is limited to configured meaningful relationship topics.
    if claim["predicate"] == "colleague_of" and "Relationships" in claim["topics"] and "Relationships" in allowed:
        result.append("Relationships")
    return list(dict.fromkeys(result))


def qualification(claim, entities):
    attr = claim["attribution"]
    party = attr["asserted_by"]
    name = entities.get(party, {}).get("label", "Unattributed")
    mode = attr["mode"]
    if mode == "allegation":
        prefix = f"{name} alleges"
    elif mode in {"dialogue", "belief", "document"}:
        prefix = f"{name} — {mode}"
    elif mode == "unknown":
        prefix = f"{name} — unknown presentation" if party else "Unknown attribution"
    else:
        prefix = f"Narrative assertion ({name})" if party else "Narrative assertion"
    suffix = []
    if claim["negated"]:
        suffix.append("negated")
    if claim["modality"] != "asserted":
        suffix.append(claim["modality"])
    if claim["support_assessment"]["status"] != "supported":
        suffix.append("extraction support " + claim["support_assessment"]["status"])
    if attr["forgery"] not in {"not_applicable", "unknown"}:
        suffix.append(attr["forgery"] + " forgery")
    if attr["apparent_author"] or attr["established_author"] or attr["forgery"] != "not_applicable":
        apparent = entities.get(attr["apparent_author"], {}).get("label", "unknown")
        established = entities.get(attr["established_author"], {}).get("label", "unknown")
        suffix.append(f"apparent author: {apparent}; established author: {established}")
    return prefix + (" · " + " · ".join(suffix) if suffix else "")


def claim_key(claim):
    # No text similarity, no value/unit/time/attribution loss, no evidence in semantic identity.
    return {key: claim[key] for key in ("kind", "subject", "predicate", "object", "property", "value", "unit",
                                        "time", "modality", "negated", "attribution")} | {
        "support_status": claim["support_assessment"]["status"]}


def merge_windows(windows, resolutions=None):
    """Only source anchors or explicit reviewed redirects unify entities across windows.

    resolutions maps source-anchored entity IDs to a canonical ID. Never map by name/frequency.
    A later correction rebuilds views and records old claim/relationship redirects, retaining evidence.
    """
    resolutions = dict(resolutions or {})

    def resolve(key):
        seen = set()
        while key in resolutions:
            if key in seen:
                raise ValueError("cyclic identity correction")
            seen.add(key)
            key = resolutions[key]
        return key

    entities, evidence, references, names, claims, rejected, invalid = {}, {}, {}, [], {}, [], []
    redirects = {}
    for window in windows:
        for entity in window["entities"]:
            eid = resolve(entity["id"])
            if eid in entities and entities[eid]["class"] != entity["class"]:
                raise ValueError("identity correction joins different entity classes")
            if eid not in entities:
                entities[eid] = deepcopy(entity) | {"id": eid, "source_entity_ids": []}
            entities[eid]["source_entity_ids"] = sorted(set(entities[eid]["source_entity_ids"] + [entity["id"]]))
            entities[eid]["mention_evidence"] = sorted(set(entities[eid]["mention_evidence"] + entity["mention_evidence"]))
        for row in window["evidence"]:
            if row["id"] in evidence:
                evidence[row["id"]]["extraction_windows"] = sorted(set(evidence[row["id"]]["extraction_windows"] + row["extraction_windows"]))
            else:
                evidence[row["id"]] = deepcopy(row)
        references.update({r["id"]: r | {"entity": resolve(r["entity"])} for r in window["references"]})
        local_claim_ids = {}
        invalid += window["invalid"]
        for original in window["claims"]:
            claim = deepcopy(original)
            if type(claim["value"]) is float and claim["value"].is_integer():
                claim["value"] = int(claim["value"])
            if claim["unit"] in {"%", "percentage", "percent"}:
                claim["unit"] = "percent"
            old_id = stable_id("claim", claim_key(claim))
            claim["subject"], claim["object"] = resolve(claim["subject"]), resolve(claim["object"])
            for key in ("asserted_by", "apparent_author", "established_author"):
                claim["attribution"][key] = resolve(claim["attribution"][key])
            cid = stable_id("claim", claim_key(claim))
            original_relation = stable_id("relationship", {"subject": original["subject"], "predicate": original["predicate"], "object": original["object"]})
            claim["original_relationship_ids"] = [original_relation] if claim["kind"] == "relationship" else []
            claim["id"] = cid
            local_claim_ids[original["id"]] = cid
            if old_id != cid:
                redirects[old_id] = cid
            if not claim["accepted"]:
                rejected.append(claim)
                continue
            if cid in claims:
                previous = claims[cid]
                for key in ("support", "extraction_context", "context_passage_ids", "topics", "original_relationship_ids"):
                    previous[key] = sorted(set(previous[key] + claim[key]))
                previous["provenance"] += claim["provenance"]
            else:
                claims[cid] = claim
        for name in window["names"]:
            linked = claims.get(local_claim_ids.get(name["claim_id"]))
            ordinary = name["usage"] in {"full_name", "given_name", "surname"}
            eligible = ordinary or bool(linked and linked["attribution"]["mode"] == "narration"
                         and linked["support_assessment"]["status"] == "supported"
                         and not linked["negated"] and linked["modality"] == "asserted"
                         and linked["attribution"]["forgery"] == "not_applicable")
            eligible = eligible and name["validation"] == "source_valid"
            names.append(name | {"reference": resolve(name["reference"]),
                                 "claim_id": local_claim_ids.get(name["claim_id"]), "eligible_for_resolution": eligible})
    relationships = {}
    branches = defaultdict(lambda: defaultdict(lambda: {"claims": [], "relationships": [], "names": []}))
    for cid, claim in claims.items():
        claim["qualification"] = qualification(claim, entities)
        subject, target = claim["subject"], claim["object"]
        # Uncertain/negative assertions remain directly visible; they do not establish positive parents.
        entails = (claim["kind"] == "relationship" and subject in entities and target in entities
                   and not claim["negated"] and claim["modality"] == "asserted"
                   and claim["support_assessment"]["status"] == "supported")
        if claim["predicate"] == "shareholder_of":
            entails = entails and ((claim["property"] == "ownership_share" and type(claim["value"]) in (int, float)
                                    and claim["value"] > 0) or
                                   (claim["property"] == "role" and claim["value"] == "shareholder"))
        if claim["predicate"] in {"authored", "sent"}:
            entails = entails and claim["attribution"]["established_author"] == subject
        rid = None
        if entails:
            rid = stable_id("relationship", {"subject": subject, "predicate": claim["predicate"], "object": target})
            relation = relationships.setdefault(rid, {"id": rid, "subject": subject, "predicate": claim["predicate"],
                                                       "object": target, "claims": []})
            relation["claims"].append(cid)
            for old_relation_id in claim["original_relationship_ids"]:
                if old_relation_id != rid:
                    redirects[old_relation_id] = rid
        claim["relationship_id"] = rid
        for eid in dict.fromkeys([subject, target] if target else [subject]):
            if eid not in entities:
                continue
            for topic in topics_for(claim, entities[eid]["class"]):
                branch = branches[eid][topic]
                if rid:
                    branch["relationships"].append(rid)
                else:
                    branch["claims"].append(cid)
    for relation in relationships.values():
        children = [claims[cid] for cid in relation["claims"]]
        relation["qualifications"] = list(dict.fromkeys(c["qualification"] for c in children))
        relation["allegation_only"] = all(c["attribution"]["mode"] == "allegation" for c in children)
        relation["label"] = relation["predicate"].replace("_", " ")
        # Labels always visible on parent, not just expanded children.
        relation["qualification"] = "; ".join(relation["qualifications"])
    merged_names = {}
    for name in names:
        nid = stable_id("name", {k: name[k] for k in ("reference", "text", "usage", "claim_id")})
        if nid not in merged_names:
            merged_names[nid] = name | {"id": nid}
        else:
            merged_names[nid]["support"] = sorted(set(merged_names[nid]["support"] + name["support"]))
        if name["reference"] in entities:
            entity = entities[name["reference"]]
            topic = "Identity" if "Identity" in TOPICS[entity["class"]] else "Other"
            branches[name["reference"]][topic]["names"].append(nid)
    names = list(merged_names.values())
    views = {}
    for eid, entity in entities.items():
        topics = []
        for topic in TOPICS[entity["class"]]:
            if topic in branches[eid]:
                branch = branches[eid][topic]
                topics.append({"name": topic, "claims": sorted(set(branch["claims"])),
                               "relationships": sorted(set(branch["relationships"])), "names": sorted(set(branch["names"]))})
        views[eid] = {"entity_id": eid, "topics": topics}
    return {"entities": list(entities.values()), "references": list(references.values()), "names": names,
            "claims": list(claims.values()), "relationships": list(relationships.values()),
            "evidence": list(evidence.values()), "views": views, "rejected": rejected, "invalid": invalid,
            "redirects": {**resolutions, **redirects}}
