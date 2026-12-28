"""Run a full-corpus, no-RAG long-context baseline on configured Langfuse datasets."""
from __future__ import annotations

import argparse
from functools import partial
import hashlib
from html.parser import HTMLParser
import json
import os
from pathlib import Path
import re
import time
from typing import Any
from urllib.parse import unquote
import uuid
from xml.etree import ElementTree
from zipfile import ZipFile

import requests

from app.corpus_config import corpus_config, corpus_data_dir
from app.evaluation.judges import correctness
from app.evaluation.specs import CORRECTNESS_SPECS, DEFAULT_CORRECTNESS
from app.experiments.datasets import _dataset_for, _item_question
from app.experiments.metadata import _jsonable
from app.experiments.telemetry import _client, _flush_client, _verify_trace_upload
from app.identity import dataset_snapshot, source_manifest
from app.observability import observation, trace_scope, update, use_client
from app.prompt_assets import ManagedJudgePrompt, load_managed_evaluators
from app.ttft import (experiment_throughput_evaluator, experiment_throughput_run_evaluator,
                      experiment_ttft_evaluator, experiment_ttft_run_evaluator,
                      finalize_experiment_result, measure_generation, summarize_throughput,
                      summarize_ttft, ttft_request)


DEFAULT_PLAN = Path(__file__).resolve().parents[2] / "docs/experiments/full-corpus-qwen4-baseline.json"
DEFAULT_SYSTEM_INSTRUCTION = (
    "You are a helpful assistant. Answer the user's questions accurately based on the "
    "full corpus provided below. Cite the relevant document title or chapter when helpful. "
    "If the corpus does not contain the answer, say so clearly."
)
DEFAULT_USER_PROMPT_PREFIX = (
    "Answer concisely using only the provided corpus; if the question is unrelated to or "
    "unsupported by the corpus, clearly abstain and state that the corpus does not contain the answer."
)


class _TextExtractor(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.parts: list[str] = []
        self.skip = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in ("script", "style"):
            self.skip = True

    def handle_endtag(self, tag: str) -> None:
        if tag in ("script", "style"):
            self.skip = False
        elif tag in ("p", "div", "br", "h1", "h2", "h3", "h4", "h5", "h6", "li", "blockquote"):
            self.parts.append("\n")

    def handle_data(self, data: str) -> None:
        if not self.skip:
            self.parts.append(data)


def extract_epub_text(epub_path: Path) -> tuple[str, str]:
    """Extract clean document text in OPF spine order."""
    title = epub_path.stem
    sections: list[str] = []
    with ZipFile(epub_path) as archive:
        container = ElementTree.fromstring(archive.read("META-INF/container.xml"))
        opf_path = container.find(".//{*}rootfile").attrib["full-path"]
        opf = ElementTree.fromstring(archive.read(opf_path))
        title_el = opf.find(".//{*}metadata/{*}title")
        if title_el is not None and title_el.text and title_el.text.strip():
            title = title_el.text.strip()
        base = os.path.dirname(opf_path)
        manifest = {
            item.attrib["id"]: unquote(item.attrib["href"])
            for item in opf.findall("./{*}manifest/{*}item")
        }
        names = set(archive.namelist())
        for itemref in opf.findall("./{*}spine/{*}itemref"):
            href = manifest.get(itemref.attrib["idref"], "")
            full = os.path.normpath(os.path.join(base, href)) if base else href
            if full not in names:
                continue
            raw = archive.read(full).decode("utf-8", errors="ignore")
            parser = _TextExtractor()
            parser.feed(raw)
            text = re.sub(r"[ \t]+", " ", "".join(parser.parts))
            text = re.sub(r"\n{3,}", "\n\n", text).strip()
            if text:
                sections.append(text)
    return title, "\n\n".join(sections)


def load_corpus_prompt(
    corpus_dir: Path,
    *,
    system_instruction: str = DEFAULT_SYSTEM_INSTRUCTION,
) -> tuple[str, dict[str, Any]]:
    """Build a deterministic, corpus-agnostic system prompt containing all corpus documents."""
    docs: list[dict[str, Any]] = []
    chunks: list[str] = []
    for path in sorted(corpus_dir.iterdir()):
        if not path.is_file():
            continue
        suffix = path.suffix.lower()
        if suffix == ".epub":
            title, text = extract_epub_text(path)
        elif suffix in (".txt", ".md"):
            title = path.stem
            text = path.read_text(encoding="utf-8", errors="ignore").strip()
        else:
            continue
        if not text:
            continue
        docs.append({
            "file": path.name,
            "title": title,
            "words": len(text.split()),
            "chars": len(text),
            "sha256": hashlib.sha256(text.encode("utf-8")).hexdigest(),
        })
        chunks.append(f"=== DOCUMENT: {title} ===\n\n{text}\n\n=== END DOCUMENT: {title} ===")
    if not chunks:
        raise ValueError(f"no readable corpus documents found in {corpus_dir}")
    system_prompt = f"{system_instruction}\n\n" + "\n\n".join(chunks)
    corpus_summary = {
        "corpus_dir": str(corpus_dir),
        "document_count": len(docs),
        "total_words": sum(doc["words"] for doc in docs),
        "total_chars": len(system_prompt),
        "system_prompt_sha256": hashlib.sha256(system_prompt.encode("utf-8")).hexdigest(),
        "documents": docs,
    }
    return system_prompt, corpus_summary


def format_user_message(question: str, *, user_prompt_prefix: str | None = None) -> str:
    cleaned = question.strip()
    if not cleaned:
        raise ValueError("question must not be empty")
    prefix = (user_prompt_prefix or "").strip()
    return f"{prefix}\n\nQuestion: {cleaned}" if prefix else cleaned


def build_ollama_payload(
    question: str,
    *,
    system_prompt: str,
    model: str,
    num_ctx: int,
    think: Any,
    keep_alive: int | str = -1,
    temperature: float | None = None,
    num_predict: int | None = None,
    user_prompt_prefix: str | None = None,
) -> dict[str, Any]:
    """Construct the Ollama /api/chat payload keeping the system prefix byte-identical."""
    user_content = format_user_message(question, user_prompt_prefix=user_prompt_prefix)
    options: dict[str, Any] = {"num_ctx": int(num_ctx)}
    if temperature is not None:
        options["temperature"] = temperature
    if num_predict is not None:
        options["num_predict"] = int(num_predict)
    normalized_think: Any = False if think in (False, "false", "off") else think
    return {
        "model": model,
        "think": normalized_think,
        "stream": True,
        "keep_alive": keep_alive,
        "options": options,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_content},
        ],
    }


