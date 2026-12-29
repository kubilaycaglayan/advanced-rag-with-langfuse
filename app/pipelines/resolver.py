"""Resolve a named pipeline and explicit overrides without reading runtime defaults."""
from __future__ import annotations

import hashlib
import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal, Mapping

from app.corpus_config import corpus_config, corpus_data_dir, corpus_id
from app.corpus_profiles import profile_identity, prompt_identity
from app.settings_definitions import AgentSettings, validate_agent_value
from app.agent.instructions import target_instruction_fingerprint
from app.agent.prompts import SYSTEM_PROMPT
from app.agent.schemas import tool_names
from app.identity import canonical_json
from app.pipelines.catalog import PipelineCatalog, fingerprint, load_catalog
from app.pipelines.config import ResolvedPipelineConfig


IDENTITY_KEYS = {"corpus_checksum", "prompt_hashes", "engine", "pipeline", "agent", "index", "prompts", "models"}


@dataclass(frozen=True)
class ResolvedRun:
    version: str
    status: str
    engine: str
    config: ResolvedPipelineConfig
    agent_settings: AgentSettings
    prompts: dict[str, int]
    index: dict[str, str]
    pipeline_id: str
    derived: bool
    overrides: dict[str, Any]
    fingerprint: str
    corpus_id: str = "millennium"
    corpus_checksum: str = ""
    profile_id: str = "millennium"
    profile_identity: str = ""
    prompt_identity: str = ""
    execution_backend: Literal["langgraph"] = "langgraph"

    @property
    def version_fields(self) -> dict[str, Any]:
        entity_fields = {k: self.index[k] for k in ("entity_index", "entity_index_checksum", "entity_contract") if k in self.index}
        return {**entity_fields, "pipeline_id": self.pipeline_id, "pipeline_version": self.version,
                "pipeline_derived": self.derived, "pipeline_status": self.status,
                "corpus_id": self.corpus_id, "corpus_checksum": self.corpus_checksum,
                "profile_id": self.profile_id, "profile_identity": self.profile_identity,
                "prompt_identity": self.prompt_identity}


def corpus_checksum() -> str:
    root = Path(os.getenv("CORPUS_DIR", corpus_config().books))
    paths = sorted(root.glob("*.epub"))
    if not paths:
        raise ValueError(f"no EPUBs found for corpus in {root}")
    files = [{"path": path.name, "sha256": hashlib.sha256(path.read_bytes()).hexdigest()} for path in paths]
    return hashlib.sha256(canonical_json(files).encode()).hexdigest()


def _teacher_index_identity(path: str) -> str:
    """Return a host-independent content identity for a teacher index file."""
    return "sha256:" + hashlib.sha256(Path(path).read_bytes()).hexdigest()


