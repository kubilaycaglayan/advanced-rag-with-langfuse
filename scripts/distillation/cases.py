"""Freeze five validation turns before training for the required generation parity gate."""
import argparse
import re
from pathlib import Path

from scripts.distillation.runtime import digest, save_json, verify_file


def choose(data):
    candidates = [(row, i, message) for row in data["validation"]
                  for i, message in enumerate(row["messages"]) if message["role"] == "assistant"]
    tools = [item for item in candidates if item[2].get("tool_calls")]
    selected, used = [], set()

    def prefix_size(item):
        row, index, _ = item
        return sum(len(m.get("content", "")) for m in row["messages"][:index]), row["teacher_trace"], index

    def add(name, item):
        row, index, message = item
        selected.append({"case": name, "teacher_trace": row["teacher_trace"], "corpus": row["corpus"],
                         "messages": row["messages"][:index], "tools": row["tools"],
                         "expected": message})
        used.add(row["teacher_trace"])

    predicates = [
        ("initial_search", lambda r, i, m: all(x["role"] != "assistant" for x in r["messages"][:i])),
        ("parallel_tools", lambda r, i, m: len(m["tool_calls"]) > 1),
        ("followup_tool", lambda r, i, m: any(x["role"] == "assistant" for x in r["messages"][:i])),
    ]
    for name, predicate in predicates:
        eligible = [item for item in tools if item[0]["teacher_trace"] not in used and predicate(*item)]
        if not eligible:
            raise ValueError(f"Validation set has no distinct question for {name}")
        add(name, min(eligible, key=prefix_size))
    corpora = sorted({row["corpus"] for row in data["validation"]})
    if not corpora:
        raise ValueError("Expected validation examples")
    for number, corpus in enumerate((corpora * 2)[:2], 1):
        eligible = [item for item in candidates if item[0]["corpus"] == corpus
                    and item[0]["teacher_trace"] not in used and not item[2].get("tool_calls")
                    and re.search(r"\[[0-9a-f]{8}\]", item[2]["content"])]
        if not eligible:
            raise ValueError(f"No distinct cited final turn for {corpus}")
        add(f"final_{number}_{corpus}", min(eligible, key=lambda x: (len(x[2]["content"]), prefix_size(x))))
    return selected


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.output.exists():
        raise FileExistsError(args.output)
    source = verify_file(args.dataset)
    payload = {"dataset_sha256": digest(source), "cases": choose(source)}
    save_json(args.output, {"sha256": digest(payload), "payload": payload})
    print(digest(payload), [row["case"] for row in payload["cases"]])


if __name__ == "__main__":
    main()
