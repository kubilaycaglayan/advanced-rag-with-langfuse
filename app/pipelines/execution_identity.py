"""Validate execution selection and record graph source/instruction identity."""
from pathlib import Path

from app.identity import source_manifest
def execution_identity(resolved, source_fingerprint=None):
    if source_fingerprint is None:
        source_fingerprint = source_manifest(str(Path(__file__).resolve().parents[2]))['source_fingerprint']
    from app.agent.instructions import target_instruction_fingerprint
    from app.agent.prompts import SYSTEM_PROMPT
    index = getattr(resolved, 'index', {})
    selected = {k: index[k] for k in ('entity_index', 'entity_index_checksum', 'entity_contract') if k in index}
    return {**selected, 'backend': 'langgraph', 'instruction_fingerprint': target_instruction_fingerprint(SYSTEM_PROMPT),
            'source_fingerprint': source_fingerprint}
