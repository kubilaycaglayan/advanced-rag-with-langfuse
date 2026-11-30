"""Validate execution selection and record graph source/instruction identity."""
from pathlib import Path

from app.identity import source_manifest
from app.settings_definitions import AgentSettings, TargetAgentSettings
from app.pipelines.versions import LANGGRAPH_PIPELINES


def execution_backend(resolved):
    backend = getattr(resolved, 'execution_backend', 'legacy')
    if backend not in ('legacy', 'langgraph'):
        raise ValueError(f'unsupported execution backend {backend!r}')
    if backend == 'langgraph':
        if resolved.version not in LANGGRAPH_PIPELINES or not isinstance(resolved.agent_settings, TargetAgentSettings) or isinstance(resolved.agent_settings, AgentSettings):
            raise ValueError('graph execution requires a registered LangGraph pipeline and target settings')
    elif isinstance(resolved.agent_settings, TargetAgentSettings) and not isinstance(resolved.agent_settings, AgentSettings):
        raise ValueError('target settings cannot execute under the legacy backend')
    return backend


def execution_identity(resolved, source_fingerprint=None):
    if execution_backend(resolved) == 'legacy':
        return None
    if source_fingerprint is None:
        source_fingerprint = source_manifest(str(Path(__file__).resolve().parents[2]))['source_fingerprint']
    from app.agent.instructions import target_instruction_fingerprint
    from app.agent.prompts import system_prompt_for_pipeline
    return {'backend': 'langgraph', 'instruction_fingerprint': target_instruction_fingerprint(system_prompt_for_pipeline(resolved.version)),
            'source_fingerprint': source_fingerprint}
