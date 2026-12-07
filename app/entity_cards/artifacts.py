"""Immutable entity artifacts addressed directly by build ID; selection never builds."""
from __future__ import annotations

import json
import re
from functools import lru_cache
from pathlib import Path

from app.corpus_config import corpus_data_dir, corpus_id
from app.entity_cards.contract import SCHEMA_VERSION, VIEW_VERSION, digest

def checksum(path):
    import hashlib
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


@lru_cache(maxsize=256)
def _verify_file(path, expected, size, mtime, ctime):
    if checksum(path) != expected:
        raise ValueError(f"entity artifact output checksum mismatch: {Path(path).name}")


def resolve_artifact(artifact_id, *, collection=None, corpus_checksum=None, root=None):
    if not isinstance(artifact_id, str) or not re.fullmatch(r"ec2_[a-f0-9]{64}", artifact_id):
        raise ValueError("entity_index must be an immutable artifact ID")
    root = Path(root or corpus_data_dir()).resolve()
    manifest_path = root / "entity-card-artifacts" / "builds" / artifact_id.removeprefix("ec2_") / "manifest.json"
    if not manifest_path.resolve().is_relative_to(root) or not manifest_path.is_file():
        raise ValueError(f"unknown entity artifact {artifact_id}")
    manifest_checksum = checksum(manifest_path)
    manifest = json.loads(manifest_path.read_text())
    if manifest.get("build_id") != digest(manifest.get("contract")) or artifact_id != "ec2_" + manifest.get("build_id", ""):
        raise ValueError("entity artifact build contract mismatch")
    if manifest.get("state") != "complete" or manifest.get("artifact_id") != artifact_id:
        raise ValueError("entity artifact incomplete or identity mismatch")
    if manifest.get("corpus") != corpus_id() or manifest.get("schema") != SCHEMA_VERSION or manifest.get("views_version") != VIEW_VERSION:
        raise ValueError("incompatible corpus/schema/views for entity artifact")
    if collection is not None and collection != manifest.get("collection"):
        raise ValueError("entity artifact passage collection mismatch")
    if corpus_checksum is not None and corpus_checksum != manifest.get("corpus_checksum"):
        raise ValueError("entity artifact corpus content mismatch")
    for filename, expected in manifest["outputs"].items():
        if Path(filename).name != filename:
            raise ValueError("invalid artifact output path")
        target = manifest_path.parent / filename
        if not target.resolve().is_relative_to(manifest_path.parent):
            raise ValueError("artifact output escapes build directory")
        if not target.is_file():
            raise ValueError(f"missing entity artifact output: {filename}")
        stat = target.stat()
        _verify_file(str(target), expected, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns)
    if "cards.json" not in manifest["outputs"]:
        raise ValueError("missing entity artifact outputs")
    return {**manifest, "manifest_checksum": manifest_checksum, "path": str(manifest_path.parent)}


@lru_cache(maxsize=8)
def _read_outputs(path, manifest_checksum):
    return json.loads((Path(path) / "cards.json").read_text())


def load_artifact(artifact_id, **compatibility):
    manifest = resolve_artifact(artifact_id, **compatibility)
    return manifest, _read_outputs(manifest["path"], manifest["manifest_checksum"])


def verify_sources(data, actual_sources):
    """Compare the pinned inventory to current immutable passage payloads, read-only."""
    for member, source in data["sources"].items():
        actual = actual_sources.get(member)
        if actual is None or any(actual.get(key) != source.get(key) for key in ("source_id", "text_checksum", "book_file", "section", "paragraph", "paragraph_end", "part", "part_end")):
            raise ValueError(f"entity artifact source changed or missing: {member}")