def _ollama_stream_chat(ollama_url: str, payload: dict[str, Any], *, read_timeout: int = 1800,
                        on_content: Any = None) -> dict[str, Any]:
    response = requests.post(
        f"{ollama_url.rstrip('/')}/api/chat",
        json=payload,
        timeout=(10, read_timeout),
        stream=True,
    )
    response.raise_for_status()
    answer_parts: list[str] = []
    thinking_parts: list[str] = []
    final_chunk: dict[str, Any] = {}
    for line in response.iter_lines(decode_unicode=True):
        if not line:
            continue
        chunk = json.loads(line)
        if chunk.get("error"):
            raise RuntimeError(str(chunk["error"]))
        msg = chunk.get("message") or {}
        if msg.get("thinking"):
            thinking_parts.append(str(msg["thinking"]))
        if msg.get("content"):
            content = str(msg["content"])
            answer_parts.append(content)
            if on_content is not None:
                try:
                    on_content(content, streamed=True)
                except Exception:
                    pass
        if chunk.get("done"):
            final_chunk = chunk
    result = dict(final_chunk)
    result["message"] = {
        "role": "assistant",
        "content": "".join(answer_parts),
        "thinking": "".join(thinking_parts),
    }
    return result


def _usage(reply: dict[str, Any], model: str) -> dict[str, Any]:
    incoming = int(reply.get("prompt_eval_count") or 0)
    outgoing = int(reply.get("eval_count") or 0)
    usage: dict[str, Any] = {
        "provider": "ollama",
        "model": model,
        "input_tokens": incoming,
        "output_tokens": outgoing,
        "total_tokens": incoming + outgoing,
    }
    for key, out_key in (
        ("total_duration", "total_ms"),
        ("load_duration", "load_ms"),
        ("prompt_eval_duration", "prompt_eval_ms"),
        ("eval_duration", "eval_ms"),
    ):
        if reply.get(key) is not None:
            usage[out_key] = round(int(reply[key] or 0) / 1_000_000, 1)
    eval_duration_ns = int(reply.get("eval_duration") or 0)
    if outgoing > 0 and eval_duration_ns > 0:
        usage["decode_tokens_per_second"] = round(outgoing * 1_000_000_000 / eval_duration_ns, 4)
    return usage


