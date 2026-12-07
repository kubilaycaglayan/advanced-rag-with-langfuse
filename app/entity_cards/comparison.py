"""Phase-gated comparison configuration and preservation checks; no implicit execution."""
from pathlib import Path
import json
import re

from app.entity_cards.artifacts import checksum

MATRIX = Path(__file__).resolve().parents[2] / "docs/entity-cards/model-comparison/matrix.json"


def variants():
    return json.loads(MATRIX.read_text())["variants"]


def variant_config(variant_id):
    matches = [v for v in variants() if v["id"] == variant_id]
    if len(matches) != 1:
        raise ValueError("choose one explicit configured extraction variant")
    v = matches[0]
    if v["provider"] != "ollama" or not re.fullmatch(r"[a-f0-9]{64}", v["digest"]):
        raise ValueError("unsupported extraction provider or unpinned digest")
    # Independent of scene_summary_model and answering configuration.
    return {key: v[key] for key in ("id", "provider", "model", "digest")}


def check_protected():
    root = Path(__file__).resolve().parents[2]
    failures = [r["path"] for r in json.loads(MATRIX.read_text())["protected_files"]
                if not (root / r["path"]).is_file() or checksum(root / r["path"]) != r["sha256"]]
    if failures:
        raise ValueError("protected baseline files changed: " + ", ".join(failures))
    return {"protected_files": 8, "status": "unchanged"}
