"""Freeze benchmark questions without reference answers and enforce disjointness."""
import argparse
import json
from datetime import datetime
from pathlib import Path

import numpy as np
from langfuse import get_client

from app.identity import dataset_snapshot, normalize_question
from app.models.retrieval import embedder
from scripts.distillation.runtime import digest, save_json


def normalized(text):
    return "".join(char for char in normalize_question(text) if char.isalnum())


def from_manifests(paths):
    rows, sources = [], {}
    for path in paths:
        data = json.loads(path.read_text())["dataset_snapshot"]
        checked = dataset_snapshot(
            data["items"], dataset_id=data["dataset_id"], dataset_name=data["dataset_name"],
            version=datetime.fromisoformat(data["dataset_version"]),
        )
        if checked != data or data["dataset_id"] in sources:
            raise ValueError(f"Changed, incomplete or duplicate evaluation snapshot at {path}")
        sources[data["dataset_id"]] = {k: v for k, v in data.items() if k != "items"}
        for item in data["items"]:
            question = item["input"]
            if isinstance(question, dict):
                question = question["question"]
            if not isinstance(question, str) or not normalized(question):
                raise ValueError(f"Invalid evaluation question {item['id']}")
            rows.append({"id": item["id"], "question": question})
    if len({row["id"] for row in rows}) != len(rows):
        raise ValueError("Duplicate evaluation item IDs")
    return rows, sources


class Screen:
    def __init__(self, path, embedding):
        data = json.loads(path.read_text())
        signature = data.pop("sha256")
        if digest(data) != signature or data["benchmark_count"] != data["required_count"]:
            raise ValueError("Holdout verification failed")
        self.signature = signature
        self.rows = data["questions"]
        self.keys = {normalized(row["question"]) for row in self.rows}
        self.encoder = embedder(embedding.name, embedding.revision)
        self.vectors = self.encode([row["question"] for row in self.rows])

    def encode(self, texts):
        vectors = self.encoder.encode(texts, normalize_embeddings=True, show_progress_bar=False)
        if not np.isfinite(vectors).all() or not np.allclose(np.linalg.norm(vectors, axis=1), 1, atol=1e-4):
            raise ValueError("Invalid question embeddings")
        return vectors

    def check(self, questions):
        vectors = self.encode(questions)
        similarity = vectors @ self.vectors.T
        checks = []
        for question, scores in zip(questions, similarity, strict=True):
            closest = int(scores.argmax())
            exact = normalized(question) in self.keys
            score = float(scores[closest])
            checks.append({"question_sha256": digest(question), "exact": exact,
                           "closest_id": self.rows[closest]["id"], "cosine": score,
                           "pass": bool(normalized(question)) and not exact and score <= 0.80})
        return checks, vectors


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--benchmark", nargs="+", type=Path, required=True)
    parser.add_argument("--required-count", type=int, required=True)
    parser.add_argument("--additional", nargs="*", type=Path, default=[])
    parser.add_argument("--ui", nargs="*", default=[])
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    rows, datasets = from_manifests(args.benchmark)
    if len(rows) != args.required_count:
        raise ValueError(f"Expected {args.required_count} benchmark questions, found {len(rows)}")
    extra, other_datasets = from_manifests(args.additional)
    client = get_client()
    for trace in args.ui:
        page = client.api.observations.get_many(trace_id=trace, name="rag ask", fields="basic,io", limit=2)
        if len(page.data) != 1:
            raise ValueError(f"Missing UI question for {trace}")
        question = json.loads(page.data[0].input)["question"]
        if not normalized(question):
            raise ValueError(f"Empty UI question in {trace}")
        extra.append({"id": trace, "question": question})
    questions = rows + extra
    if len({row["id"] for row in questions}) != len(questions):
        raise ValueError("Repeated evaluation IDs across inputs")
    manifest = {"required_count": args.required_count, "benchmark_count": len(rows),
                "datasets": datasets, "additional_datasets": other_datasets, "questions": questions}
    manifest["sha256"] = digest(manifest)
    if args.output.exists():
        raise FileExistsError(args.output)
    save_json(args.output, manifest)
    print(json.dumps({"benchmark": len(rows), "additional": len(extra), "sha256": manifest["sha256"]}))


if __name__ == "__main__":
    main()