def _trace_input_summary(
    question: str,
    *,
    system_instruction: str,
    corpus_summary: dict[str, Any],
    user_prompt_prefix: str | None = None,
) -> dict[str, Any]:
    """Compact trace input so Langfuse stores corpus fingerprints instead of repeating multi-MB text."""
    return {
        "system_instruction": system_instruction,
        "corpus": {
            "document_count": corpus_summary["document_count"],
            "total_words": corpus_summary["total_words"],
            "total_chars": corpus_summary["total_chars"],
            "system_prompt_sha256": corpus_summary["system_prompt_sha256"],
            "documents": [
                {"title": doc["title"], "words": doc["words"], "chars": doc["chars"]}
                for doc in corpus_summary["documents"]
            ],
        },
        "user_message": format_user_message(question, user_prompt_prefix=user_prompt_prefix),
        "question": question.strip(),
    }


def _answer(
    question: str,
    *,
    system_prompt: str,
    system_instruction: str,
    corpus_summary: dict[str, Any],
    model_config: dict[str, Any],
    ollama_url: str,
    client: Any,
    user_prompt_prefix: str | None = None,
) -> dict[str, Any]:
    payload = build_ollama_payload(
        question,
        system_prompt=system_prompt,
        model=model_config["model"],
        num_ctx=model_config["num_ctx"],
        think=model_config.get("think", "low"),
        keep_alive=model_config.get("keep_alive", -1),
        temperature=model_config.get("temperature"),
        num_predict=model_config.get("num_predict"),
        user_prompt_prefix=user_prompt_prefix,
    )
    trace_input = _trace_input_summary(
        question,
        system_instruction=system_instruction,
        corpus_summary=corpus_summary,
        user_prompt_prefix=user_prompt_prefix,
    )
    started = time.perf_counter()
    initial_metadata = {
        "provider": "ollama",
        "ollama_url": ollama_url,
        "num_ctx": model_config["num_ctx"],
        "kv_cache_type": model_config.get("kv_cache_type", "q8_0"),
        "think": model_config.get("think", "low"),
        "temperature": model_config.get("temperature", "model_default"),
        "retrieval": False,
        "tool_count": 0,
        "full_corpus_context": True,
    }
    with use_client(client), observation(
        "full corpus model answer",
        as_type="generation",
        model=model_config["model"],
        input=trace_input,
        metadata=initial_metadata,
    ) as generation, measure_generation(
        generation, "full corpus model answer", metadata=initial_metadata
    ) as generation_measurement:
        try:
            reply = _ollama_stream_chat(
                ollama_url,
                payload,
                read_timeout=int(model_config.get("read_timeout_seconds", 1800)),
                on_content=generation_measurement.on_content if generation_measurement is not None else None,
            )
            if generation_measurement is not None:
                generation_measurement.finish(reply)
            msg = reply.get("message") or {}
            answer = str(msg.get("content") or "").strip()
            thinking = str(msg.get("thinking") or "").strip()
            if not answer:
                raise ValueError("model returned an empty answer")
            usage = _usage(reply, model_config["model"])
            latency = round(time.perf_counter() - started, 4)
            metadata = {
                "latency_seconds": latency,
                "thinking_chars": len(thinking),
                **usage,
            }
            if generation_measurement is not None:
                metadata = generation_measurement.metadata(metadata)
            update(
                generation,
                output=answer,
                usage_details={
                    "input": usage["input_tokens"],
                    "output": usage["output_tokens"],
                    "total": usage["total_tokens"],
                },
                metadata=metadata,
            )
            return {
                "answer": answer,
                "latency_seconds": latency,
                "usage": usage,
                "thinking_chars": len(thinking),
            }
        except Exception as exc:
            latency = round(time.perf_counter() - started, 4)
            if generation_measurement is not None:
                generation_measurement.fail(exc)
                generation_measurement.close()
            metadata = {"latency_seconds": latency}
            if generation_measurement is not None:
                metadata = generation_measurement.metadata(metadata)
            update(
                generation,
                level="ERROR",
                status_message=f"{type(exc).__name__}: {exc}",
                metadata=metadata,
            )
            return {
                "answer": "",
                "error": f"{type(exc).__name__}: {exc}",
                "latency_seconds": latency,
            }


