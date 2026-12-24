"""Offline unit tests for app.experiments.full_corpus_baseline."""
from __future__ import annotations

from datetime import datetime, timezone
import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from zipfile import ZipFile

from app.experiments import full_corpus_baseline as fcb


def _make_epub(path: Path, *, title: str, chapters: list[tuple[str, str]]) -> None:
    manifest_items = "\n".join(
        f'<item id="c{i}" href="{href}" media-type="application/xhtml+xml"/>'
        for i, (href, _) in enumerate(chapters, 1)
    )
    spine_items = "\n".join(f'<itemref idref="c{i}"/>' for i in range(1, len(chapters) + 1))
    opf = (
        '<?xml version="1.0" encoding="utf-8"?>'
        '<package xmlns="http://www.idpf.org/2007/opf" version="2.0">'
        '<metadata xmlns:dc="http://purl.org/dc/elements/1.1/">'
        f"<dc:title>{title}</dc:title></metadata>"
        f"<manifest>{manifest_items}</manifest>"
        f"<spine>{spine_items}</spine>"
        "</package>"
    )
    container = (
        '<?xml version="1.0"?>'
        '<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">'
        '<rootfiles><rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/>'
        "</rootfiles></container>"
    )
    with ZipFile(path, "w") as zf:
        zf.writestr("META-INF/container.xml", container)
        zf.writestr("OEBPS/content.opf", opf)
        for href, body in chapters:
            zf.writestr(f"OEBPS/{href}", f"<html><body>{body}</body></html>")


def test_load_corpus_prompt_is_corpus_agnostic_and_deterministic(tmp_path: Path) -> None:
    _make_epub(
        tmp_path / "b_second.epub",
        title="Second Book",
        chapters=[("ch2.xhtml", "<p>Chapter two text.</p>"), ("ch1.xhtml", "<p>Chapter one text.</p>")],
    )
    (tmp_path / "a_notes.txt").write_text("Intro notes paragraph.", encoding="utf-8")

    prompt1, summary1 = fcb.load_corpus_prompt(tmp_path)
    prompt2, summary2 = fcb.load_corpus_prompt(tmp_path)

    assert prompt1 == prompt2
    assert summary1["system_prompt_sha256"] == summary2["system_prompt_sha256"]
    assert summary1["document_count"] == 2
    assert [doc["title"] for doc in summary1["documents"]] == ["a_notes", "Second Book"]
    # Spine order (ch2 before ch1) must be preserved
    assert prompt1.index("Chapter two text.") < prompt1.index("Chapter one text.")
    assert "=== DOCUMENT: Second Book ===" in prompt1


def test_build_ollama_payload_keeps_model_default_temperature_when_none() -> None:
    payload = fcb.build_ollama_payload(
        "What happened?",
        system_prompt="SYS",
        model="qwen4:35b-a3b",
        num_ctx=900096,
        think="low",
        keep_alive=-1,
        temperature=None,
        user_prompt_prefix=fcb.DEFAULT_USER_PROMPT_PREFIX,
    )
    assert payload["model"] == "qwen4:35b-a3b"
    assert payload["think"] == "low"
    assert payload["keep_alive"] == -1
    assert payload["stream"] is True
    assert payload["options"] == {"num_ctx": 900096}
    assert "temperature" not in payload["options"]
    assert payload["messages"] == [
        {"role": "system", "content": "SYS"},
        {"role": "user", "content": f"{fcb.DEFAULT_USER_PROMPT_PREFIX}\n\nQuestion: What happened?"},
    ]


def test_trace_input_summary_excludes_raw_corpus_text(tmp_path: Path) -> None:
    (tmp_path / "doc.txt").write_text("SECRET_RAW_BODY_TEXT " * 50, encoding="utf-8")
    _, summary = fcb.load_corpus_prompt(tmp_path)
    trace_input = fcb._trace_input_summary(
        "Who is mentioned?",
        system_instruction=fcb.DEFAULT_SYSTEM_INSTRUCTION,
        corpus_summary=summary,
    )
    serialized = json.dumps(trace_input)
    assert "SECRET_RAW_BODY_TEXT" not in serialized
    assert trace_input["corpus"]["system_prompt_sha256"] == summary["system_prompt_sha256"]
    assert trace_input["question"] == "Who is mentioned?"