def resolve(pipeline: str | None = None, overrides: Mapping[str, Any] | None = None, *,
            catalog: PipelineCatalog | None = None, engine: str | None = None,
            collection: str | None = None) -> ResolvedRun:
    catalog = catalog or load_catalog()
    if pipeline is not None and (not isinstance(pipeline, str) or not pipeline):
        raise ValueError("pipeline must be a non-empty version id")
    if engine is not None and engine != "agent":
        raise ValueError("only the agent engine is supported")
    block = catalog.get(pipeline)
    version = block["id"]
    if overrides is None:
        overrides = {}
    if not isinstance(overrides, Mapping):
        raise ValueError("settings must be an object")
    overrides = dict(overrides)
    identity = set(overrides) & IDENTITY_KEYS
    if identity:
        raise ValueError(f"identity keys cannot be settings: {', '.join(sorted(identity))}")
    agent_effort = overrides.get("agent_reasoning_effort")
    agent_provider = overrides.get("agent_provider")
    agent_model = overrides.get("agent_model")
    agent_think = overrides.get("agent_think")
    agent_context_length = overrides.get("agent_context_length")
    scene_candidate_count = overrides.get("scene_candidate_count")
    agent_max_turns = overrides.get("agent_max_turns")
    agent_min_tool_calls = overrides.get("agent_min_tool_calls")
    agent_straightforward_min_tool_calls = overrides.get("agent_straightforward_min_tool_calls")
    agent_disable_provider_prompt_cache = overrides.get("agent_disable_provider_prompt_cache")
    final_turn_warning = overrides.get("final_turn_warning")
    budget_handoff_mode = overrides.get("budget_handoff_mode")
    verification_mode = overrides.get("verification_mode")
    preserve_kv_cache_compaction = overrides.get("preserve_kv_cache_compaction")
    skip_redundant_synthesis = overrides.get("skip_redundant_synthesis")
    smart_index_tools = overrides.get("smart_index_tools")
    index_prefill = overrides.get("index_prefill")
    compact_tool_schemas = overrides.get("compact_tool_schemas")
    allowed = set(block["settings"])
    allowed.add("onnx_retrieval_runtime")
    allowed.update({"full_evidence_finalization", "tool_free_budget_answer",
                    "teacher_entity_prefill", "teacher_events_prefill", "teacher_hierarchy_prefill",
                    "teacher_hierarchy_broad_prefill", "teacher_hierarchy_tool", "teacher_events_broad_prefill", "teacher_events_tool",
                    "use_teacher_entity_cards", "use_teacher_scenes", "use_teacher_events", "use_teacher_hierarchy",
                    "teacher_compact_grounding",
                    "prefill_gap_tool_escalation", "strict_out_of_corpus_abstention", "passage_strict_inline_citations", "concise_grounded_answers", "clean_uncited_review", "location_metadata_prefill", "neighbour_tail_reading",
                    "scene_collection_override", "teacher_events_path", "teacher_hierarchy_path"})
    allowed.update({"agent_provider", "agent_model", "agent_think", "agent_context_length",
                    "automatic_scene_search", "scene_candidate_count", "agent_max_turns",
                    "agent_min_tool_calls", "agent_straightforward_min_tool_calls",
                    "conditional_scene_search", "agent_disable_provider_prompt_cache",
                    "final_turn_warning", "budget_handoff_mode", "verification_mode",
                    "preserve_kv_cache_compaction", "skip_redundant_synthesis",
                    "smart_index_tools", "index_prefill", "compact_tool_schemas", "first_pass_citations", "skip_prefilled_abstention_synthesis", "disable_unused_indexes", "prune_unuseful_retrieval", "prefill_turn1_fastpath", "parallel_retrieval_fastpath", "backend_dedup_fastpath", "skip_wasted_coverage_rewrite", "native_plain_text_answers", "compact_tool_outputs", "fast_retrieval_rerank", "turn5_tail_fixes", "parallel_prechecks_and_tools", "streaming_tool_pipeline", "entity_index"})
    if (agent_provider if agent_provider is not None else block["agent"]["provider"]) == "openai":
        allowed.add("agent_reasoning_effort")
    unknown = set(overrides) - allowed
    if unknown:
        raise ValueError(f"settings not used by {version}: {', '.join(sorted(unknown))}")
    source_checksum = corpus_checksum()
    selected_id = corpus_id()
    values = dict(block["settings"])
    models = dict(block["models"])
    # Released v2.16–v2.29 definitions retain their immutable historical key.
    if "generation_model" in models:
        models["query_transformation_model"] = models.pop("generation_model")
    values.update(models)
    if "generation" in overrides and isinstance(overrides["generation"], Mapping):
        overrides["generation"] = {**values["generation"], **overrides["generation"]}
    agent_override_keys = {"agent_provider", "agent_model", "agent_think", "agent_context_length",
                           "automatic_scene_search", "agent_reasoning_effort", "scene_candidate_count",
                           "agent_max_turns", "agent_min_tool_calls", "agent_straightforward_min_tool_calls",
                           "conditional_scene_search", "agent_disable_provider_prompt_cache",
                           "final_turn_warning", "budget_handoff_mode", "verification_mode",
                           "preserve_kv_cache_compaction", "skip_redundant_synthesis",
                           "smart_index_tools", "index_prefill", "compact_tool_schemas", "first_pass_citations", "skip_prefilled_abstention_synthesis", "disable_unused_indexes", "prune_unuseful_retrieval", "prefill_turn1_fastpath", "parallel_retrieval_fastpath", "backend_dedup_fastpath", "skip_wasted_coverage_rewrite", "native_plain_text_answers", "compact_tool_outputs", "fast_retrieval_rerank", "turn5_tail_fixes", "parallel_prechecks_and_tools", "streaming_tool_pipeline"}
    agent_override_keys.update({"full_evidence_finalization", "tool_free_budget_answer",
                                "teacher_entity_prefill", "teacher_events_prefill", "teacher_hierarchy_prefill",
                                "teacher_hierarchy_broad_prefill", "teacher_hierarchy_tool", "teacher_events_broad_prefill", "teacher_events_tool",
                                "use_teacher_entity_cards", "use_teacher_scenes", "use_teacher_events", "use_teacher_hierarchy",
                                "teacher_compact_grounding",
                                "prefill_gap_tool_escalation", "strict_out_of_corpus_abstention", "passage_strict_inline_citations", "concise_grounded_answers", "clean_uncited_review", "location_metadata_prefill", "neighbour_tail_reading"})
    config_overrides = {key: value for key, value in overrides.items() if key not in agent_override_keys}
    values.update(config_overrides)
    config = ResolvedPipelineConfig.from_mapping(values, use_environment=False)
    agent_values = {key: value for key, value in block["agent"].items()
                    if key not in {"tools", "instruction_fingerprint", "conversation_handoff_fingerprint"}}
    agent_settings = AgentSettings(**agent_values)
    for name in ("full_evidence_finalization", "tool_free_budget_answer",
                 "teacher_entity_prefill", "teacher_events_prefill", "teacher_hierarchy_prefill",
                 "teacher_hierarchy_broad_prefill", "teacher_hierarchy_tool", "teacher_events_broad_prefill", "teacher_events_tool",
                 "use_teacher_entity_cards", "use_teacher_scenes", "use_teacher_events", "use_teacher_hierarchy",
                 "teacher_compact_grounding",
                 "prefill_gap_tool_escalation", "strict_out_of_corpus_abstention", "passage_strict_inline_citations", "concise_grounded_answers", "clean_uncited_review", "location_metadata_prefill", "neighbour_tail_reading"):
        if name in overrides:
            validate_agent_value(name, overrides[name])
            agent_settings = AgentSettings(**{**agent_settings.__dict__, name: overrides[name]})
    expected_handoff = block["agent"].get("conversation_handoff_fingerprint")
    actual_handoff = hashlib.sha256((Path(__file__).resolve().parents[1] / "context" / "agent_final_handoff.py").read_bytes()).hexdigest()
    if expected_handoff != actual_handoff:
        raise ValueError(f"{version}: conversation handoff differs from its pinned fingerprint")
    if agent_provider is not None:
        validate_agent_value("provider", agent_provider)
        model = "gpt-6-luna" if agent_provider == "openai" else AgentSettings().model
        effort = agent_settings.reasoning_effort if agent_provider == "openai" else "none"
        agent_settings = AgentSettings(**{**agent_settings.__dict__,
                                          "provider": agent_provider, "model": model, "reasoning_effort": effort})
    if agent_model is not None:
        validate_agent_value("model", agent_model)
        if agent_settings.provider not in {"ollama", "openai"}:
            raise ValueError("agent_model can only be set for the ollama or openai provider")
        agent_settings = AgentSettings(**{**agent_settings.__dict__, "model": agent_model.strip()})
    if agent_think is not None:
        validate_agent_value("think", agent_think)
        if agent_settings.provider != "ollama":
            raise ValueError("agent_think can only be set for the ollama provider")
        agent_settings = AgentSettings(**{**agent_settings.__dict__, "think": agent_think})
    if agent_context_length is not None:
        validate_agent_value("context_length", agent_context_length)
        if agent_settings.provider != "ollama":
            raise ValueError("agent_context_length can only be set for the ollama provider")
        agent_settings = AgentSettings(**{**agent_settings.__dict__,
                                          "context_length": agent_context_length})
    if agent_max_turns is not None:
        validate_agent_value("max_turns", agent_max_turns)
        agent_settings = AgentSettings(**{**agent_settings.__dict__, "max_turns": agent_max_turns})
    if agent_min_tool_calls is not None:
        validate_agent_value("min_tool_calls", agent_min_tool_calls)
        agent_settings = AgentSettings(**{**agent_settings.__dict__, "min_tool_calls": agent_min_tool_calls})
    if agent_straightforward_min_tool_calls is not None:
        validate_agent_value("straightforward_min_tool_calls", agent_straightforward_min_tool_calls)
        agent_settings = AgentSettings(**{**agent_settings.__dict__,
                                          "straightforward_min_tool_calls": agent_straightforward_min_tool_calls})
    if "conditional_scene_search" in overrides:
        validate_agent_value("conditional_scene_search", overrides["conditional_scene_search"])
        agent_settings = AgentSettings(**{**agent_settings.__dict__,
                                          "conditional_scene_search": overrides["conditional_scene_search"]})
    if agent_disable_provider_prompt_cache is not None:
        validate_agent_value("disable_provider_prompt_cache", agent_disable_provider_prompt_cache)
        agent_settings = AgentSettings(**{**agent_settings.__dict__,
                                          "disable_provider_prompt_cache": agent_disable_provider_prompt_cache})
    if final_turn_warning is not None:
        validate_agent_value("final_turn_warning", final_turn_warning)
        agent_settings = AgentSettings(**{**agent_settings.__dict__,
                                          "final_turn_warning": final_turn_warning})
    if budget_handoff_mode is not None:
        validate_agent_value("budget_handoff_mode", budget_handoff_mode)
        agent_settings = AgentSettings(**{**agent_settings.__dict__,
                                          "budget_handoff_mode": budget_handoff_mode})
    if verification_mode is not None:
        validate_agent_value("verification_mode", verification_mode)
        agent_settings = AgentSettings(**{**agent_settings.__dict__,
                                          "verification_mode": verification_mode})
    if preserve_kv_cache_compaction is not None:
        validate_agent_value("preserve_kv_cache_compaction", preserve_kv_cache_compaction)
        agent_settings = AgentSettings(**{**agent_settings.__dict__,
                                          "preserve_kv_cache_compaction": preserve_kv_cache_compaction})
    if skip_redundant_synthesis is not None:
        validate_agent_value("skip_redundant_synthesis", skip_redundant_synthesis)
        agent_settings = AgentSettings(**{**agent_settings.__dict__,
                                          "skip_redundant_synthesis": skip_redundant_synthesis})
    if smart_index_tools is not None:
        validate_agent_value("smart_index_tools", smart_index_tools)
        agent_settings = AgentSettings(**{**agent_settings.__dict__,
                                          "smart_index_tools": smart_index_tools})
    if index_prefill is not None:
        validate_agent_value("index_prefill", index_prefill)
        agent_settings = AgentSettings(**{**agent_settings.__dict__,
                                          "index_prefill": index_prefill})
    if "skip_prefilled_abstention_synthesis" in overrides:
        validate_agent_value("skip_prefilled_abstention_synthesis", overrides["skip_prefilled_abstention_synthesis"])
        agent_settings = AgentSettings(**{**agent_settings.__dict__,
                                          "skip_prefilled_abstention_synthesis": overrides["skip_prefilled_abstention_synthesis"]})
    if "first_pass_citations" in overrides:
        validate_agent_value("first_pass_citations", overrides["first_pass_citations"])
        agent_settings = AgentSettings(**{**agent_settings.__dict__,
                                          "first_pass_citations": overrides["first_pass_citations"]})
    if "disable_unused_indexes" in overrides:
        validate_agent_value("disable_unused_indexes", overrides["disable_unused_indexes"])
        agent_settings = AgentSettings(**{**agent_settings.__dict__,
                                          "disable_unused_indexes": overrides["disable_unused_indexes"]})
    if "prune_unuseful_retrieval" in overrides:
        validate_agent_value("prune_unuseful_retrieval", overrides["prune_unuseful_retrieval"])
        agent_settings = AgentSettings(**{**agent_settings.__dict__,
                                          "prune_unuseful_retrieval": overrides["prune_unuseful_retrieval"]})
    if "prefill_turn1_fastpath" in overrides:
        validate_agent_value("prefill_turn1_fastpath", overrides["prefill_turn1_fastpath"])
        agent_settings = AgentSettings(**{**agent_settings.__dict__,
                                          "prefill_turn1_fastpath": overrides["prefill_turn1_fastpath"]})
    if "parallel_retrieval_fastpath" in overrides:
        validate_agent_value("parallel_retrieval_fastpath", overrides["parallel_retrieval_fastpath"])
        agent_settings = AgentSettings(**{**agent_settings.__dict__,
                                          "parallel_retrieval_fastpath": overrides["parallel_retrieval_fastpath"]})
    if "backend_dedup_fastpath" in overrides:
        validate_agent_value("backend_dedup_fastpath", overrides["backend_dedup_fastpath"])
        agent_settings = AgentSettings(**{**agent_settings.__dict__,
                                          "backend_dedup_fastpath": overrides["backend_dedup_fastpath"]})
    if "skip_wasted_coverage_rewrite" in overrides:
        validate_agent_value("skip_wasted_coverage_rewrite", overrides["skip_wasted_coverage_rewrite"])
        agent_settings = AgentSettings(**{**agent_settings.__dict__,
                                          "skip_wasted_coverage_rewrite": overrides["skip_wasted_coverage_rewrite"]})
    if "native_plain_text_answers" in overrides:
        validate_agent_value("native_plain_text_answers", overrides["native_plain_text_answers"])
        agent_settings = AgentSettings(**{**agent_settings.__dict__,
                                          "native_plain_text_answers": overrides["native_plain_text_answers"]})
    if "compact_tool_outputs" in overrides:
        validate_agent_value("compact_tool_outputs", overrides["compact_tool_outputs"])
        agent_settings = AgentSettings(**{**agent_settings.__dict__,
                                          "compact_tool_outputs": overrides["compact_tool_outputs"]})
    if "fast_retrieval_rerank" in overrides:
        validate_agent_value("fast_retrieval_rerank", overrides["fast_retrieval_rerank"])
        agent_settings = AgentSettings(**{**agent_settings.__dict__,
                                          "fast_retrieval_rerank": overrides["fast_retrieval_rerank"]})
    if "turn5_tail_fixes" in overrides:
        validate_agent_value("turn5_tail_fixes", overrides["turn5_tail_fixes"])
        agent_settings = AgentSettings(**{**agent_settings.__dict__,
                                          "turn5_tail_fixes": overrides["turn5_tail_fixes"]})
    if "parallel_prechecks_and_tools" in overrides:
        validate_agent_value("parallel_prechecks_and_tools", overrides["parallel_prechecks_and_tools"])
        agent_settings = AgentSettings(**{**agent_settings.__dict__,
                                          "parallel_prechecks_and_tools": overrides["parallel_prechecks_and_tools"]})
    if "streaming_tool_pipeline" in overrides:
        validate_agent_value("streaming_tool_pipeline", overrides["streaming_tool_pipeline"])
        agent_settings = AgentSettings(**{**agent_settings.__dict__,
                                          "streaming_tool_pipeline": overrides["streaming_tool_pipeline"]})
    if compact_tool_schemas is not None:
        validate_agent_value("compact_tool_schemas", compact_tool_schemas)
        agent_settings = AgentSettings(**{**agent_settings.__dict__,
                                          "compact_tool_schemas": compact_tool_schemas})
    if "automatic_scene_search" in overrides:
        validate_agent_value("initial_scene_probe", overrides["automatic_scene_search"])
        agent_settings = AgentSettings(**{**agent_settings.__dict__,
                                          "initial_scene_probe": overrides["automatic_scene_search"]})
    if scene_candidate_count is not None:
        validate_agent_value("scene_candidate_count", scene_candidate_count)
        agent_settings = AgentSettings(**{**agent_settings.__dict__,
                                          "scene_candidate_count": scene_candidate_count})
    if agent_effort is not None:
        validate_agent_value("reasoning_effort", agent_effort)
        agent_settings = AgentSettings(**{**agent_settings.__dict__, "reasoning_effort": agent_effort})
    if block["agent"]["tools"] != tool_names():
        raise ValueError(f"{version}: agent tool catalog differs from released version")
    expected_instructions = block["agent"]["instruction_fingerprint"]
    actual_instructions = target_instruction_fingerprint(SYSTEM_PROMPT)
    if selected_id == "millennium" and expected_instructions != actual_instructions:
        raise ValueError(f"{version}: agent instructions differ from released version; publish a new version")
    from app.indexing.passages import index_identity
    expected_collection = index_identity(config)[0]
    if collection is not None and collection != expected_collection:
        raise ValueError(f"{version}: collection must be {expected_collection!r}, got {collection!r}")
    teacher_manifest_dir = corpus_data_dir() / "teacher-indexes"
    teacher_manifest_path = teacher_manifest_dir / "manifest.json"
    teacher_manifest = (
        json.loads(teacher_manifest_path.read_text(encoding="utf-8"))
        if teacher_manifest_path.exists()
        else {}
    )
    from dataclasses import replace as _replace_cfg
    if agent_settings.use_teacher_entity_cards and not config.entity_index and teacher_manifest.get("entity_index"):
        config = _replace_cfg(config, entity_index=str(teacher_manifest["entity_index"]))
    if agent_settings.use_teacher_scenes and not config.scene_collection_override and teacher_manifest.get("scene_collection"):
        config = _replace_cfg(config, scene_collection_override=str(teacher_manifest["scene_collection"]))
    if agent_settings.use_teacher_events and not config.teacher_events_path and teacher_manifest.get("events_file"):
        ev_file = teacher_manifest_dir / str(teacher_manifest["events_file"])
        if ev_file.exists():
            config = _replace_cfg(config, teacher_events_path=str(ev_file))
    if agent_settings.use_teacher_hierarchy and not config.teacher_hierarchy_path and teacher_manifest.get("hierarchy_file"):
        h_file = teacher_manifest_dir / str(teacher_manifest["hierarchy_file"])
        if h_file.exists():
            config = _replace_cfg(config, teacher_hierarchy_path=str(h_file))
    entity_identity = {}
    if config.entity_index:
        from dataclasses import replace
        from app.entity_cards.artifacts import resolve_artifact
        artifact = resolve_artifact(config.entity_index, collection=expected_collection, corpus_checksum=source_checksum)
        config = replace(config, entity_index_checksum=artifact["manifest_checksum"])
        entity_identity = {"entity_index": config.entity_index, "entity_index_checksum": config.entity_index_checksum,
                           "entity_contract": "entity-card-view-v2"}
    if config.scene_collection_override:
        entity_identity["scene_collection_override"] = config.scene_collection_override
    teacher_identity = {}
    for key in ("teacher_events_path", "teacher_hierarchy_path"):
        path = getattr(config, key)
        if path:
            teacher_identity[key] = _teacher_index_identity(path)
    identity_overrides = dict(overrides)
    for key, value in teacher_identity.items():
        if key in identity_overrides:
            identity_overrides[key] = value
    if "teacher_events_path" in teacher_identity:
        entity_identity["teacher_events_path"] = teacher_identity["teacher_events_path"]
    if "teacher_hierarchy_path" in teacher_identity:
        entity_identity["teacher_hierarchy_path"] = teacher_identity["teacher_hierarchy_path"]
    definition_fingerprint = fingerprint(block) if block["status"] == "draft" else catalog.releases[version]
    digest = hashlib.sha256(canonical_json({"id": version, "fingerprint": definition_fingerprint,
                                            "overrides": identity_overrides, **entity_identity}).encode()).hexdigest()[:8]
    prefix = "draft" if block["status"] == "draft" else "derived" if overrides else "pipeline"
    selected_corpus = corpus_config()
    return ResolvedRun(version, block["status"], block["engine"], config, agent_settings,
                       dict(block["prompts"]), {**block["index"], "collection": expected_collection, **entity_identity},
                       f"{prefix}-{version}-{digest}", bool(overrides), overrides, definition_fingerprint,
                       corpus_id(), source_checksum, selected_corpus.profile_id,
                       profile_identity(), prompt_identity())
