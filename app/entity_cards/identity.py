"""Small identity candidate list for the SAME extraction call; no resolver model."""
import re


def candidates(sources, accepted_windows, limit=12):
    """Names nominate candidates, never merge them. Include prior identity context."""
    text = '\n'.join(row['text'] for row in sources.values()).casefold()
    entities, evidence, details = {}, {}, {}
    for window in accepted_windows:
        for entity in window['entities']:
            stored = entities.setdefault(entity['id'], dict(entity))
            stored['mention_evidence'] = sorted(set(stored['mention_evidence'] + entity['mention_evidence']))
        evidence.update({e['id']: e for e in window['evidence']})
        for claim in window['claims']:
            if (claim['accepted'] and claim['support_assessment']['status'] == 'supported' and claim['attribution']['mode'] == 'narration'
                    and not claim['negated'] and claim['modality'] == 'asserted'):
                detail = f"{claim['property']}: {claim['value']}" + (f" ({claim['time']['text']})" if claim['time'] else '')
                if len(detail) <= 240:
                    details.setdefault(claim['subject'], []).append(detail)
    matches = []
    for eid, entity in entities.items():
        words = [w for w in re.findall(r'\w+', entity['label'].casefold()) if len(w) >= 4]
        if words and any(re.search(rf'\b{re.escape(word)}\b', text) for word in words):
            context = [evidence[i]['quote'] for i in entity['mention_evidence'] if i in evidence and len(evidence[i]['quote']) <= 480][:2]
            if not details.get(eid) and all(q.casefold().strip() == entity['label'].casefold() for q in context):
                continue
            matches.append({'entity_id': eid, 'name': entity['label'], 'type': entity['class'],
                            'context': context, 'details': details.get(eid, [])[:4]})
    return {f'k{i+1}': row for i, row in enumerate(sorted(matches, key=lambda e: e['entity_id'])[:limit])}


def resolve_id(key, corrections):
    visited = set()
    while key in corrections:
        if key in visited:
            raise ValueError('cyclic identity correction')
        visited.add(key)
        key = corrections[key]
    return key
