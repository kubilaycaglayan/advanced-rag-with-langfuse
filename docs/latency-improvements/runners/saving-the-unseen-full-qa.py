"""Run inside the original isolated checkout/container; inert without --start."""
import argparse
import json
import os
from pathlib import Path
import uuid


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--start', action='store_true')
    args = parser.parse_args()
    if not args.start:
        print('Prepared only. --start is required to warm models and run experiments.')
        return

    import requests
    from app.experiments.execution import execute_execution
    from app.experiments.store import enqueue
    from app.storage import initialize
    from app.corpus_config import corpus_data_dir

    initialize()
    session = uuid.uuid4().hex[:10]
    settings = {'preserve_synthesis_draft': True, 'concise_synthesis': True}
    base = {'dataset_name': 'QA.csv',
            'dataset_version': '2026-12-09T20:35:17.048000+00:00',
            'pipeline': 'v2.27', 'settings': settings,
            'cache_mode': 'refresh', 'cache_layers': None,
            'correctness_evaluator': 'answer_correctness_v2'}
    warm_ids = ['e6604c3c-f0f8-59a9-aaa5-08af5cfc4c32',
                'a1915174-dbfd-530b-87d5-cc9795361340']
    ledger = {'session': session, 'phase': 'warmup', 'executions': []}
    path = corpus_data_dir() / f'saving-the-unseen-full-qa-{session}.json'

    def save():
        path.write_text(json.dumps(ledger, indent=2) + '\n')

    def run(label, ids):
        eid = str(uuid.uuid4())
        ledger['executions'].append({'label': label, 'execution_id': eid})
        save()
        print('START', label, eid, flush=True)
        enqueue(eid, {**base, 'variant_label': label, 'item_ids': ids}, None)
        result = execute_execution(eid)
        if result['status'] != 'completed' or any(result.get(k, 0) for k in
                ('failed_item_count', 'evaluation_failure_count', 'telemetry_failure_count')):
            raise RuntimeError(f'Execution failed checks: {eid}')
        return result

    def calls(result):
        return [c for i in result['item_results']
                for c in i['output']['agent_usage']['call_details']]

    try:
        # Both passes include real retrieval, answering and both evaluators.
        first = run(f'unseen-full-warmup-1-{session}', warm_ids)
        second = run(f'unseen-full-warmup-2-{session}', warm_ids)
        if second['dataset_snapshot_sha256'] != '01ff4660b2086439223184218a256b74cdbc2e24437c03d3b26ce666b433ba7a':
            raise RuntimeError('Pinned dataset snapshot changed; full run not started')
        if second['evaluator_id'] != '65c50df46ddd9801bbb52f060af656ba8b48e869f84cf8be2d7d8c33433e368c':
            raise RuntimeError('Evaluator changed; full run not started')
        cs = calls(second)
        if not cs or any(c.get('load_ms') is None or c['load_ms'] > 1000 for c in cs):
            raise RuntimeError('Second warm-up still loads answering model; full run not started')
        if not any(c['purpose'] == 'answer synthesis' for c in cs):
            raise RuntimeError('Warm-up did not exercise synthesis; full run not started')
        probes = [t['seconds'] for i in second['item_results']
                  for t in i['output']['agent_trace'] if t['tool'] == 'initial scene probe']
        if len(probes) != 2 or max(probes) > 1:
            raise RuntimeError('Retrieval warm-up gate failed; full run not started')
        url = os.getenv('OLLAMA_URL', 'http://127.0.0.1:11434').rstrip('/')
        judge_url = (os.getenv('EVALUATOR_OLLAMA_URL') or url).rstrip('/')
        residency = {}
        for endpoint, model in ((url, 'qwen4:35b-a3b'),
                                (judge_url, 'qwen3:8b')):
            response = requests.get(endpoint + '/api/ps', timeout=20)
            response.raise_for_status()
            payload = response.json()
            residency[endpoint] = payload
            names = {m.get('name') for m in payload.get('models', [])}
            if model not in names:
                raise RuntimeError(f'{model} is not resident; full run not started')
        ledger['residency_before_measurement'] = residency
        ledger['phase'] = 'measurement'
        save()
        result = run(f'saving-the-unseen-full-qa-combined-{session}', None)
        if result['dataset_item_count'] != 36 or len(result['item_results']) != 36:
            raise RuntimeError('Expected exactly 36 QA.csv questions')
        if (result['dataset_snapshot_sha256'] != second['dataset_snapshot_sha256']
                or result['evaluator_id'] != second['evaluator_id']):
            raise RuntimeError('Snapshot/evaluator changed after warm-up')
        cold = [i['item_id'] for i in result['item_results']
                if any(c.get('load_ms', 0) > 1000
                       for c in i['output']['agent_usage']['call_details'])]
        ledger.update(phase='completed', measured_execution_id=result['execution_id'],
                      cold_model_item_ids=cold, warm_latency_valid=not cold)
        save()
        print(json.dumps(ledger, indent=2), flush=True)
    except Exception as exc:
        ledger.update(phase='stopped', error=str(exc))
        save()
        raise


if __name__ == '__main__':
    main()
