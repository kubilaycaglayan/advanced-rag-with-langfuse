"""Collect and replay exact local v2.33 trajectories using only screened questions."""
import argparse
import json
import time
from collections import Counter
from contextlib import contextmanager
from copy import deepcopy
from pathlib import Path
from unittest.mock import patch

from app.agent.latency import compaction_budget_for
from app.answering.execution import execute_question
from app.cache.answers import normalize_layers
from app.cache.intermediate import scope_for, use_cache
from app.context.conversation import _compact
from app.corpus_config import langfuse_project
from app.evaluation.judges import citation_support, correctness
from app.evaluation.specs import ANSWER_CORRECTNESS_V2
from app.models import agent
from app.observability import use_client
from app.prompt_assets import ManagedJudgePrompt, load_managed_evaluators
from scripts.distillation.benchmark import warm_pipeline
from scripts.distillation.holdout import Screen
from scripts.distillation.local import measured, teacher_run
from scripts.distillation.runtime import (
    check_resources,
    digest,
    exclusive,
    save_json,
    verify_file,
)
from scripts.distillation.trajectories import (
    FILTER_REVISION,
    clean,
    independent_batch,
    quality_error,
)


@contextmanager
def capture():
    """Freeze requests after compaction and responses before the tool dispatcher mutates IDs."""
    turns = []
    record_request = agent.record_request
    record_usage = agent._record_agent_usage

    def request(payload, messages, settings, endpoint):
        if endpoint != "ollama" or payload["model"] != "qwen4:35b-a3b" or payload["think"]:
            raise ValueError("Unexpected provider in teacher capture")
        turns.append({"request": deepcopy(payload)})
        record_request(payload, messages, settings, endpoint)

    def response(state, reply, purpose):
        turns[-1].update(response=deepcopy(reply), purpose=purpose)
        return record_usage(state, reply, purpose)

    with patch.object(agent, "record_request", request), patch.object(agent, "_record_agent_usage", response):
        yield turns


def answer(run, row, session):
    collection = run.index["collection"]
    scope = scope_for(run, collection, langfuse_project())
    with use_cache("bypass", normalize_layers(None), scope):
        result = execute_question(row["question"], run, collection, question_id=row["trace"], run_id=session)
    if result.get("metrics_completeness_errors"):
        raise RuntimeError(result["metrics_completeness_errors"])
    fields = ("answer", "passage_ids", "citations", "evidence", "agent_trace", "agent_usage",
              "agent_stopped", "latency_seconds", "pipeline_id")
    return {key: result[key] for key in fields}


def evaluate(client, trace_id, row, output, evaluators):
    facts = row["required_facts"] or ["The sources do not supply the requested information."]
    expected = {"answer": " ".join(facts), "required_facts": facts}
    results = []
    for name, judge in (("answer_correctness_v2", correctness), ("citation_support_v1", citation_support)):
        definition = evaluators[name]
        score = judge(input={"question": row["question"]}, output=output, expected_output=expected,
                      spec=ANSWER_CORRECTNESS_V2, langfuse_client=client,
                      evaluator_version=definition["version"], managed_evaluator_id=definition["id"],
                      managed_prompt=ManagedJudgePrompt(definition))
        if score["name"].endswith("_error"):
            raise RuntimeError(score["comment"])
        client.create_score(trace_id=trace_id, name=score["name"], value=score["value"],
                            data_type=score.get("data_type", "NUMERIC"), comment=score["comment"],
                            metadata=score.get("metadata"))
        results.append(score)
    return results


class ReplayMismatch(Exception):
    pass


def replay(run, row, session, batch, original):
    """Script only the assistant responses. All search and finalization go through the live graph."""
    prefix = []

    def scripted(messages, tools, settings, *, compact=True, **kwargs):
        if not tools or len(prefix) >= len(batch):
            raise ReplayMismatch
        if compact:
            _compact(messages, budget=compaction_budget_for(settings))
        message = deepcopy(batch[len(prefix)])
        request = {"messages": deepcopy(messages), "tools": deepcopy(tools)}
        reply = {"message": deepcopy(message)}
        prefix.append({"request": request, "response": reply, "purpose": "tool selection and answer"})
        return {"message": message}

    try:
        with patch.object(agent, "_agent_chat", scripted):
            result = answer(run, row, session)
    except ReplayMismatch:
        return None
    if len(prefix) != len(batch):
        return None
    if any(result[key] != original[key] for key in ("answer", "passage_ids", "citations", "evidence")):
        return None
    example, error = clean(prefix, result)
    if error:
        return None
    return example


