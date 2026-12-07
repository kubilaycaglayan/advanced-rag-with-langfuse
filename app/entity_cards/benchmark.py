"""Isolated card-view latency harness. No model calls, cache flushing or promotion."""
from __future__ import annotations

import argparse
import json
import math
from pathlib import Path
import subprocess
import sys
import time


def percentiles(samples):
    values = sorted(samples)
    if not values:
        return {"count": 0, "p50_ms": None, "p95_ms": None}
    return {"count": len(values), "p50_ms": values[max(0, math.ceil(len(values)*.50)-1)],
            "p95_ms": values[max(0, math.ceil(len(values)*.95)-1)]}


def worker(artifact_id, requests, count, warm):
    from app.entity_cards.artifacts import load_artifact
    from app.entity_cards.readers import project, resolve_name, card_payload
    def load():
        manifest, data = load_artifact(artifact_id)
        return project(manifest, data)
    projected = load() if warm else None
    if warm:
        key = resolve_name(projected, requests[0])
        if key is None: raise ValueError("ambiguous or missing benchmark entity")
        card_payload(projected, key) # one unmeasured warm-up
    timings = []
    for i in range(count):
        start = time.perf_counter()
        if projected is None:
            projected = load()
        key = resolve_name(projected, requests[i % len(requests)])
        if key is None: raise ValueError("ambiguous or missing benchmark entity")
        card_payload(projected, key)
        timings.append((time.perf_counter()-start)*1000)
    return timings


def benchmark(artifact_id, requests, timeout):
    """100 cold fresh processes; one warm process with 100 timed calls."""
    command = [sys.executable, '-m', 'app.entity_cards.benchmark', '--worker', '--entity-index', artifact_id,
               '--requests-json', json.dumps(requests)]
    started = time.monotonic()
    cold = []
    for i in range(100):
        remaining = timeout - (time.monotonic()-started)
        if remaining <= 0: raise RuntimeError('benchmark time budget exhausted')
        result = subprocess.run(command + ['--count','1','--requests-json',json.dumps([requests[i % len(requests)]])], capture_output=True, text=True, check=True, timeout=remaining)
        cold += json.loads(result.stdout)
    remaining = timeout - (time.monotonic()-started)
    if remaining <= 0: raise RuntimeError('benchmark time budget exhausted')
    result = subprocess.run(command + ['--count','100','--warm'], capture_output=True, text=True, check=True, timeout=remaining)
    return {'artifact_id':artifact_id,'request_list':requests,'cold':percentiles(cold),'warm':percentiles(json.loads(result.stdout)),
            'scope':'card projection/payload, not HTTP, passage-tool loading, answer latency or provider warm state',
            'cold_condition':'fresh process per call; timed load/validate/project/card; interpreter startup excluded',
            'warm_condition':'one process, one unmeasured warm-up, 100 timed calls','serving_model_calls':0}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--worker',action='store_true')
    parser.add_argument('--entity-index',required=True)
    parser.add_argument('--requests-json',required=True)
    parser.add_argument('--count',type=int,default=1)
    parser.add_argument('--warm',action='store_true')
    args=parser.parse_args()
    requests=json.loads(args.requests_json)
    if not requests or args.count not in {1,100}:raise ValueError('nonempty frozen request list required')
    print(json.dumps(worker(args.entity_index,requests,args.count,args.warm)))


if __name__ == '__main__':
    main()