def _verify_observations(client: Any, trace_id: str, evaluator_name: str) -> str | None:
    required = {"full corpus model answer", evaluator_name}
    for attempt in range(5):
        names: set[str] = set()
        try:
            cursor = None
            seen_cursors: set[str] = set()
            while True:
                page = client.api.observations.get_many(trace_id=trace_id, limit=100, cursor=cursor)
                names.update(item.name for item in page.data or [])
                cursor = page.meta.cursor if page.meta else None
                if not cursor or cursor in seen_cursors:
                    break
                seen_cursors.add(cursor)
            if required <= names:
                return None
        except Exception as exc:
            if attempt == 4:
                return f"observation lookup failed: {type(exc).__name__}: {exc}"
        if attempt < 4:
            time.sleep(0.5)
    return f"missing observations: {sorted(required - names)}"


def run(
    plan_path: Path,
    *,
    output_dir: Path | None = None,
    datasets_override: list[str] | None = None,
    item_ids: list[str] | None = None,
    corpus_dir_override: Path | None = None,
    ollama_url_override: str | None = None,
) -> dict[str, Any]:
    plan = json.loads(plan_path.read_text(encoding="utf-8"))
    datasets = datasets_override or plan["datasets"]
    if not datasets or len(set(datasets)) != len(datasets):
        raise ValueError("datasets must be a non-empty list of distinct dataset names")
    if item_ids and len(datasets) != 1:
        raise ValueError("--item-id requires selecting a single --dataset")

    model_config = dict(plan["model"])
    ollama_url = (
        ollama_url_override
        or os.getenv("OLLAMA_URL")
        or model_config.get("ollama_url")
        or "http://127.0.0.1:11436"
    ).rstrip("/")
    system_instruction = str(plan.get("system_instruction") or DEFAULT_SYSTEM_INSTRUCTION)
    user_prompt_prefix = (
        plan.get("user_prompt_prefix")
        if "user_prompt_prefix" in plan
        else DEFAULT_USER_PROMPT_PREFIX
    )
    corpus_dir = (corpus_dir_override or corpus_config().books).resolve()
    system_prompt, corpus_summary = load_corpus_prompt(corpus_dir, system_instruction=system_instruction)

    evaluator_name = plan.get("correctness_evaluator", DEFAULT_CORRECTNESS)
    if evaluator_name not in CORRECTNESS_SPECS:
        raise ValueError(f"unknown correctness evaluator: {evaluator_name}")
    managed = load_managed_evaluators()
    evaluator = managed[evaluator_name]
    evaluator_id = hashlib.sha256(
        json.dumps({"name": evaluator_name, "asset": evaluator}, sort_keys=True, default=str).encode()
    ).hexdigest()

    execution_id = str(uuid.uuid4())
    destination = output_dir or corpus_data_dir() / "full-corpus-baseline" / execution_id
    destination.mkdir(parents=True, exist_ok=False)
    source = source_manifest(str(Path(__file__).resolve().parents[2]))
    manifest = {
        "execution_id": execution_id,
        "mode": "full-corpus-no-rag",
        "corpus_id": corpus_config().id,
        "datasets": datasets,
        "selected_item_ids": item_ids,
        "system_instruction": system_instruction,
        "user_prompt_prefix": user_prompt_prefix,
        "corpus_summary": corpus_summary,
        "model_config": {**model_config, "ollama_url": ollama_url},
        "correctness_evaluator": evaluator_name,
        "managed_evaluator": evaluator,
        "evaluator_id": evaluator_id,
        "source_manifest": source,
    }
    (destination / "manifest.json").write_text(
        json.dumps(manifest, indent=2, ensure_ascii=False, default=str), encoding="utf-8"
    )

    client = _client()
    summary: dict[str, Any] = {
        "execution_id": execution_id,
        "manifest": str(destination / "manifest.json"),
        "corpus_summary": corpus_summary,
        "datasets": {},
    }
    variant_slug = re.sub(r"[^A-Za-z0-9._-]+", "-", str(plan.get("variant_label") or model_config["model"])).strip("-")
    try:
        for dataset_name in datasets:
            dataset, version = _dataset_for({"dataset_name": dataset_name}, client)
            all_items = list(dataset.items)
            if not all_items:
                raise ValueError(f"dataset {dataset_name!r} is empty")
            if item_ids:
                missing = sorted(set(item_ids) - {item.id for item in all_items})
                if missing:
                    raise ValueError(f"item_ids not present in pinned dataset version: {missing}")
                items = [item for item in all_items if item.id in set(item_ids)]
            else:
                items = all_items
            snapshot = dataset_snapshot(
                [
                    {
                        "id": item.id,
                        "input": item.input,
                        "expected_output": item.expected_output,
                        "metadata": item.metadata,
                    }
                    for item in all_items
                ],
                dataset_id=dataset.id,
                dataset_name=dataset.name,
                version=version,
            )
            run_name = f"{variant_slug}--long-context-without-rag-{execution_id[:8]}-{dataset_name.replace(' ', '-')}"

            def _task(*, item: Any, **_kwargs: Any) -> dict[str, Any]:
                question = str(_item_question(item) or "")
                with trace_scope(
                    metadata={
                        "execution_id": execution_id,
                        "dataset_item_id": item.id,
                        "dataset_version": version.isoformat(),
                        "experiment_run": run_name,
                        "baseline_mode": "full-corpus-no-rag",
                        "agent_model": model_config["model"],
                        "num_ctx": str(model_config["num_ctx"]),
                        "kv_cache_type": str(model_config.get("kv_cache_type", "q8_0")),
                        "think": str(model_config.get("think", "low")),
                    },
                    tags=["--long-context-without-rag", "full-corpus", "no-rag", f"model:{model_config['model']}"],
                ):
                    return _answer(
                        question,
                        system_prompt=system_prompt,
                        system_instruction=system_instruction,
                        corpus_summary=corpus_summary,
                        model_config=model_config,
                        ollama_url=ollama_url,
                        client=client,
                        user_prompt_prefix=user_prompt_prefix,
                    )

            def task(*, item: Any, **kwargs: Any) -> dict[str, Any]:
                with ttft_request(clock_start="experiment_task", measurement_streaming=True) as timing:
                    try:
                        result = _task(item=item, **kwargs)
                    except Exception as exc:
                        result = {"error": f"{type(exc).__name__}: {exc}", "answer": "", "citations": []}
                        finalize_experiment_result(result, timing, client)
                        raise
                    return finalize_experiment_result(result, timing, client)

            sdk_flush = client.flush
            client.flush = lambda: None  # type: ignore[method-assign]
            try:
                result = client.run_experiment(
                    name=f"{dataset.name} {variant_slug}--long-context-without-rag",
                    run_name=run_name,
                    description=(
                        f"No retrieval or tools; full corpus in context "
                        f"({model_config['model']}, num_ctx={model_config['num_ctx']}, "
                        f"kv={model_config.get('kv_cache_type', 'q8_0')}, think={model_config.get('think', 'low')})"
                    ),
                    data=items,
                    task=task,
                    evaluators=[
                        partial(
                            correctness,
                            evaluator_id=evaluator_id,
                            langfuse_client=client,
                            spec=CORRECTNESS_SPECS[evaluator_name],
                            managed_prompt=ManagedJudgePrompt(evaluator),
                            evaluator_version=evaluator["version"],
                            managed_evaluator_id=evaluator["id"],
                        ),
                        experiment_ttft_evaluator,
                        experiment_throughput_evaluator,
                    ],
                    run_evaluators=[experiment_ttft_run_evaluator, experiment_throughput_run_evaluator],
                    max_concurrency=1,
                    metadata={
                        "execution_id": execution_id,
                        "baseline_mode": "full-corpus-no-rag",
                        "model": model_config["model"],
                        "provider": "ollama",
                        "num_ctx": model_config["num_ctx"],
                        "kv_cache_type": model_config.get("kv_cache_type", "q8_0"),
                        "think": model_config.get("think", "low"),
                        "temperature": model_config.get("temperature", "model_default"),
                        "corpus_prompt_sha256": corpus_summary["system_prompt_sha256"],
                        "evaluator_id": evaluator_id,
                        "dataset_version": version.isoformat(),
                    },
                    _dataset_version=version,
                )
            finally:
                client.flush = sdk_flush  # type: ignore[method-assign]

            rows = [
                {
                    "item_id": row.item.id,
                    "question": _item_question(row.item),
                    "trace_id": row.trace_id,
                    "output": _jsonable(row.output),
                    "evaluations": [_jsonable(score) for score in row.evaluations],
                }
                for row in result.item_results
            ]
            values = [
                float(score["value"])
                for row in rows
                for score in row["evaluations"]
                if score.get("name") == evaluator_name and isinstance(score.get("value"), (int, float))
            ]
            latencies = [
                float(row["output"]["latency_seconds"])
                for row in rows
                if isinstance(row.get("output"), dict)
                and isinstance(row["output"].get("latency_seconds"), (int, float))
                and not row["output"].get("error")
            ]
            dataset_result = {
                "dataset_id": dataset.id,
                "dataset_version": version.isoformat(),
                "snapshot_sha256": snapshot["sha256"],
                "item_count": len(items),
                "dataset_run_id": result.dataset_run_id,
                "dataset_run_url": result.dataset_run_url,
                "mean_correctness": sum(values) / len(values) if values else None,
                "mean_latency_seconds": round(sum(latencies) / len(latencies), 4) if latencies else None,
                "ttft": summarize_ttft(rows),
                "throughput": summarize_throughput(rows),
                "scored_count": len(values),
                "failed_answer_count": sum(bool((row["output"] or {}).get("error")) for row in rows),
                "evaluation_failure_count": sum(
                    score.get("name") == f"{evaluator_name}_error"
                    for row in rows
                    for score in row["evaluations"]
                ),
                "items": rows,
            }
            path = destination / f"{dataset_name.replace(' ', '-')}.json"
            path.write_text(json.dumps(dataset_result, indent=2, ensure_ascii=False, default=str), encoding="utf-8")
            summary["datasets"][dataset_name] = {
                "results": str(path),
                "run_url": result.dataset_run_url,
                "mean_correctness": dataset_result["mean_correctness"],
                "mean_latency_seconds": dataset_result["mean_latency_seconds"],
                "ttft": dataset_result["ttft"],
                "throughput": dataset_result["throughput"],
                "item_count": len(items),
                "scored_count": len(values),
                "failed_answer_count": dataset_result["failed_answer_count"],
                "evaluation_failure_count": dataset_result["evaluation_failure_count"],
            }

        cleanup = _flush_client(client)
        if cleanup.get("error"):
            raise RuntimeError(cleanup["error"])
        for dataset_name, details in summary["datasets"].items():
            rows = json.loads(Path(details["results"]).read_text(encoding="utf-8"))["items"]
            failures = []
            for row in rows:
                failure = _verify_trace_upload(client, row["trace_id"])
                if failure is None and not (row["output"] or {}).get("error") and any(
                    score.get("name") == evaluator_name for score in row["evaluations"]
                ):
                    failure = _verify_observations(client, row["trace_id"], evaluator_name)
                failures.append(failure)
            failures = [failure for failure in failures if failure]
            if failures:
                raise RuntimeError(f"{dataset_name}: trace upload verification failed: {failures[:3]}")

        summary["status"] = (
            "completed"
            if all(
                details["scored_count"] == details["item_count"]
                and not details["failed_answer_count"]
                and not details["evaluation_failure_count"]
                and details["run_url"]
                for details in summary["datasets"].values()
            )
            else "partial"
        )
        (destination / "summary.json").write_text(
            json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8"
        )
        return summary
    finally:
        if not (destination / "summary.json").exists():
            _flush_client(client)


def cli() -> None:
    parser = argparse.ArgumentParser(
        description="Run a traced full-corpus (no-RAG) baseline on configured Langfuse datasets"
    )
    parser.add_argument("--plan", type=Path, default=DEFAULT_PLAN)
    parser.add_argument("--output-dir", type=Path)
    parser.add_argument("--dataset", action="append", dest="datasets", help="Optional dataset override (repeatable)")
    parser.add_argument("--item-id", action="append", dest="item_ids", help="Optional item ID filter (single dataset)")
    parser.add_argument("--corpus-dir", type=Path, help="Optional corpus documents directory override")
    parser.add_argument("--ollama-url", help="Optional Ollama server URL override")
    args = parser.parse_args()
    print(
        json.dumps(
            run(
                args.plan,
                output_dir=args.output_dir,
                datasets_override=args.datasets,
                item_ids=args.item_ids,
                corpus_dir_override=args.corpus_dir,
                ollama_url_override=args.ollama_url,
            ),
            indent=2,
            ensure_ascii=False,
        )
    )


if __name__ == "__main__":
    cli()