def collect_one(run, client, row, session, evaluators):
    identity = {"generation_trace": row["trace"], "pipeline_id": run.pipeline_id, "kind": row["kind"],
                "question": row["question"], "corpus": row["corpus"]}
    with measured(client, session, "teacher", identity) as span, use_client(client):
        with capture() as turns:
            output = answer(run, row, session)
        if len(turns) != output["agent_usage"].get("calls", 0):
            raise RuntimeError("Incomplete teacher request log")
        evaluations = evaluate(client, span.trace_id, row, output, evaluators)
        scores = {item["name"]: item["value"] for item in evaluations}
        error = quality_error(row, output, scores)
        example = None
        if not error:
            example, error = clean(turns, output)
        batch = independent_batch(example) if example else None
        merged = None
        if batch:
            with client.start_as_current_observation(name="live index replay", as_type="span") as span_replay:
                merged = replay(run, row, session, batch, output)
                span_replay.update(output={"identical_answer_and_evidence": merged is not None})
        summary = {"trace": span.trace_id, "scores": scores, "rejection": error, "turns": len(turns),
                   "proposed_merge": bool(batch), "merged": bool(merged),
                   "wall_seconds": output["latency_seconds"]}
        span.update(output=summary)
        client.create_score(trace_id=span.trace_id, name="trajectory_accepted", data_type="NUMERIC",
                            value=int(error is None))
    return {"summary": summary, "source": row, "turns": turns, "output": output,
            "evaluations": evaluations, "example": merged or example, "filter_revision": FILTER_REVISION}


def recheck_filter(run, client, row, session, result):
    """Audit a previously rejected record when a deterministic filter correction now accepts it."""
    if not result["summary"]["rejection"] or result.get("filter_revision", 1) >= FILTER_REVISION:
        return False
    scores = {item["name"]: item["value"] for item in result["evaluations"]}
    if quality_error(row, result["output"], scores):
        return False
    example, error = clean(result["turns"], result["output"])
    if error:
        return False
    previous = deepcopy(result["summary"])
    inputs = {"teacher_trace": previous["trace"], "previous_rejection": previous["rejection"],
              "raw_sha256": digest([result["turns"], result["output"], result["evaluations"]]),
              "filter_revision": FILTER_REVISION}
    with measured(client, session, "filter recheck", inputs) as span, use_client(client):
        batch = independent_batch(example)
        merged = replay(run, row, session, batch, result["output"]) if batch else None
        summary = {"rejection": None, "proposed_merge": bool(batch), "merged": bool(merged),
                   "filter_recheck_trace": span.trace_id}
        span.update(output=summary)
        client.create_score(trace_id=span.trace_id, name="trajectory_accepted", value=1,
                            data_type="NUMERIC", metadata={"teacher_trace": previous["trace"]})
    result.setdefault("filter_history", []).append({**inputs, "trace": span.trace_id, "summary": previous})
    result["summary"].update(summary)
    result["example"] = merged or example
    result["example_sha256"] = digest(result["example"])
    result["filter_revision"] = FILTER_REVISION
    return True


def collect(args):
    run, client = teacher_run()
    source = verify_file(args.screen)
    rows = [row for row in source["questions"] if row["corpus"] == run.corpus_id
            and (not args.kind or row["kind"] == args.kind)]
    if not rows or any(row["checksum"] != run.corpus_checksum for row in rows):
        raise ValueError("Question set does not match the active corpus")
    gate = Screen(args.root / "holdout.json", run.config.embedding_model)
    checks, _ = gate.check([row["question"] for row in rows])
    if gate.signature != source["holdout"] or not all(check["pass"] for check in checks):
        raise ValueError("Leakage verification failed before teacher execution")
    evaluators = load_managed_evaluators()
    for name in ("answer_correctness_v2", "citation_support_v1"):
        if evaluators[name]["model_config"]["model"] != "qwen3:8b":
            raise ValueError("Unexpected local evaluator")
    session = f"v233-teacher-{run.corpus_id}-{args.screen.stem}"
    if args.kind:
        session += "-" + args.kind
    target = args.root / "teacher" / run.corpus_id
    check_resources(args.root)
    warm_pipeline(run)
    counts = Counter()
    for index, row in enumerate(rows[:args.through], 1):
        path = target / (row["trace"] + ".json")
        if path.exists():
            result = json.loads(path.read_text())
            if result["source"] != row or result["output"]["pipeline_id"] != run.pipeline_id:
                raise ValueError(f"Resume source mismatch for {path}")
            if recheck_filter(run, client, row, session, result):
                save_json(path, result)
                print(json.dumps({"filter_recheck": result["summary"]}), flush=True)
        else:
            stats = check_resources(args.root)
            start = time.monotonic()
            result = collect_one(run, client, row, session, evaluators)
            result["holdout"] = gate.signature
            result["example_sha256"] = digest(result["example"])
            save_json(path, result)
            print(json.dumps({"index": index, "kind": row["kind"], **result["summary"],
                              "elapsed": round(time.monotonic() - start, 2), "resources": stats}), flush=True)
        counts[result["summary"]["rejection"] or "accepted"] += 1
    print(json.dumps({"session": session, "totals": counts}))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path("/distill"))
    parser.add_argument("--screen", type=Path, required=True)
    parser.add_argument("--through", type=int)
    parser.add_argument("--kind", help="Collect one question family during a targeted pilot")
    args = parser.parse_args()
    if args.through is not None and args.through < 1:
        parser.error("Expected a positive limit")
    with exclusive(args.root / "teacher"):
        collect(args)


if __name__ == "__main__":
    main()
