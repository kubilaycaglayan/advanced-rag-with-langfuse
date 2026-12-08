"""Validate source integrity, not meaning. Durable IDs and offsets belong to code."""
import json
import math
import re
from jsonschema import Draft202012Validator
from app.entity_cards.contract import digest, schema, stable_id


class IncompleteWindow(ValueError):
    pass


def parse_response(text):
    def unique(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise IncompleteWindow('duplicate JSON key: ' + key)
            result[key] = value
        return result
    def nonfinite(value):
        raise IncompleteWindow('non-finite JSON number: ' + value)
    return json.loads(text, object_pairs_hook=unique, parse_constant=nonfinite)


# Typographic quote variants only: same characters, no fuzzy or whitespace matching.
TYPOGRAPHIC_QUOTES = str.maketrans({'\u2018': "'", '\u2019': "'", '\u201c': '"', '\u201d': '"'})


def name_tokens(label):
    """Shared name tokens are a necessary guard against joining unrelated referents."""
    return {token for token in re.findall(r"\w+", label.casefold()) if len(token) >= 3}


def locate(text, quote):
    """Exact occurrence, else the same occurrence under curly/straight quote equivalence."""
    start = text.find(quote)
    if start >= 0:
        if text.find(quote, start+1) >= 0:
            return -1, 'ambiguous quotation; need a longer unique quote'
        return start, None
    folded = quote.translate(TYPOGRAPHIC_QUOTES)
    source = text.translate(TYPOGRAPHIC_QUOTES)
    start = source.find(folded)
    if start < 0:
        return -1, 'quotation mismatch'
    if source.find(folded, start+1) >= 0:
        return -1, 'ambiguous quotation; need a longer unique quote'
    return start, None


def source_inventory(passages):
    result = {}
    for passage in passages:
        row = dict(passage.payload) | {'id': str(passage.id)} if hasattr(passage, 'payload') else dict(passage)
        if not isinstance(row.get('text'), str) or not row['text']:
            raise ValueError('empty source text')
        row['id'] = str(row['id'])
        row['text_checksum'] = digest(row['text'])
        row['source_id'] = row.get('source_id') or stable_id('source', {'id': row['id'], 'text': row['text']})
        if not row['id'] or not isinstance(row['source_id'], str) or row['id'] in result:
            raise ValueError('invalid or duplicate source ID')
        result[row['id']] = row
    return result


ENTITY_ID_IN_VALUE = 'entity ID in value; use relation and object for entity connections'
DANGLING_ENTITY = 'dangling entity ID'


def validate_window(payload, sources, window_id, known=None, strict=True):
    """Source integrity only. A mis-typed connection claim is window-fatal in strict mode,
    or rejected claim-locally when strict is false."""
    errors = list(Draft202012Validator(schema()).iter_errors(payload))
    if errors:
        raise IncompleteWindow('schema: ' + errors[0].message)
    if not payload['complete']:
        raise IncompleteWindow('extraction marked incomplete')
    for entity in payload['entities']:
        reason = entity.get('unresolved')
        if isinstance(reason, str) and reason.strip().casefold() in {'none', 'null', 'unknown', 'n/a', 'na', ''}:
            raise IncompleteWindow('unresolved needs a specific ambiguity reason or JSON null')
    local = {e['id']: e for e in payload['entities']}
    if len(local) != len(payload['entities']):
        raise IncompleteWindow('duplicate entity IDs')
    known = known or {}
    labels = {f'p{i+1}': row for i, row in enumerate(sources.values())}
    invalid, evidence = [], {}

    def spans(items, owner):
        ids = []
        for item in items:
            source = labels.get(item['passage'])
            quote = item['quote']
            error, start = None, -1
            if source is None:
                error = 'unknown passage label'
            else:
                start, error = locate(source['text'], quote)
            if error:
                invalid.append({'window_id': window_id, 'owner': owner, 'span': item, 'error': error})
                continue
            exact = source['text'][start:start+len(quote)]
            span = {'passage_id': source['id'], 'source_id': source['source_id'], 'quote': exact,
                    'start': start, 'end': start+len(quote)}
            if exact != quote:
                span.update(normalization='unicode_quotes', extraction_quote=quote)
            eid = stable_id('evidence', span)
            evidence[eid] = dict(id=eid, **span, validation='source_valid', manual_review='unreviewed', extraction_windows=[window_id])
            ids.append(eid)
        return list(dict.fromkeys(ids))

    entities, references, entity_ids = [], [], {}
    for key, entity in local.items():
        support = spans(entity['evidence'], key)
        if support:
            first = min((evidence[e]['source_id'], evidence[e]['start'], evidence[e]['end']) for e in support)
        else:
            first = (window_id, key)
        eid = stable_id('entity' if not entity.get('unresolved') and support else 'reference', {'anchor': first, 'type': entity['type']})
        match = entity.get('match')
        if match:
            if match not in known or not entity.get('match_reason'):
                raise IncompleteWindow('identity match needs a known candidate and reason')
            candidate = known[match]
            # A bare name citation is not cross-window identity evidence.
            contextual = any(evidence[e]['quote'].casefold().strip() not in
                             {entity['name'].casefold(), candidate['name'].casefold()} for e in support)
            shared = name_tokens(entity['name']) & name_tokens(candidate['name'])
            if support and contextual and shared and not entity.get('unresolved') and candidate['type'] == entity['type']:
                eid = candidate['entity_id']
        entity_ids[key] = eid
        if entity.get('unresolved') or not support:
            references.append({'id': eid, 'surface': entity['name'], 'entity': None,
                               'reason': entity.get('unresolved', 'mention failed source validation')})
        else:
            entities.append({'id': eid, 'label': entity['name'], 'class': entity['type'], 'mention_evidence': support,
                             'identity_match': {'candidate': known[match]['entity_id'], 'reason': entity['match_reason']} if match and eid == known[match]['entity_id'] else None})

    claims = []
    for index, item in enumerate(payload['claims']):
        used = [item['subject'], item.get('object'), item['attribution'].get('speaker'),
                item['attribution'].get('apparent_author'), item['attribution'].get('author')]
        dangling = sorted({key for key in used if key is not None and key not in local})
        if dangling:
            message = f'{DANGLING_ENTITY}: {", ".join(dangling)}; declare every referenced entity'
            if strict:
                raise IncompleteWindow(message)
            invalid.append({'window_id': window_id, 'owner': f'claim-{index+1}', 'claim': item, 'error': message})
            continue
        if bool(item.get('relation')) != bool(item.get('object')):
            raise IncompleteWindow('relationships need relation and object together')
        if type(item['value']) in (int, float) and not math.isfinite(item['value']):
            raise IncompleteWindow('non-finite claim value')
        entity_valued = isinstance(item['value'], str) and bool(re.fullmatch(r'e[1-9][0-9]*', item['value']))
        if entity_valued:
            if strict:
                raise IncompleteWindow(ENTITY_ID_IN_VALUE)
            invalid.append({'window_id': window_id, 'owner': f'claim-{index+1}', 'claim': item, 'error': ENTITY_ID_IN_VALUE})
        relation_id = isinstance(item.get('relation'), str) and bool(re.fullmatch(r'e[1-9][0-9]*', item['relation']))
        if relation_id:
            invalid.append({'window_id': window_id, 'owner': f'claim-{index+1}', 'claim': item,
                            'error': 'relation must be a predicate, not an entity ID'})
        context = item.get('context', [])
        if any(key not in labels for key in context):
            raise IncompleteWindow('unknown context passage')
        before = len(invalid)
        support = spans(item['evidence'], f'claim-{index+1}')
        source_valid = bool(support) and len(invalid) == before
        attr = item['attribution']
        attribution = {'mode': attr['mode'], 'asserted_by': entity_ids.get(attr.get('speaker')),
                       'apparent_author': entity_ids.get(attr.get('apparent_author')),
                       'established_author': entity_ids.get(attr.get('author')),
                       'forgery': attr.get('forgery', 'not_applicable')}
        time = item.get('time')
        claims.append({'kind': 'relationship' if item.get('relation') else 'property', 'subject': entity_ids[item['subject']],
                       'predicate': item.get('relation', 'has_property'), 'object': entity_ids.get(item.get('object')),
                       'property': item['property'], 'value': item['value'], 'unit': item.get('unit'),
                       'time': {'text': time['text'], 'certainty': 'uncertain' if time.get('uncertain') else 'explicit'} if time else None,
                       'modality': item.get('modality', 'asserted'), 'negated': item.get('negated', False),
                       'attribution': attribution, 'support_assessment': {'status': item['assessment'], 'reason': item.get('reason', '')},
                       'support': support, 'validation': 'source_valid' if source_valid else 'unverified',
                       'accepted': source_valid and item['assessment'] != 'unsupported' and not entity_valued and not relation_id, 'manual_review': 'unreviewed',
                       'context_passage_ids': [labels[key]['id'] for key in context], 'extraction_context': list(sources),
                       'provenance': [{'window_id': window_id, 'claim_index': index}]})
    return {'window_id': window_id, 'entities': entities, 'references': references, 'claims': claims,
            'evidence': list(evidence.values()), 'invalid': invalid, 'context': list(sources)}
