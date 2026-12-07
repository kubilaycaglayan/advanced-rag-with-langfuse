"""One Ollama extraction per attempt, with the same contract for every model."""
import os
import requests
from app.entity_cards.contract import GENERATION, effective_prompt, schema
from app.identity import canonical_json


def request_schema(known):
    """Constrain identity matches to the candidates supplied for this window."""
    schema_value = schema()
    entity = schema_value['properties']['entities']['items']
    if known:
        for branch in entity['anyOf']:
            if 'match' in branch['properties']:
                branch['properties']['match'].pop('pattern', None)
                branch['properties']['match']['enum'] = sorted(known)
    else:
        entity['anyOf'] = [b for b in entity['anyOf'] if 'match' not in b['properties']]
    return schema_value


def extraction_request(model, sources, known=None, retry_error=None):
    body = {'passages': {f'p{i+1}': row['text'] for i, row in enumerate(sources.values())}}
    if retry_error:
        body['retry_instruction'] = ('The previous extraction failed validation: ' + retry_error[:300] +
                                     '. Extract the entire window again and return complete JSON. Supply all required '
                                     'paired fields; omit irrelevant optional fields. Emit every claim exactly once; '
                                     'never repeat a claim, a quotation or a fact.')
    if known:
        body['known_entities'] = {key: {field: value for field, value in row.items() if field != 'entity_id'} for key, row in known.items()}
    return {'model': model, 'stream': False, 'think': False, 'format': request_schema(known), 'options': GENERATION,
            'messages': [{'role': 'system', 'content': effective_prompt()}, {'role': 'user', 'content': canonical_json(body)}]}


class ProviderConfigurationError(RuntimeError):
    pass


class OllamaExtractor:
    def __init__(self, model, digest, base_url=None):
        self.model, self.digest = model, digest
        self.base_url = (base_url or os.getenv('OLLAMA_URL', 'http://127.0.0.1:11434')).rstrip('/')

    def check_identity(self):
        reply = requests.get(self.base_url + '/api/tags', timeout=(10, 30))
        reply.raise_for_status()
        installed = {m['name']: m.get('digest') for m in reply.json().get('models', [])}
        if installed.get(self.model) != self.digest:
            raise ProviderConfigurationError('model missing or installed digest changed')

    def extract(self, sources, known=None, timeout=900, retry_error=None):
        response = requests.post(self.base_url + '/api/chat', json=extraction_request(self.model, sources, known, retry_error), timeout=(10, timeout))
        if response.status_code in (400, 401, 403, 404, 422):
            raise ProviderConfigurationError(f'Ollama configuration error {response.status_code}: {response.text}')
        response.raise_for_status()
        try:
            return response.json()
        except ValueError:
            return {'done': False, 'raw_text': response.text}
