"""Filter every generated question against the frozen evaluation set before teacher collection."""
import argparse
import json
from collections import Counter
from pathlib import Path

import numpy as np
from langfuse import get_client

from app.pipelines.resolver import resolve
from scripts.distillation.holdout import Screen, normalized
from scripts.distillation.local import measured
from scripts.distillation.runtime import digest, exclusive, save_json


def filter_questions(rows, screen):
    texts = [row["question"] for row in rows]
    checks, vectors = screen.check(texts)
    seen = set()
    accepted = []
    report = []
    for i, (row, check) in enumerate(zip(rows, checks, strict=True)):
        key = normalized(texts[i])
        error = row.get("error")
        if not check["pass"]:
            error = "exact_match" if check["exact"] else "evaluation_similarity"
        elif key in seen:
            error = "duplicate"
        elif accepted and float(np.max(vectors[accepted] @ vectors[i])) > 0.90:
            error = "synthetic_similarity"
        if not error:
            accepted.append(i)
            seen.add(key)
        report.append({**check, "corpus": row["corpus"], "kind": row["kind"],
                       "source": row["source"], "generation_trace": row["trace"], "rejection": error})
    return report, [rows[i] for i in accepted]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path("/distill"))
    parser.add_argument("--name", required=True)
    parser.add_argument("--corpus", action="append", help="Limit this run to the selected corpus IDs")
    args = parser.parse_args()
    target = args.root / f"{args.name}.json"
    with exclusive(args.root / "questions"):
        if target.exists():
            raise FileExistsError(target)
        run = resolve("v2.33")
        embedding = run.config.embedding_model
        selected_corpora = args.corpus or [run.corpus_id]
        screen = Screen(args.root / "holdout.json", embedding)
        paths = sorted((args.root / "questions").glob("*/*.json"), key=lambda p: (p.name, p.parent.name))
        valid, malformed = [], []
        selected_count = 0
        for path in paths:
            row = json.loads(path.read_text())
            if row["corpus"] not in selected_corpora:
                continue
            selected_count += 1
            if isinstance(row.get("question"), str) and normalized(row["question"]):
                valid.append(row)
            else:
                malformed.append(row["trace"])
        if not valid:
            raise ValueError("No generated questions to check")
        client = get_client()
        metadata = {"holdout": screen.signature, "evaluation_items": len(screen.rows),
                    "model": embedding.name, "revision": embedding.revision, "threshold": 0.80,
                    "candidates": selected_count, "name": args.name, "selected_corpora": selected_corpora}
        with measured(client, "v233-distillation-screen", "leakage", metadata) as span:
            checks, accepted = filter_questions(valid, screen)
            summary = {"trace": span.trace_id, "malformed": len(malformed),
                       "rejections": Counter(x["rejection"] for x in checks if x["rejection"]),
                       "accepted": len(accepted), "corpora": Counter(row["corpus"] for row in accepted),
                       "kinds": Counter(row["kind"] for row in accepted),
                       "sources": Counter(row["source"] for row in accepted),
                       "max_accepted_cosine": max((x["cosine"] for x in checks if not x["rejection"]), default=None)}
            span.update(output=summary)
            client.create_score(trace_id=span.trace_id, name="eligible_questions", data_type="NUMERIC",
                                value=len(accepted))
        fields = ("corpus", "kind", "question", "required_facts", "quotes", "trace", "passages",
                  "source", "checksum", "absent_term")
        questions = [{key: row[key] for key in fields} for row in accepted]
        payload = {**metadata, "summary": summary, "checks": checks, "malformed_traces": malformed,
                   "questions": questions}
        save_json(target, {"sha256": digest(payload), "payload": payload})
        print(json.dumps({**metadata, **summary}))


if __name__ == "__main__":
    main()
