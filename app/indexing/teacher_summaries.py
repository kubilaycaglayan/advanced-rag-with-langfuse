"""Corpus-agnostic hierarchical summary extractor using the frozen teacher KV prefix."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
from typing import Any

from app.entity_cards.contract import VALIDATION_VERSION
from app.entity_cards.teacher_extract import (
    DEFAULT_LLAMA_SERVER_URL,
    DEFAULT_SLOT_FILENAME,
    DEFAULT_TEACHER_MODEL,
    LlamaServerClient,
    corpus_system_prefix,
    run_ledger_call,
    write_json,
    _require_str,
    _validate_quote,
)
from app.entity_cards.teacher_ground import ground_quote
from app.entity_cards.validation import IncompleteWindow, source_inventory
from app.identity import canonical_json
from app.indexing.teacher_timeline import list_corpus_documents

QUOTE_MATCH_GATE = 0.90
SCENE_COLLECTION_PREFIX = "teacher_scenes"

SUMMARY_USER_PROMPT = """Extract hierarchical quote-grounded summaries for the target document using ONLY the provided corpus.
Return valid JSON matching this schema and nothing else:
{
  "id": "document-id",
  "title": "document title",
  "summary": "document-level summary",
  "quote": "exact 8-25 word verbatim quote from the corpus",
  "main_plotline": {"title": "string", "summary": "string", "quote": "exact 8-25 word verbatim quote"},
  "subplots": [{"title": "string", "summary": "string", "quote": "exact 8-25 word verbatim quote"}],
  "reversals": [
    {
      "kind": "false_premise_disproven|dismissed_truth_confirmed",
      "title": "string",
      "premise": "string",
      "held_by": "string",
      "reality": "string",
      "premise_quote": "exact 8-25 word verbatim quote",
      "resolution_quote": "exact 8-25 word verbatim quote"
    }
  ],
  "chapters": [
    {
      "id": "chapter-id",
      "title": "chapter or section title",
      "summary": "chapter summary",
      "quote": "exact 8-25 word verbatim quote",
      "scenes": [
        {
          "id": "scene-id",
          "title": "scene title",
          "summary": "scene summary naming who does what",
          "quote": "exact 8-25 word verbatim quote"
        }
      ]
    }
  ]
}
Rules:
- Cover the requested document only, using chapter/section boundaries present in that document.
- Every summary node MUST include an exact 8-25 word verbatim quote from the corpus.
- Scene summaries MUST name who does what so later retrieval can recover unnamed dialogue.
- Do not infer or invent unsupported plot points; omit uncertain reversals.
- Keep wording corpus-agnostic and grounded in the provided documents.

