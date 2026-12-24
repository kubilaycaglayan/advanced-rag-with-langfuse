"""Compare warmed v2.33 retrieval backends on identical, traced candidate batches."""

import argparse
import json
from pathlib import Path
from time import perf_counter

from langfuse import get_client
import numpy as np
from scipy.stats import spearmanr

from app.models.retrieval import embedder, reranker, retrieval_runtime
from app.pipelines.resolver import resolve


def batches(client, source, model):
    for item in source["item_results"]:
        page = client.api.observations.get_many(trace_id=item["trace_id"], name="cache bypassed: rerank",
                                                fields="basic,io", limit=100)
        if not page.data or page.meta.cursor:
            raise ValueError(f"Missing or incomplete rerank trace {item['trace_id']}")
        for span in page.data:
            data = json.loads(span.input)
            if (data["model"], data["revision"]) != (model.name, model.revision):
                raise ValueError("Reranker revision differs from control")
            if len(data["pairs"]) == 30:
                yield span.id, data["pairs"]


def models(config, onnx):
    e, r = config.embedding_model, config.reranker_model
    with retrieval_runtime(onnx=onnx):
        encoder = embedder(e.name, e.revision)
        ranker = reranker(r.name, r.revision, quantized=True).model
    return encoder, ranker


def measure(backend, pairs):
    encoder, ranker = backend
    start = perf_counter()
    vector = encoder.encode(pairs[0][0], normalize_embeddings=True, show_progress_bar=False)
    middle = perf_counter()
    scores = ranker.predict(pairs, show_progress_bar=False)
    end = perf_counter()
    return vector, scores, (middle - start) * 1000, (end - middle) * 1000


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("results", type=Path)
    parser.add_argument("--variant", required=True)
    args = parser.parse_args()
    source = json.loads(args.results.read_text())
    client = get_client()
    config = resolve("v2.33").config
    samples = list(batches(client, source, config.reranker_model))
    if not samples:
        raise ValueError("No 30-candidate batches")
    backends = [models(config, onnx) for onnx in (False, True)]
    for backend in backends:
        measure(backend, samples[0][1])

    rows = []
    with client.start_as_current_observation(name="v2.33 retrieval rank gate", as_type="span",
            input={"source_run": source["dataset_run_id"], "variant": args.variant}) as span:
        for i, (span_id, pairs) in enumerate(samples):
            # Alternate order to balance effects of CPU temperature and frequency.
            first = i % 2
            x, y = measure(backends[first], pairs), measure(backends[1 - first], pairs)
            if first:
                x, y = y, x
            rho = float(spearmanr(x[1], y[1]).statistic)
            if not np.isfinite(rho):
                raise ValueError(f"Undefined correlation for {span_id}")
            rows.append(dict(source=span_id, rho=rho, same_top=int(x[1].argmax() == y[1].argmax()),
                             cosine=float(x[0] @ y[0]), torch_embed_ms=x[2], onnx_embed_ms=y[2],
                             torch_rerank_ms=x[3], onnx_rerank_ms=y[3]))
        means = {k: float(np.mean([r[k] for r in rows])) for k in rows[0] if k != "source"}
        means["min_rho"] = min(r["rho"] for r in rows)
        span.update(output={"means": means, "batches": rows})
        for name, value in means.items():
            client.create_score(trace_id=span.trace_id, name=name, value=value, data_type="NUMERIC")
        print(json.dumps(dict(trace=span.trace_id, means=means, batches=rows)))
    client.flush()
    return 0 if means["min_rho"] > 0.99 else 1


if __name__ == "__main__":
    raise SystemExit(main())
