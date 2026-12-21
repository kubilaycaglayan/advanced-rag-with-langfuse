"""Freeze verified trajectories and split by whole question, stratified by source and task."""
import argparse
import json
import random
from collections import Counter, defaultdict
from pathlib import Path

from langfuse import get_client

from app.pipelines.resolver import resolve
from scripts.distillation.holdout import Screen, normalized
from scripts.distillation.local import measured
from scripts.distillation.runtime import digest, exclusive, save_json, verify_file
from scripts.distillation.trajectories import quality_error


def split(rows, seed):
    rng = random.Random(seed)
    strata = defaultdict(list)
    for row in rows:
        strata[row["corpus"], row["kind"]].append(row)
    train, validation = [], []
    for group in strata.values():
        rng.shuffle(group)
        cut = round(len(group) / 10)
        validation.extend(group[:cut])
        train.extend(group[cut:])
    rng.shuffle(train)
    rng.shuffle(validation)
    return {"train": train, "validation": validation}


def verified(root, source):
    rows, rejected = [], Counter()
    for question in source["questions"]:
        path = root / "teacher" / question["corpus"] / (question["trace"] + ".json")
        record = json.loads(path.read_text())
        if (record["source"] != question or record["holdout"] != source["holdout"]
                or record["example_sha256"] != digest(record["example"])):
            raise ValueError(f"Source mismatch at {path}")
        summary = record["summary"]
        if summary["rejection"]:
            rejected[summary["rejection"]] += 1
            continue
        scores = {s["name"]: s["value"] for s in record["evaluations"]}
        if quality_error(question, record["output"], scores):
            raise ValueError(f"Invalid teacher score at {path}")
        example = record["example"]
        for message in example["messages"][:-1]:
            if message["role"] == "assistant" and (message["content"] or not message.get("tool_calls")):
                raise ValueError(f"Unclean tool turn at {path}")
        rows.append({"corpus": question["corpus"], "kind": question["kind"],
                     "question": question["question"], "teacher_trace": summary["trace"],
                     "merged": summary["merged"], **example})
    return rows, rejected


def stats(rows):
    assistants = [m for row in rows for m in row["messages"] if m["role"] == "assistant"]
    return {"questions": len(rows), "corpora": Counter(row["corpus"] for row in rows),
            "kinds": Counter(row["kind"] for row in rows), "turns": len(assistants),
            "batched": sum(len(m.get("tool_calls", [])) > 1 for m in assistants),
            "merged": sum(row["merged"] for row in rows)}


def build(args):
    if args.output.exists():
        raise FileExistsError(args.output)
    source = verify_file(args.screen)
    screen = Screen(args.root / "holdout.json", resolve("v2.33").config.embedding_model)
    if screen.signature != source["holdout"]:
        raise ValueError("Screen and holdout mismatch")
    rows, rejected = verified(args.root, source)
    if not rows:
        raise ValueError("No accepted trajectories")
    # The live pipeline may have normalized a name before sending the question.
    # Screen the teacher's actual first user message as well as the original.
    actual = [next(m["content"] for m in r["messages"] if m["role"] == "user") for r in rows]
    checks, _ = screen.check([r["question"] for r in rows] + actual)
    kept, used = [], set()
    for i, row in enumerate(rows):
        keys = {normalized(actual[i]), normalized(row["question"])}
        if not checks[i]["pass"] or not checks[i + len(rows)]["pass"]:
            rejected["final_holdout_check"] += 1
        elif used.intersection(keys):
            rejected["normalized_duplicate"] += 1
        else:
            used.update(keys)
            kept.append(row)
    if len(kept) < 400 or len({row["corpus"] for row in kept}) < 2:
        raise ValueError(f"Need 400 verified examples across at least two corpora: {stats(kept)}, {rejected}")
    splits = split(kept, args.seed)
    client = get_client()
    metadata = {"holdout": screen.signature, "screen_trace": source["summary"]["trace"], "seed": args.seed}
    with measured(client, "v233-distillation-screen", "dataset", metadata) as span:
        summary = {key: stats(items) for key, items in splits.items()}
        summary.update(trace=span.trace_id, rejected=rejected)
        span.update(output=summary)
        client.create_score(trace_id=span.trace_id, name="verified_trajectories",
                            value=len(kept), data_type="NUMERIC")
    payload = {**metadata, **splits, "summary": summary, "leakage_checks": checks}
    save_json(args.output, {"sha256": digest(payload), "payload": payload})
    print(json.dumps(summary))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path("/distill"))
    parser.add_argument("--screen", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--seed", type=int, default=233)
    args = parser.parse_args()
    with exclusive(args.root / "teacher"):
        build(args)


if __name__ == "__main__":
    main()
