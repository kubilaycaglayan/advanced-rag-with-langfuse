"""Frozen extraction contract and deterministic identities (no provider imports)."""
from __future__ import annotations

import hashlib
from importlib.metadata import version
import json
from pathlib import Path

from app.identity import canonical_json

SCHEMA_VERSION = "entity-claims-v1"
VALIDATION_VERSION = "source-integrity-v1"
MERGE_VERSION = "qualified-exact-v1"
VIEW_VERSION = "entity-topics-v1"
WINDOW_SIZE = 6
# Shared, provisional limits. Phase 2 must check coverage on all four models.
GENERATION = {"temperature": 0, "num_ctx": 65536, "num_predict": 12288}
CLASSES = ["person", "organization", "place", "object", "event", "publication", "unknown"]
TOPICS = {
    "person": ["Identity", "Skills", "Work", "Relationships", "Places", "Possessions", "Events", "Other"],
    "organization": ["Identity", "People", "Ownership", "Publications", "Locations", "Events", "Other"],
    "place": ["Identity", "People", "Organizations", "Locations", "Events", "Other"],
    "object": ["Identity", "Ownership", "Locations", "Events", "Other"],
    "event": ["Identity", "Participants", "Places", "Time", "Other"],
    "publication": ["Identity", "People", "Ownership", "Publications", "Events", "Other"],
    "unknown": ["Other"],
}


def digest(value):
    return hashlib.sha256(canonical_json(value).encode("utf-8")).hexdigest()


def stable_id(kind, value):
    return f"{kind}_{digest(value)}"


def schema():
    return json.loads(Path(__file__).with_name("schema.json").read_text())


def effective_prompt():
    """New contract is mandatory, not a legacy profile override fallback."""
    from app.corpus_profiles import load_profile
    profile = load_profile()
    override = (profile.prompt_overrides or {}).get("entity_claims_v1_system")
    base = Path(__file__).with_name("extraction-system.txt").read_text()
    # Overrides can add corpus guidance but cannot remove the safety contract.
    return base + ("\nCORPUS GUIDANCE:\n" + override if override else "") + "\nCONFIGURED TOPICS:\n" + canonical_json(TOPICS) + "\nOUTPUT JSON SCHEMA:\n" + canonical_json(schema())


def contract_identity():
    return {"schema": SCHEMA_VERSION, "schema_hash": digest(schema()),
            "prompt_hash": digest(effective_prompt()), "validation": VALIDATION_VERSION,
            "merge": MERGE_VERSION, "views": VIEW_VERSION, "topics": TOPICS,
            "window": WINDOW_SIZE, "stride": WINDOW_SIZE, "generation": GENERATION, "thinking": False,
            "dependencies": {name: version(name) for name in ("jsonschema", "requests")}}
