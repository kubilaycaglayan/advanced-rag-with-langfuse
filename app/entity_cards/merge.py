"""Exact qualified merging and fixed-topic views, with no model adjudication."""
from __future__ import annotations

from collections import defaultdict
from copy import deepcopy

from app.entity_cards.contract import TOPICS, stable_id

# Deliberate taxonomy configuration. Unconfigured predicates/properties go to Other.
PROPERTY_TOPICS = {"age": "Identity", "birth_date": "Identity", "nationality": "Identity",
                   "name": "Identity", "given_name": "Identity", "surname": "Identity", "adopted_alias": "Identity", "nickname": "Identity", "handle": "Identity", "language": "Skills", "ability": "Skills", "skill": "Skills",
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
    if claim["predicate"] == "colleague_of"  and "Relationships" in allowed:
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


def merge_windows(windows, corrections=None):
    """Merge code-resolved identities and exactly equivalent qualified assertions."""
    from app.entity_cards.identity import resolve_id
    corrections = corrections or {}
    entities, references, evidence, claims = {}, {}, {}, {}
    invalid, rejected, redirects = [], [], dict(corrections)
    for window in windows:
        invalid.extend(window['invalid'])
        for ref in window['references']:
            target = resolve_id(ref['id'], corrections)
            references[ref['id']] = ref | {'entity': target if target != ref['id'] else None}
        for entity in window['entities']:
            eid = resolve_id(entity['id'], corrections)
            if eid in entities and entities[eid]['class'] != entity['class']:
                raise ValueError('identity correction joins different classes')
            stored = entities.setdefault(eid, deepcopy(entity) | {'id': eid})
            stored['mention_evidence'] = sorted(set(stored['mention_evidence'] + entity['mention_evidence']))
            if entity.get('identity_match'):
                stored.setdefault('identity_matches', []).append(entity['identity_match'] | {'window_id': window['window_id']})
        for item in window['evidence']:
            stored = evidence.setdefault(item['id'], deepcopy(item))
            stored['extraction_windows'] = sorted(set(stored['extraction_windows'] + item['extraction_windows']))
        for original in window['claims']:
            claim = deepcopy(original)
            old_claim_id = stable_id('claim', claim_key(claim))
            old_relation = stable_id('relationship', {k: claim[k] for k in ('subject', 'predicate', 'object')})
            for field in ('subject', 'object'):
                claim[field] = resolve_id(claim[field], corrections)
            for field in ('asserted_by', 'apparent_author', 'established_author'):
                claim['attribution'][field] = resolve_id(claim['attribution'][field], corrections)
            if type(claim['value']) is float and claim['value'].is_integer():
                claim['value'] = int(claim['value'])
            if claim['unit'] in ('%', 'percentage'):
                claim['unit'] = 'percent'
            cid = stable_id('claim', claim_key(claim))
            claim['id'] = cid
            if old_claim_id != cid:
                redirects[old_claim_id] = cid
            claim['previous_relationships'] = [old_relation]
            if not claim['accepted']:
                rejected.append(claim)
                continue
            if cid in claims:
                for field in ('support', 'extraction_context', 'context_passage_ids', 'previous_relationships'):
                    claims[cid][field] = sorted(set(claims[cid][field] + claim[field]))
                claims[cid]['provenance'].extend(claim['provenance'])
            else:
                claims[cid] = claim
    relationships, names = {}, []
    branches = defaultdict(lambda: defaultdict(lambda: {'claims': [], 'relationships': [], 'names': []}))
    name_properties = {'given_name': 'given_name', 'surname': 'surname', 'adopted_alias': 'alias', 'nickname': 'nickname', 'handle': 'handle'}
    for cid, claim in claims.items():
        claim['qualification'] = qualification(claim, entities)
        subject, target = claim['subject'], claim['object']
        positive = (claim['support_assessment']['status'] == 'supported' and not claim['negated']
                    and claim['modality'] == 'asserted')
        entails = claim['kind'] == 'relationship' and subject in entities and target in entities and positive
        if claim['predicate'] == 'shareholder_of':
            entails = entails and ((claim['property'] == 'ownership_share' and type(claim['value']) in (int, float) and claim['value'] > 0)
                                    or (claim['property'] == 'role' and claim['value'] == 'shareholder'))
        if claim['predicate'] in ('authored', 'sent'):
            entails = entails and claim['attribution']['established_author'] == subject
        rid = None
        if entails:
            rid = stable_id('relationship', {k: claim[k] for k in ('subject', 'predicate', 'object')})
            relation = relationships.setdefault(rid, {'id': rid, 'subject': subject, 'predicate': claim['predicate'], 'object': target, 'claims': []})
            relation['claims'].append(cid)
            for previous in claim['previous_relationships']:
                if previous != rid:
                    redirects[previous] = rid
        claim['relationship_id'] = rid
        for eid in set((subject, target)) & entities.keys():
            for topic in topics_for(claim, entities[eid]['class']):
                branches[eid][topic]['relationships' if rid else 'claims'].append(rid or cid)
        if claim['kind'] == 'property' and claim['property'] in name_properties and subject in entities and isinstance(claim['value'], str):
            usage = name_properties[claim['property']]
            eligible = (positive and claim['attribution']['mode'] == 'narration'
                        and claim['attribution']['forgery'] == 'not_applicable')
            names.append({'id': stable_id('name', cid), 'reference': subject, 'text': claim['value'], 'usage': usage,
                          'claim_id': cid, 'support': claim['support'], 'eligible_for_resolution': eligible})
    for relation in relationships.values():
        children = [claims[cid] for cid in relation['claims']]
        relation['qualification'] = '; '.join(dict.fromkeys(c['qualification'] for c in children))
        relation['allegation_only'] = all(c['attribution']['mode'] == 'allegation' for c in children)
        relation['label'] = relation['predicate'].replace('_', ' ')
    views = {eid: {'entity_id': eid, 'topics': [dict(name=topic, **{key: sorted(set(value)) for key, value in branches[eid][topic].items()})
              for topic in TOPICS[entity['class']] if topic in branches[eid]]} for eid, entity in entities.items()}
    return {'entities': list(entities.values()), 'references': list(references.values()), 'names': names,
            'claims': list(claims.values()), 'relationships': list(relationships.values()), 'evidence': list(evidence.values()),
            'views': views, 'rejected': rejected, 'invalid': invalid, 'redirects': redirects}
