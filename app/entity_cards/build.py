"""Bounded, resumable entity-only builds; accepted records use one shared format."""
from contextlib import contextmanager
from dataclasses import dataclass
import fcntl
import json
import os
from pathlib import Path
import time
import requests

from app.entity_cards.artifacts import checksum
from app.entity_cards.contract import GENERATION, SCHEMA_VERSION, VIEW_VERSION, contract_identity, digest, effective_prompt, schema
from app.entity_cards.identity import candidates
from app.entity_cards.merge import merge_windows
from app.entity_cards.provider import ProviderConfigurationError, extraction_request
from app.entity_cards.validation import DANGLING_ENTITY, ENTITY_ID_IN_VALUE, IncompleteWindow, parse_response, source_inventory, validate_window
from app.identity import canonical_json


@contextmanager
def lock(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('a') as handle:
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        try:
            yield
        finally:
            fcntl.flock(handle, fcntl.LOCK_UN)


def atomic_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix('.tmp')
    with temporary.open('w') as handle:
        handle.write(canonical_json(value) + '\n')
        handle.flush()
        os.fsync(handle.fileno())
    temporary.replace(path)


def append(path, row):
    with path.open('a') as handle:
        handle.write(canonical_json(row) + '\n')
        handle.flush()
        os.fsync(handle.fileno())


def read_rows(path):
    return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []


def resume_feedback(directory, wid):
    """Recover the failure a resumed retry still has to answer, from retained logs."""
    failed = [r for r in read_rows(directory / 'windows.jsonl') if r.get('window_id') == wid and r.get('status') == 'failed']
    if failed:
        return failed[-1].get('error')
    dispatched = [r for r in read_rows(directory / 'raw.jsonl') if r.get('window_id') == wid and r.get('status') == 'dispatched']
    return dispatched[-1].get('retry_error') if dispatched else None


def windows_from_sources(sources):
    from app.indexing.scenes import scene_windows
    from types import SimpleNamespace
    points = [SimpleNamespace(id=row['id'], payload=row) for row in sources.values()]
    return [{str(p.id): sources[str(p.id)] for p in window} for window in scene_windows(points, 6, 6)]


def request_reservation(window, model='', known=None, retry_error=None):
    return len(canonical_json(extraction_request(model, window, known, retry_error)).encode()) + GENERATION['num_predict'] + 1024


@dataclass(frozen=True)
class Limits:
    requests: int
    tokens: int
    seconds: int
    storage_bytes: int

    def __post_init__(self):
        if any(type(v) is not int or v <= 0 for v in self.__dict__.values()):
            raise ValueError('explicit positive request/token/time/storage limits required')


def build(*, sources, model, collection, corpus, corpus_checksum, root, provider, limits, max_windows=None, corrections=None):
    from app.entity_cards.identity import resolve_id
    for entity_id in corrections or {}:
        resolve_id(entity_id, corrections)
    sources = source_inventory(sources.values())
    windows = windows_from_sources(sources)
    if not windows:
        raise ValueError('no source windows')
    if max_windows is not None:
        if type(max_windows) is not int or max_windows <= 0:
            raise ValueError('max_windows must be positive')
        windows = windows[:max_windows]
    # The contract versions and code hashes make old extraction caches incompatible.
    code = {p.name: checksum(p) for p in Path(__file__).parent.iterdir() if p.suffix in ('.py', '.json', '.txt')}
    contract = {'extraction': contract_identity(), 'code': code, 'model': model, 'collection': collection,
                'corpus': corpus, 'corpus_checksum': corpus_checksum, 'sources': digest(list(sources.values())),
                'windows': [list(w) for w in windows], 'corrections': corrections or {}}
    build_id = digest(contract)
    artifact_id = 'ec2_' + build_id
    root = Path(root)
    directory = root / 'entity-card-artifacts' / 'builds' / build_id
    directory.mkdir(parents=True, exist_ok=True)
    with lock(root / 'entity-card-artifacts' / '.build.lock'):
        if (directory / 'manifest.json').exists():
            raise ValueError('complete artifact is immutable')
        atomic_json(directory / 'contract.json', contract)
        ledger_path = directory / 'budget.json'
        ledger = json.loads(ledger_path.read_text()) if ledger_path.exists() else {'requests': 0, 'tokens': 0, 'seconds': 0, 'attempts': {}}
        successful = {r['window_id']: r['records'] for r in read_rows(directory / 'windows.jsonl') if r['status'] == 'success'}
        accepted, failed_windows = [], []
        started = time.monotonic()
        previous_seconds = ledger['seconds']
        provider.check_identity()
        try:
            for window in windows:
                known = candidates(window, accepted)
                wid = digest({'build': build_id, 'sources': list(window), 'known': known})
                if wid in successful:
                    accepted.append(successful[wid])
                    continue
                result = None
                start = ledger['attempts'].get(wid, 0) + 1
                # A crashed attempt consumes budget, but the retry must still hear its failure.
                last_error = resume_feedback(directory, wid) if start > 1 else None
                for attempt in range(start, 4):
                    payload, response = None, None
                    reserved = request_reservation(window, model['name'], known, last_error)
                    remaining = limits.seconds - ledger['seconds'] - (time.monotonic()-started)
                    storage = sum(p.stat().st_size for p in directory.iterdir() if p.is_file())
                    if reserved > GENERATION['num_ctx']:
                        raise ValueError('input/output reservation exceeds context')
                    if ledger['requests']+1 > limits.requests or ledger['tokens']+reserved > limits.tokens or remaining <= 0 or storage+reserved*16 > limits.storage_bytes:
                        raise RuntimeError('budget exhausted before next request' + (f'; last failure: {last_error}' if last_error else ''))
                    ledger['requests'] += 1
                    ledger['tokens'] += reserved
                    ledger['attempts'][wid] = attempt
                    atomic_json(ledger_path, ledger)
                    append(directory/'raw.jsonl', {'window_id': wid, 'attempt': attempt, 'status': 'dispatched', 'known_entities': known, 'retry_error': last_error})
                    try:
                        response = provider.extract(window, known, timeout=min(900, max(1, remaining)), retry_error=last_error)
                        append(directory/'raw.jsonl', {'window_id': wid, 'attempt': attempt, 'response': response})
                        if not isinstance(response, dict) or response.get('done') is not True or response.get('done_reason') not in ('stop', None):
                            raise IncompleteWindow('incomplete/truncated provider output')
                        if response.get('done_reason') is None and (response.get('eval_count') or 0) >= GENERATION['num_predict']:
                            raise IncompleteWindow('unknown finish at output limit')
                        message = response.get('message')
                        if not isinstance(message, dict) or not isinstance(message.get('content'), str):
                            raise IncompleteWindow('missing response content')
                        payload = parse_response(message['content'])
                        result = validate_window(payload, window, wid, known)
                        result['usage'] = {'input': response.get('prompt_eval_count'), 'output': response.get('eval_count')}
                        append(directory/'windows.jsonl', {'window_id': wid, 'status': 'success', 'records': result})
                        break
                    except ProviderConfigurationError as exc:
                        append(directory/'windows.jsonl', {'window_id': wid, 'status': 'failed', 'attempt': attempt, 'error': str(exc), 'fatal': True})
                        raise
                    except (ValueError, requests.RequestException) as exc:
                        last_error = str(exc)
                        claim_local = last_error in (ENTITY_ID_IN_VALUE,) or last_error.startswith(DANGLING_ENTITY)
                        if attempt == 3 and claim_local and payload is not None:
                            # The window is otherwise usable: reject the mis-typed claim, keep the rest.
                            try:
                                result = validate_window(payload, window, wid, known, strict=False)
                            except ValueError:
                                result = None
                            if result is not None:
                                result['usage'] = {'input': response.get('prompt_eval_count'), 'output': response.get('eval_count')}
                                append(directory/'windows.jsonl', {'window_id': wid, 'status': 'success', 'records': result})
                                break
                        append(directory/'windows.jsonl', {'window_id': wid, 'status': 'failed', 'attempt': attempt, 'error': str(exc)})
                        if attempt < 3:
                            time.sleep(min(2**(attempt-1), max(0, remaining)))
                if result is None:
                    failure = {'window_id': wid, 'attempts': ledger['attempts'].get(wid, 0), 'error': last_error}
                    append(directory/'windows.jsonl', {'status': 'exhausted', **failure})
                    failed_windows.append(failure)
                    continue
                accepted.append(result)
            current_code = {p.name: checksum(p) for p in Path(__file__).parent.iterdir() if p.suffix in ('.py', '.json', '.txt')}
            if contract_identity() != contract['extraction'] or current_code != contract['code']:
                raise ValueError('extraction contract changed during build; restart under the new identity')
            data = merge_windows(accepted, corrections)
            data['failed_windows'] = failed_windows
            data['sources'] = {pid: row for w in windows for pid, row in w.items()}
            for claim in data['claims'] + data['rejected']:
                for origin in claim['provenance']:
                    origin['build_id'] = build_id
            atomic_json(directory/'cards.json', data)
            (directory/'prompt.txt').write_text(effective_prompt())
            atomic_json(directory/'schema.json', schema())
            provider.check_identity()
            ledger['seconds'] = previous_seconds + time.monotonic()-started
            atomic_json(ledger_path, ledger)
            filenames = ['cards.json','contract.json','raw.jsonl','windows.jsonl','budget.json','prompt.txt','schema.json']
            for name in filenames:
                if not (directory/name).exists(): (directory/name).touch()
            if sum(p.stat().st_size for p in directory.iterdir() if p.is_file())+100000 > limits.storage_bytes:
                raise RuntimeError('storage budget exhausted before publication')
            manifest = {'artifact_id': artifact_id, 'state': 'complete', 'build_id': build_id, 'contract': contract,
                        'schema': SCHEMA_VERSION, 'views_version': VIEW_VERSION, 'collection': collection, 'corpus': corpus,
                        'corpus_checksum': corpus_checksum, 'windows': len(windows),
                        'windows_completed': len(accepted), 'failed_windows': failed_windows,
                        'outputs': {f: checksum(directory/f) for f in filenames}}
            atomic_json(directory/'manifest.json', manifest)
            return manifest
        finally:
            if not (directory/'manifest.json').exists():
                ledger['seconds'] = previous_seconds + time.monotonic()-started
                atomic_json(ledger_path, ledger)