Target document: {document_title}
"""

CORPUS_USER_PROMPT = """Extract corpus-level narrative arcs using ONLY the provided corpus.
Return valid JSON matching this schema and nothing else:
{
  "corpus_main_plotline": {"title": "string", "summary": "string", "quote": "exact 8-25 word verbatim quote"},
  "corpus_subplots": [{"title": "string", "summary": "string", "quote": "exact 8-25 word verbatim quote"}],
  "corpus_reversals": [
    {
      "kind": "false_premise_disproven|dismissed_truth_confirmed",
      "title": "string",
      "premise": "string",
      "held_by": "string",
      "reality": "string",
      "premise_quote": "exact 8-25 word verbatim quote",
      "resolution_quote": "exact 8-25 word verbatim quote"
    }
  ]
}
Rules:
- Summarize plotlines that span the provided documents.
- Every node MUST include an exact 8-25 word verbatim quote from the corpus.
- Do not infer or invent unsupported arcs.
"""

REVERSAL_KINDS = ("false_premise_disproven", "dismissed_truth_confirmed")


def summary_user_prompt(document_title: str) -> str:
    title = str(document_title).strip()
    if not title:
        raise ValueError("document_title must not be empty")
    return SUMMARY_USER_PROMPT.replace("{document_title}", title)


def corpus_user_prompt() -> str:
    return CORPUS_USER_PROMPT


def _clean_quote_node(node: dict[str, Any], field: str) -> dict[str, Any]:
    if not isinstance(node, dict):
        raise IncompleteWindow(f"{field} must be an object")
    return {
        "title": _require_str(node.get("title"), f"{field}.title", allow_empty=True).strip(),
        "summary": _require_str(node.get("summary"), f"{field}.summary").strip(),
        "quote": _validate_quote(node.get("quote"), f"{field}.quote", bounded=True),
    }


def _clean_reversal(node: dict[str, Any], field: str) -> dict[str, Any]:
    if not isinstance(node, dict):
        raise IncompleteWindow(f"{field} must be an object")
    kind = _require_str(node.get("kind"), f"{field}.kind")
    if kind not in REVERSAL_KINDS:
        raise IncompleteWindow(f"{field}.kind is invalid")
    return {
        "kind": kind,
        "title": _require_str(node.get("title"), f"{field}.title", allow_empty=True).strip(),
        "premise": _require_str(node.get("premise"), f"{field}.premise").strip(),
        "held_by": _require_str(node.get("held_by"), f"{field}.held_by", allow_empty=True).strip(),
        "reality": _require_str(node.get("reality"), f"{field}.reality").strip(),
        "premise_quote": _validate_quote(node.get("premise_quote"), f"{field}.premise_quote", bounded=True),
        "resolution_quote": _validate_quote(node.get("resolution_quote"), f"{field}.resolution_quote", bounded=True),
    }


def validate_document_summary(payload: dict[str, Any], document_title: str) -> dict[str, Any]:
    if not isinstance(payload, dict):
        raise IncompleteWindow("document summary payload must be an object")
    title = _require_str(payload.get("title"), "title").strip()
    if title.casefold() != document_title.strip().casefold():
        raise IncompleteWindow("document title mismatch")
    chapters = payload.get("chapters")
    if not isinstance(chapters, list) or not chapters:
        raise IncompleteWindow("chapters must be a non-empty array")
    clean_chapters = []
    for ch_index, chapter in enumerate(chapters):
        if not isinstance(chapter, dict):
            raise IncompleteWindow(f"chapters[{ch_index}] must be an object")
        scenes = chapter.get("scenes")
        if not isinstance(scenes, list) or not scenes:
            raise IncompleteWindow(f"chapters[{ch_index}].scenes must be a non-empty array")
        clean_scenes = []
        for sc_index, scene in enumerate(scenes):
            if not isinstance(scene, dict):
                raise IncompleteWindow(f"chapters[{ch_index}].scenes[{sc_index}] must be an object")
            clean_scenes.append({
                "id": _require_str(scene.get("id"), f"scenes[{sc_index}].id").strip(),
                "title": _require_str(scene.get("title"), f"scenes[{sc_index}].title", allow_empty=True).strip(),
                "summary": _require_str(scene.get("summary"), f"scenes[{sc_index}].summary").strip(),
                "quote": _validate_quote(scene.get("quote"), f"scenes[{sc_index}].quote", bounded=True),
            })
        clean_chapters.append({
            "id": _require_str(chapter.get("id"), f"chapters[{ch_index}].id").strip(),
            "title": _require_str(chapter.get("title"), f"chapters[{ch_index}].title").strip(),
            "summary": _require_str(chapter.get("summary"), f"chapters[{ch_index}].summary").strip(),
            "quote": _validate_quote(chapter.get("quote"), f"chapters[{ch_index}].quote", bounded=True),
            "scenes": clean_scenes,
        })
    subplots = payload.get("subplots") or []
    reversals = payload.get("reversals") or []
    if not isinstance(subplots, list) or not isinstance(reversals, list):
        raise IncompleteWindow("subplots and reversals must be arrays")
    main_plotline = payload.get("main_plotline")
    return {
        "id": _require_str(payload.get("id"), "id").strip(),
        "title": title,
        "summary": _require_str(payload.get("summary"), "summary").strip(),
        "quote": _validate_quote(payload.get("quote"), "quote", bounded=True),
        "main_plotline": _clean_quote_node(main_plotline, "main_plotline") if main_plotline else None,
        "subplots": [_clean_quote_node(item, f"subplots[{index}]") for index, item in enumerate(subplots)],
        "reversals": [_clean_reversal(item, f"reversals[{index}]") for index, item in enumerate(reversals)],
        "chapters": clean_chapters,
    }


def validate_corpus_summary(payload: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(payload, dict):
        raise IncompleteWindow("corpus summary payload must be an object")
    subplots = payload.get("corpus_subplots") or []
    reversals = payload.get("corpus_reversals") or []
    if not isinstance(subplots, list) or not isinstance(reversals, list):
        raise IncompleteWindow("corpus_subplots and corpus_reversals must be arrays")
    main = payload.get("corpus_main_plotline")
    if not isinstance(main, dict):
        raise IncompleteWindow("corpus_main_plotline must be an object")
    return {
        "corpus_main_plotline": _clean_quote_node(main, "corpus_main_plotline"),
        "corpus_subplots": [_clean_quote_node(item, f"corpus_subplots[{index}]") for index, item in enumerate(subplots)],
        "corpus_reversals": [_clean_reversal(item, f"corpus_reversals[{index}]") for index, item in enumerate(reversals)],
    }


def _ground_quote_field(quote: str, sources: dict[str, dict[str, Any]], document: str | None) -> dict[str, Any]:
    result = ground_quote(quote, sources, document)
    members = [result["span"]["passage_id"]] if result["status"] == "matched" else []
    return {"grounding": result, "members": members, "matched": result["status"] == "matched"}


def collect_summary_quotes(document: dict[str, Any]) -> list[dict[str, Any]]:
    quotes = [{"owner": document["id"], "quote": document["quote"], "document": document["title"]}]
    if document.get("main_plotline"):
        quotes.append({"owner": f"{document['id']}:main", "quote": document["main_plotline"]["quote"], "document": document["title"]})
    for index, subplot in enumerate(document.get("subplots") or []):
        quotes.append({"owner": f"{document['id']}:subplot:{index}", "quote": subplot["quote"], "document": document["title"]})
    for index, reversal in enumerate(document.get("reversals") or []):
        quotes.append({"owner": f"{document['id']}:reversal:{index}:premise", "quote": reversal["premise_quote"], "document": document["title"]})
        quotes.append({"owner": f"{document['id']}:reversal:{index}:resolution", "quote": reversal["resolution_quote"], "document": document["title"]})
    for chapter in document.get("chapters") or []:
        quotes.append({"owner": chapter["id"], "quote": chapter["quote"], "document": document["title"]})
        for scene in chapter.get("scenes") or []:
            quotes.append({"owner": scene["id"], "quote": scene["quote"], "document": document["title"]})
    return quotes


def ground_document_summary(document: dict[str, Any], sources: dict[str, dict[str, Any]]) -> dict[str, Any]:
    inventory = source_inventory(sources.values() if isinstance(sources, dict) else sources)
    quotes = collect_summary_quotes(document)
    grounded_quotes = []
    matched = 0
    for item in quotes:
        result = ground_quote(item["quote"], inventory, item.get("document"))
        grounded_quotes.append({**item, **result})
        if result["status"] == "matched":
            matched += 1
    grounded = json.loads(json.dumps(document))
    doc_hit = _ground_quote_field(grounded["quote"], inventory, grounded["title"])
    grounded["members"] = doc_hit["members"]
    if grounded.get("main_plotline"):
        grounded["main_plotline"]["members"] = _ground_quote_field(
            grounded["main_plotline"]["quote"], inventory, grounded["title"]
        )["members"]
    for subplot in grounded.get("subplots") or []:
        subplot["members"] = _ground_quote_field(subplot["quote"], inventory, grounded["title"])["members"]
    for reversal in grounded.get("reversals") or []:
        reversal["premise_members"] = _ground_quote_field(reversal["premise_quote"], inventory, grounded["title"])["members"]
        reversal["resolution_members"] = _ground_quote_field(reversal["resolution_quote"], inventory, grounded["title"])["members"]
        reversal["members"] = list(dict.fromkeys(reversal["premise_members"] + reversal["resolution_members"]))
    scenes = []
    for chapter in grounded.get("chapters") or []:
        chapter["members"] = _ground_quote_field(chapter["quote"], inventory, grounded["title"])["members"]
        for scene in chapter.get("scenes") or []:
            scene["members"] = _ground_quote_field(scene["quote"], inventory, grounded["title"])["members"]
            scenes.append({
                "id": scene["id"],
                "title": scene["title"],
                "summary": scene["summary"],
                "quote": scene["quote"],
                "members": scene["members"],
                "document": grounded["title"],
                "chapter": chapter["title"],
            })
    total = len(quotes)
    rate = (matched / total) if total else 0.0
    return {
        "document": grounded,
        "scenes": scenes,
        "quotes": grounded_quotes,
        "total_quotes": total,
        "matched_quotes": matched,
        "quote_match_rate": rate,
    }


def scene_collection_name(collection: str, build_id: str) -> str:
    token = str(build_id).strip()
    if not token:
        raise ValueError("build_id must not be empty")
    return f"{collection}_{SCENE_COLLECTION_PREFIX}_{token}"


def assemble_hierarchy(corpus_payload: dict[str, Any] | None, documents: list[dict[str, Any]]) -> dict[str, Any]:
    hierarchy = {"documents": documents}
    if corpus_payload:
        hierarchy.update(corpus_payload)
    return hierarchy


def run_summaries(
    *,
    corpus_dir: Path,
    ledger_path: Path,
    client,
    system_instruction: str | None = None,
) -> dict[str, Any]:
    system_prompt, summary = corpus_system_prefix(corpus_dir, system_instruction=system_instruction)
    documents = list_corpus_documents(corpus_dir)
    corpus_row = run_ledger_call(
        ledger_path=ledger_path,
        target_key="summaries:corpus",
        system_prompt=system_prompt,
        user_prompt=corpus_user_prompt(),
        client=client,
        validator=validate_corpus_summary,
    )
    document_rows = []
    for document in documents:
        row = run_ledger_call(
            ledger_path=ledger_path,
            target_key=f"summaries:document:{document['title']}",
            system_prompt=system_prompt,
            user_prompt=summary_user_prompt(document["title"]),
            client=client,
            validator=lambda payload, title=document["title"]: validate_document_summary(payload, title),
        )
        document_rows.append(row)
    return {
        "system_prompt_sha256": summary["system_prompt_sha256"],
        "corpus": summary,
        "documents_meta": documents,
        "corpus_row": corpus_row,
        "document_rows": document_rows,
    }


def write_summary_outputs(
    output_dir: Path,
    extracted: dict[str, Any],
    sources: dict[str, dict[str, Any]] | None = None,
    *,
    collection: str = "passages",
    build_id: str = "pending",
) -> dict[str, Any]:
    output_dir.mkdir(parents=True, exist_ok=True)
    write_json(output_dir / "summaries-raw.json", extracted)
    documents = [row["payload"] for row in extracted["document_rows"]]
    hierarchy = assemble_hierarchy(extracted["corpus_row"]["payload"], documents)
    if sources is None:
        write_json(output_dir / "hierarchy.json", hierarchy)
        return {"hierarchy": hierarchy, "qdrant_write": False}
    grounded_docs = []
    scenes = []
    total = matched = 0
    corpus_payload = extracted["corpus_row"]["payload"]
    corpus_quotes = []
    if corpus_payload.get("corpus_main_plotline"):
        corpus_quotes.append(corpus_payload["corpus_main_plotline"]["quote"])
    for subplot in corpus_payload.get("corpus_subplots") or []:
        corpus_quotes.append(subplot["quote"])
    for reversal in corpus_payload.get("corpus_reversals") or []:
        corpus_quotes.extend([reversal["premise_quote"], reversal["resolution_quote"]])
    inventory = source_inventory(sources.values() if isinstance(sources, dict) else sources)
    grounded_corpus = json.loads(json.dumps(corpus_payload))
    if grounded_corpus.get("corpus_main_plotline"):
        grounded_corpus["corpus_main_plotline"]["members"] = _ground_quote_field(
            grounded_corpus["corpus_main_plotline"]["quote"], inventory, None
        )["members"]
    for subplot in grounded_corpus.get("corpus_subplots") or []:
        subplot["members"] = _ground_quote_field(subplot["quote"], inventory, None)["members"]
    for reversal in grounded_corpus.get("corpus_reversals") or []:
        reversal["premise_members"] = _ground_quote_field(reversal["premise_quote"], inventory, None)["members"]
        reversal["resolution_members"] = _ground_quote_field(reversal["resolution_quote"], inventory, None)["members"]
        reversal["members"] = list(dict.fromkeys(reversal["premise_members"] + reversal["resolution_members"]))
    for quote in corpus_quotes:
        total += 1
        if ground_quote(quote, inventory)["status"] == "matched":
            matched += 1
    for document in documents:
        grounded = ground_document_summary(document, inventory)
        grounded_docs.append(grounded["document"])
        scenes.extend(grounded["scenes"])
        total += grounded["total_quotes"]
        matched += grounded["matched_quotes"]
    hierarchy = assemble_hierarchy(grounded_corpus, grounded_docs)
    rate = (matched / total) if total else 0.0
    scene_records = [scene for scene in scenes if scene["members"]]
    report = {
        "validation": VALIDATION_VERSION,
        "total_quotes": total,
        "matched_quotes": matched,
        "quote_match_rate": rate,
        "gate": QUOTE_MATCH_GATE,
        "passed": rate >= QUOTE_MATCH_GATE and bool(scene_records),
        "scene_collection": scene_collection_name(collection, build_id),
        "existing_collections_untouched": True,
        "qdrant_write": False,
        "scene_count": len(scene_records),
    }
    write_json(output_dir / "hierarchy.json", hierarchy)
    write_json(output_dir / "summaries-gate.json", report)
    (output_dir / "scenes.jsonl").write_text(
        "".join(canonical_json(scene) + "\n" for scene in scene_records),
        encoding="utf-8",
    )
    return report


def cli(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Teacher hierarchical summary extractor.")
    parser.add_argument("--corpus-dir", type=Path, required=True)
    parser.add_argument("--ledger-dir", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--passages", type=Path, help="Optional read-only passage inventory JSON")
    parser.add_argument("--collection", default="passages")
    parser.add_argument("--build-id", default="pending")
    parser.add_argument("--llama-server-url", default=os.getenv("LLAMA_SERVER_URL", DEFAULT_LLAMA_SERVER_URL))
    parser.add_argument("--model", default=DEFAULT_TEACHER_MODEL)
    parser.add_argument("--think", default="default")
    parser.add_argument("--temperature", type=float, default=0)
    parser.add_argument("--id-slot", type=int, default=0)
    parser.add_argument("--slot-filename", default=DEFAULT_SLOT_FILENAME)
    parser.add_argument("--restore-slot", action="store_true")
    parser.add_argument("--confirm-inference", action="store_true")
    args = parser.parse_args(argv)
    if not args.confirm_inference:
        parser.error("live extraction requires --confirm-inference")
    client = LlamaServerClient(
        args.llama_server_url,
        model=args.model,
        temperature=args.temperature,
        think=args.think,
        id_slot=args.id_slot,
        slot_filename=args.slot_filename,
    )
    if args.restore_slot:
        client.restore_slot(args.slot_filename)
    args.ledger_dir.mkdir(parents=True, exist_ok=True)
    extracted = run_summaries(
        corpus_dir=args.corpus_dir,
        ledger_path=args.ledger_dir / "summaries.jsonl",
        client=client,
    )
    sources = None
    if args.passages:
        payload = json.loads(args.passages.read_text())
        passages = payload["passages"] if isinstance(payload, dict) and "passages" in payload else payload
        sources = source_inventory(passages)
    report = write_summary_outputs(
        args.output_dir,
        extracted,
        sources,
        collection=args.collection,
        build_id=args.build_id,
    )
    print(json.dumps({
        "documents": len(extracted["document_rows"]),
        "system_prompt_sha256": extracted["system_prompt_sha256"],
        "quote_match_rate": report.get("quote_match_rate"),
        "qdrant_write": False,
    }))
    return 0


if __name__ == "__main__":
    raise SystemExit(cli())