def test_run_filters_dataset_and_item_and_runs_sequentially(tmp_path: Path) -> None:
    corpus_dir = tmp_path / "books"
    corpus_dir.mkdir()
    (corpus_dir / "book1.txt").write_text("Alpha met Beta in the harbor.", encoding="utf-8")
    plan_path = tmp_path / "plan.json"
    plan_path.write_text(
        json.dumps({
            "variant_label": "test-qwen4",
            "datasets": ["ds1", "ds2"],
            "model": {
                "model": "qwen4:35b-a3b",
                "ollama_url": "http://127.0.0.1:11436",
                "num_ctx": 900096,
                "kv_cache_type": "q8_0",
                "think": "low",
                "temperature": None,
                "keep_alive": -1,
            },
            "correctness_evaluator": "answer_correctness_v2",
        }),
        encoding="utf-8",
    )

    items = [
        SimpleNamespace(id="item-1", input={"question": "Where did Alpha meet Beta?"},
                        expected_output={"answer": "In the harbor."}, metadata={}),
        SimpleNamespace(id="item-2", input={"question": "Unused item?"},
                        expected_output={"answer": "Unused."}, metadata={}),
    ]
    fake_dataset = SimpleNamespace(id="ds-id-1", name="ds1", items=items)
    seen_concurrency: list[int] = []
    seen_run_names: list[str] = []
    seen_names: list[str] = []

    class FakeClient:
        def flush(self) -> None:
            return None

        def run_experiment(self, **kwargs):
            seen_concurrency.append(kwargs["max_concurrency"])
            seen_run_names.append(kwargs["run_name"])
            seen_names.append(kwargs["name"])
            item_results = []
            for item in kwargs["data"]:
                out = kwargs["task"](item=item)
                scores = [ev(input=item.input, output=out, expected_output=item.expected_output)
                          for ev in kwargs["evaluators"]]
                item_results.append(SimpleNamespace(
                    item=item, trace_id=f"trace-{item.id}", output=out, evaluations=scores
                ))
            return SimpleNamespace(
                dataset_run_id="run-1",
                dataset_run_url="http://127.0.0.1:28420/project/p/datasets/ds-id-1/runs/run-1",
                item_results=item_results,
            )

    fake_reply = {
        "message": {"role": "assistant", "content": "In the harbor.", "thinking": "Checked text."},
        "prompt_eval_count": 123,
        "eval_count": 5,
        "total_duration": 2_000_000_000,
        "prompt_eval_duration": 500_000_000,
        "eval_duration": 1_500_000_000,
    }
    fake_managed = {
        "answer_correctness_v2": {
            "id": "eval-1",
            "version": 2,
            "prompt": [{"role": "user", "content": "{question}"}],
            "model_config": {"model": "qwen3:8b"},
        }
    }
    out_dir = tmp_path / "out"

    with (
        patch.object(fcb, "_client", return_value=FakeClient()),
        patch.object(fcb, "_dataset_for", return_value=(fake_dataset, datetime(2026, 12, 24, tzinfo=timezone.utc))),
        patch.object(fcb, "load_managed_evaluators", return_value=fake_managed),
        patch.object(fcb, "_ollama_stream_chat", return_value=fake_reply),
        patch.object(fcb, "correctness", return_value={"name": "answer_correctness_v2", "value": 1.0, "comment": "ok"}),
        patch.object(fcb, "_flush_client", return_value={}),
        patch.object(fcb, "_verify_trace_upload", return_value=None),
        patch.object(fcb, "_verify_observations", return_value=None),
        patch.object(fcb, "source_manifest", return_value={"git_rev": "test"}),
        patch.object(fcb, "use_client"),
        patch.object(fcb, "observation"),
        patch.object(fcb, "trace_scope"),
        patch.object(fcb, "update"),
    ):
        summary = fcb.run(
            plan_path,
            output_dir=out_dir,
            datasets_override=["ds1"],
            item_ids=["item-1"],
            corpus_dir_override=corpus_dir,
        )

    assert seen_concurrency == [1]
    assert all("--long-context-without-rag" in name for name in seen_run_names)
    assert all("--long-context-without-rag" in name for name in seen_names)
    assert summary["status"] == "completed"
    assert summary["datasets"]["ds1"]["item_count"] == 1
    assert summary["datasets"]["ds1"]["mean_correctness"] == 1.0
    assert (out_dir / "manifest.json").is_file()
    assert (out_dir / "summary.json").is_file()
