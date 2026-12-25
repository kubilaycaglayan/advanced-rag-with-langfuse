"""Corpus-agnostic Qdrant indexer for Teacher-Generated Scene Summary Embeddings."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
from typing import Any
import uuid

from app.identity import canonical_json
from app.indexing.teacher_summaries import SCENE_COLLECTION_PREFIX, scene_collection_name

DEFAULT_EMBEDDING_MODEL = "sentence-transformers/multi-qa-MiniLM-L6-cos-v1"
DEFAULT_EMBEDDING_REVISION = "b207367332321f8e44f96e224ef15bc607f4dbf0"
DEFAULT_MAX_WINDOW = 6


def load_scenes_jsonl(path: Path) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for raw in Path(path).read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line:
            continue
        row = json.loads(line)
        if isinstance(row, dict) and row.get("summary") and row.get("members"):
            rows.append(row)
    return rows


def scene_summary_text(scene: dict[str, Any]) -> str:
    title = str(scene.get("title") or "").strip()
    summary = str(scene.get("summary") or "").strip()
    if title and not summary.casefold().startswith(title.casefold()):
        return f"{title}: {summary}"
    return summary


def expand_scene_members(
    scenes: list[dict[str, Any]],
    ordered_passages: list[dict[str, Any]],
    *,
    max_window: int = DEFAULT_MAX_WINDOW,
) -> list[dict[str, Any]]:
    """Expand 1-passage scene anchors into contiguous same-section windows bounded by the next scene."""
    max_win = max(1, int(max_window))
    by_section: dict[tuple[str, str], list[str]] = {}
    pos_by_id: dict[str, tuple[tuple[str, str], int]] = {}
    for row in ordered_passages:
        pid = str(row["id"])
        sec = (str(row.get("book_file") or row.get("document") or ""), str(row.get("section") or row.get("chapter") or ""))
        lst = by_section.setdefault(sec, [])
        pos_by_id[pid] = (sec, len(lst))
        lst.append(pid)

    # Collect sorted anchor indices per section so scenes stop cleanly before the next scene's anchor.
    section_anchors: dict[tuple[str, str], list[int]] = {}
    for sc in scenes:
        for pid in sc.get("members") or []:
            info = pos_by_id.get(str(pid))
            if info is not None:
                section_anchors.setdefault(info[0], []).append(info[1])
                break
    for sec in section_anchors:
        section_anchors[sec] = sorted(set(section_anchors[sec]))

    expanded: list[dict[str, Any]] = []
    for sc in scenes:
        orig_members = [str(m) for m in (sc.get("members") or []) if str(m)]
        valid_anchors = [pid for pid in orig_members if pid in pos_by_id]
        if not valid_anchors:
            expanded.append({**sc, "anchor_members": orig_members, "members": orig_members})
            continue
        sec, anchor_idx = pos_by_id[valid_anchors[0]]
        sec_ids = by_section[sec]
        next_anchors = [i for i in section_anchors.get(sec, []) if i > anchor_idx]
        next_boundary = next_anchors[0] if next_anchors else len(sec_ids)
        start = max(0, anchor_idx - 1)
        end = min(len(sec_ids), next_boundary, start + max_win)
        if end <= anchor_idx:
            end = min(len(sec_ids), anchor_idx + 1)
        span = list(dict.fromkeys([*sec_ids[start:end], *valid_anchors]))
        # Keep reading order within section
        span.sort(key=lambda pid: pos_by_id[pid][1] if pid in pos_by_id else 10**9)
        expanded.append({
            **sc,
            "anchor_members": orig_members,
            "members": span,
        })
    return expanded


def teacher_scene_collection_name(
    collection: str,
    scenes: list[dict[str, Any]],
    *,
    embedding_model: str = DEFAULT_EMBEDDING_MODEL,
    embedding_revision: str | None = DEFAULT_EMBEDDING_REVISION,
    max_window: int = DEFAULT_MAX_WINDOW,
) -> str:
    identity = {
        "passages": collection,
        "prefix": SCENE_COLLECTION_PREFIX,
        "max_window": int(max_window),
        "embedding_model": embedding_model,
        "embedding_revision": embedding_revision,
        "scenes_sha256": hashlib.sha256(
            canonical_json([
                {"id": sc.get("id"), "summary": scene_summary_text(sc), "members": sc.get("members")}
                for sc in scenes
            ]).encode("utf-8")
        ).hexdigest(),
    }
    build_id = hashlib.sha256(canonical_json(identity).encode("utf-8")).hexdigest()[:12]
    return scene_collection_name(collection, build_id)


def index_teacher_scenes(
    *,
    scenes: list[dict[str, Any]],
    collection: str,
    qdrant: Any,
    encoder: Any,
    embedding_model: str = DEFAULT_EMBEDDING_MODEL,
    embedding_revision: str | None = DEFAULT_EMBEDDING_REVISION,
    max_window: int = DEFAULT_MAX_WINDOW,
) -> dict[str, Any]:
    from qdrant_client import models
    from app.indexing.scenes import passages_in_order

    if not scenes:
        raise ValueError("no teacher scenes to index")
    ordered_points = passages_in_order(qdrant, collection)
    ordered_passages = [
        {
            "id": str(pt.id),
            "book_file": (pt.payload or {}).get("book_file") or "",
            "section": (pt.payload or {}).get("section") or "",
        }
        for pt in ordered_points
    ]
    expanded = expand_scene_members(scenes, ordered_passages, max_window=max_window)
    target = teacher_scene_collection_name(
        collection,
        expanded,
        embedding_model=embedding_model,
        embedding_revision=embedding_revision,
        max_window=max_window,
    )
    if target == collection or f"_{SCENE_COLLECTION_PREFIX}_" not in target:
        raise ValueError(f"refusing unsafe target scene collection name: {target}")

    texts = [scene_summary_text(sc) for sc in expanded]
    vectors = encoder.encode(texts, batch_size=64, show_progress_bar=False, normalize_embeddings=True).tolist()
    if qdrant.collection_exists(target):
        qdrant.delete_collection(target)
    qdrant.create_collection(
        collection_name=target,
        vectors_config=models.VectorParams(size=len(vectors[0]), distance=models.Distance.COSINE),
        optimizers_config=models.OptimizersConfigDiff(default_segment_number=1),
    )
    points = []
    for idx, (sc, text, vec) in enumerate(zip(expanded, texts, vectors)):
        scene_key = str(sc.get("id") or f"scene-{idx}")
        point_id = str(uuid.uuid5(uuid.NAMESPACE_URL, f"{target}:{scene_key}"))
        points.append(models.PointStruct(
            id=point_id,
            vector=vec,
            payload={
                "members": sc["members"],
                "anchor_members": sc.get("anchor_members") or sc["members"],
                "summary": text,
                "scene_id": scene_key,
                "document": str(sc.get("document") or ""),
                "chapter": str(sc.get("chapter") or ""),
                "title": str(sc.get("title") or ""),
            },
        ))
    for start in range(0, len(points), 128):
        qdrant.upsert(collection_name=target, points=points[start:start + 128], wait=True)
    return {
        "collection": target,
        "passage_collection": collection,
        "scenes_indexed": len(points),
        "avg_members": round(sum(len(sc["members"]) for sc in expanded) / len(expanded), 2),
        "embedding_model": embedding_model,
        "embedding_revision": embedding_revision,
        "max_window": max_window,
    }


def cli(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Embed Teacher-Generated scenes.jsonl into a versioned Qdrant collection.")
    parser.add_argument("--scenes", type=Path, required=True, help="Path to audited teacher scenes.jsonl")
    parser.add_argument("--collection", required=True, help="Source passage Qdrant collection name")
    parser.add_argument("--qdrant-url", default=os.getenv("QDRANT_URL", "http://127.0.0.1:6334"))
    parser.add_argument("--embedding-model", default=DEFAULT_EMBEDDING_MODEL)
    parser.add_argument("--embedding-revision", default=DEFAULT_EMBEDDING_REVISION)
    parser.add_argument("--max-window", type=int, default=DEFAULT_MAX_WINDOW)
    parser.add_argument("--confirm-qdrant-write", action="store_true")
    args = parser.parse_args(argv)
    if not args.confirm_qdrant_write:
        parser.error("writing a Qdrant collection requires --confirm-qdrant-write")

    from qdrant_client import QdrantClient
    from sentence_transformers import SentenceTransformer

    scenes = load_scenes_jsonl(args.scenes)
    qdrant = QdrantClient(url=args.qdrant_url)
    encoder = SentenceTransformer(args.embedding_model, revision=args.embedding_revision)
    result = index_teacher_scenes(
        scenes=scenes,
        collection=args.collection,
        qdrant=qdrant,
        encoder=encoder,
        embedding_model=args.embedding_model,
        embedding_revision=args.embedding_revision,
        max_window=args.max_window,
    )
    print(json.dumps(result, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(cli())
