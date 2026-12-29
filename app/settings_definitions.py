"""Typed agent settings and embedded runtime limits, with documentation metadata.

Defaults describe new settings objects. Released catalog values take precedence in
resolution. Runtime limits have no user override surface; changes to their effective
values participate in answer-cache identity and experiment provenance.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field, fields
import math
from typing import Any


@dataclass(frozen=True)
class Definition:
    unit: str
    explanation: str
    source: str
    minimum: float | None = None
    maximum: float | None = None
    choices: tuple[str, ...] = ()
    approximate_tokens: bool = False

    def validate(self, name: str, value: Any, expected: type) -> None:
        if expected is float:
            valid = type(value) in (int, float) and math.isfinite(value)
        else:
            valid = type(value) is expected
        if not valid:
            raise ValueError(f'{name} must be {expected.__name__}')
        if expected is str and not value.strip():
            raise ValueError(f'{name} must be a non-empty string')
        if self.minimum is not None and value < self.minimum:
            raise ValueError(f'{name} must be at least {self.minimum:g}')
        if self.maximum is not None and value > self.maximum:
            raise ValueError(f'{name} must be at most {self.maximum:g}')
        if self.choices and value not in self.choices:
            raise ValueError(f'{name} must be one of {", ".join(self.choices)}')


def setting(default: Any, unit: str, explanation: str, source: str, **constraints: Any):
    return field(default=default, metadata={'definition': Definition(unit, explanation, source, **constraints)})


def validate_settings(instance: Any) -> None:
    for item in fields(instance):
        definition = item.metadata['definition']
        # All defaults are primitive values and specify the accepted runtime type.
        definition.validate(item.name, getattr(instance, item.name), type(item.default))


@dataclass(frozen=True)
class AgentSettings:
    model: str = setting('qwen3.6:35b', 'model name', 'Answering-agent model; separate from retrieval transformation models.', 'app/models/agent.py')
    provider: str = setting('ollama', 'provider', 'Existing answering-agent adapter.', 'app/models/agent.py', choices=('ollama', 'openai'))
    max_turns: int = setting(10, 'turns', 'Maximum model-selection turns; verification and synthesis are separate calls.', 'app/agent/execution.py', minimum=0)
    max_tool_calls: int = setting(16, 'calls', 'Ordinary tool exit threshold; incremented before dispatch; rejection branches can skip checking.', 'app/agent/execution.py', minimum=0)
    min_tool_calls: int = setting(4, 'calls', 'Investigation minimum; speech-hint submission can use one call.', 'app/agent/tools/submission.py', minimum=0)
    straightforward_min_tool_calls: int = setting(4, 'calls', 'Investigation minimum for short, single-part fact questions classified from wording alone.', 'app/agent/tools/submission.py', minimum=0)
    timeout_seconds: float = setting(900.0, 'seconds', 'Elapsed allowance checked before model turns; includes preparation and can be exceeded by in-flight work.', 'app/agent/execution.py', minimum=0)
    context_length: int = setting(16384, 'tokens', 'Ollama num_ctx; not sent as an OpenAI context override.', 'app/models/agent.py', minimum=1)
    num_predict: int = setting(1600, 'tokens', 'Requested output limit; mapped to the selected provider output-limit parameter.', 'app/models/agent.py', minimum=1)
    think: bool = setting(False, 'boolean', 'Ollama thinking flag; OpenAI uses reasoning_effort.', 'app/models/agent.py')
    snippet_chars: int = setting(300, 'characters', 'Displayed retrieval snippet length.', 'app/agent/tools/search.py', minimum=0)
    scene_candidate_count: int = setting(30, 'scenes', 'Scene candidate pool before scene selection.', 'app/agent/tools/search.py', minimum=1, maximum=100)
    initial_scene_probe: bool = setting(True, 'boolean', 'Gather an initial scene before model tool selection; override name is automatic_scene_search.', 'app/agent/execution.py')
    conditional_scene_search: bool = setting(False, 'boolean', 'Skip the initial scene probe for short, single-part fact questions classified from wording alone.', 'app/agent/execution.py')
    reasoning_effort: str = setting('none', 'effort', 'OpenAI none uses Chat Completions; other efforts use Responses.', 'app/models/agent.py', choices=('none', 'low', 'medium', 'high', 'xhigh', 'max'))
    disable_provider_prompt_cache: bool = setting(False, 'boolean', 'Use explicit-only provider prompt caching with no cache breakpoints, disabling provider prompt-cache reads and writes for controlled experiments.', 'app/models/agent.py')
    final_turn_warning: bool = setting(False, 'boolean', 'Append a reminder on the final allowed model turn asking the agent to call submit_answer instead of running more searches.', 'app/agent/latency.py')
    budget_handoff_mode: str = setting('legacy', 'mode', 'How budget-exit forced answers are drafted: legacy (tools=None + compact), preserve_cache (keep tool schemas and append-only prefix), or synthesize (compact evidence synthesis).', 'app/agent/latency.py', choices=('legacy', 'preserve_cache', 'synthesize'))
    verification_mode: str = setting('always', 'mode', 'When to run LLM submission verification: always (v2.20 default), gated (only high-risk false-premise/contradiction cases with compact snippets), or off (skip verifier LLM call).', 'app/agent/latency.py', choices=('always', 'gated', 'off'))
    preserve_kv_cache_compaction: bool = setting(False, 'boolean', 'Bound tool payloads at append time and raise mid-loop compaction threshold to near context_length so earlier tool messages are not mutated in place to bust the KV cache.', 'app/agent/latency.py')
    skip_redundant_synthesis: bool = setting(False, 'boolean', 'Skip redundant abstention synthesis on clean out-of-corpus submit_answer abstentions and substantive well-cited answers, and avoid redundant coverage rewrites when confrontation and outcome are already covered.', 'app/agent/latency.py')
    smart_index_tools: bool = setting(False, 'boolean', 'Use query-centered snippets for search results and auto-resolve passage IDs mistakenly passed to read_scene to avoid wasted turns.', 'app/agent/latency.py')
    index_prefill: bool = setting(False, 'boolean', 'Pre-retrieve top BM25, dense semantic, and question-matched entity-card leads in prepare_question before Turn 1 to eliminate exploratory LLM turns.', 'app/agent/latency.py')
    compact_tool_schemas: bool = setting(False, 'boolean', 'Use compact tool schemas (9 active index tools) and a concise system prompt to cut starting prompt tokens and reduce output verbosity.', 'app/agent/latency.py')

    skip_prefilled_abstention_synthesis: bool = setting(False, 'boolean', 'Skip rewriting an explicit no-evidence submission after completed prefill and scene retrieval when evidence lacks the question terms.', 'app/agent/latency.py')
    first_pass_citations: bool = setting(False, 'boolean', 'Require sentence-level citations in the first answer to avoid a separate synthesis repair.', 'app/agent/latency.py')
    disable_unused_indexes: bool = setting(False, 'boolean', 'Remove entity-card, entity fact-source, and passage name-statistics indexes and their tool schemas from the agent pipeline.', 'app/agent/latency.py')
    prune_unuseful_retrieval: bool = setting(False, 'boolean', 'Gate low-relevance initial scene and prefill hits by rerank score, skip redundant sequence prechecks, and stop searching once evidence answers the question.', 'app/agent/latency.py')
    prefill_turn1_fastpath: bool = setting(False, 'boolean', 'Replace the conflicting read_passage prompt rule so the agent answers directly on Turn 1 when prefilled passages already state the complete answer, and relax min_tool_calls to 1 for prefilled submissions (commit 14b60bc; default True in v2.32).', 'app/agent/latency.py')
    parallel_retrieval_fastpath: bool = setting(False, 'boolean', 'Share query embeddings within a question, run index_prefill concurrently with initial_scene_probe, prefetch batched semantic_search calls in parallel, and use INT8 dynamic-quantized CPU cross-encoder reranking (commit e727912; default True in v2.32).', 'app/agent/latency.py')
    backend_dedup_fastpath: bool = setting(False, 'boolean', 'Skip redundant dispatch rehydration on cache bypass, resolve read_passage windows in a single O(1) cached passage/section table lookup, and cache scene_member_lookup without altering tool payloads (commit 4438d2d; default True in v2.32).', 'app/agent/latency.py')
    skip_wasted_coverage_rewrite: bool = setting(False, 'boolean', 'Skip redundant coverage-rewrite synthesis calls when the answer is already substantive (>=180 chars), well-cited (>=2 inline passage IDs), and not an abstention (commit e79ad86; default True in v2.32).', 'app/agent/latency.py')
    native_plain_text_answers: bool = setting(False, 'boolean', 'Remove submit_answer from tool schemas and accept direct plain-text cited replies and plain-text abstentions to eliminate double-writing answer text (commit 9c7c1e5; default True in v2.33).', 'app/agent/latency.py')
    compact_tool_outputs: bool = setting(False, 'boolean', 'Format search, scene, and read_passage tool outputs as compact flat text lines and stub already-shown passage snippets and scene summaries to cut per-turn prompt-eval tokens (commit 469acd5; default True in v2.33).', 'app/agent/latency.py')
    fast_retrieval_rerank: bool = setting(False, 'boolean', 'Cache positive Qdrant collection existence checks and use INT8 dynamic-quantized cross-encoder reranking in synthesis and moment paths while preserving full 30-candidate recall (commits 5a8e42a, f9a29e7; default True in v2.33).', 'app/agent/latency.py')
    turn5_tail_fixes: bool = setting(False, 'boolean', 'Enable direct false-premise resolution on Turn 1 when premise_evidence confirms the subject is alive, zero-hit misspelled-name recovery under disable_unused_indexes, and concise 5-scene overview prefill for broad summary/list queries (commit f9a29e7; default True in v2.33).', 'app/agent/latency.py')
    parallel_prechecks_and_tools: bool = setting(False, 'boolean', 'Extract explicit pronoun-safe when/while moment clauses without the redundant LLM rewrite call and extend parallel tool prefetching to mixed semantic_search, keyword_search, and search_scenes batches (commits 3dd1230, f31195c; default True in v2.33).', 'app/agent/latency.py')
    streaming_tool_pipeline: bool = setting(False, 'boolean', 'Stream Ollama chat responses on tool-selection turns and launch read-only search/scene tool prefetches as soon as each tool call finishes streaming, overlapping retrieval with remaining LLM decode (commit 1ac2d73; default True in v2.33).', 'app/agent/latency.py')
    full_evidence_finalization: bool = setting(False, 'boolean', 'Use complete selected passages in synthesis and always-on submission verification instead of the legacy 900-character cap; enabled in released v2.34.', 'app/agent/submission.py')
    tool_free_budget_answer: bool = setting(False, 'boolean', 'Omit tool schemas during preserve_cache budget-answer generation while retaining conversation history; may reduce provider prompt-cache reuse; enabled in released v2.34.', 'app/agent/latency.py')
    teacher_entity_prefill: bool = setting(False, 'boolean', 'Opt-in Turn-1 prefill and support-passage loading from an audited entity-claims-v2 teacher entity index.', 'app/retrieval/teacher_indexes.py')
    teacher_events_prefill: bool = setting(False, 'boolean', 'Opt-in Turn-1 prefill and support-passage loading from audited teacher extracted events.', 'app/retrieval/teacher_indexes.py')
    teacher_hierarchy_prefill: bool = setting(False, 'boolean', 'Opt-in Turn-1 prefill and support-passage loading from audited teacher hierarchical summaries and plot reversals.', 'app/retrieval/teacher_indexes.py')
    teacher_hierarchy_broad_prefill: bool = setting(False, 'boolean', 'Opt-in corpus/document fallback and cached semantic matching in teacher hierarchical summary prefill for ambiguous and overview questions.', 'app/retrieval/teacher_indexes.py')
    teacher_hierarchy_tool: bool = setting(False, 'boolean', 'Expose a corpus-agnostic get_summary tool backed by teacher hierarchical summaries with a scoped prompt hint.', 'app/agent/latency.py')
    teacher_events_broad_prefill: bool = setting(False, 'boolean', 'Opt-in cached semantic matching, deeper chronological slices, and broad-timeline fallback in teacher extracted-events prefill.', 'app/retrieval/teacher_indexes.py')
    teacher_events_tool: bool = setting(False, 'boolean', 'Expose a corpus-agnostic search_timeline tool backed by teacher extracted events with a scoped prompt hint.', 'app/agent/latency.py')
    use_teacher_entity_cards: bool = setting(False, 'boolean', 'Auto-resolve the active corpus teacher entity-card artifact from data/<corpus>/teacher-indexes/manifest.json.', 'app/pipelines/resolver.py')
    use_teacher_scenes: bool = setting(False, 'boolean', 'Auto-resolve the active corpus teacher scene collection from data/<corpus>/teacher-indexes/manifest.json.', 'app/pipelines/resolver.py')
    use_teacher_events: bool = setting(False, 'boolean', 'Auto-resolve the active corpus teacher extracted-events catalog from data/<corpus>/teacher-indexes/manifest.json.', 'app/pipelines/resolver.py')
    use_teacher_hierarchy: bool = setting(False, 'boolean', 'Auto-resolve the active corpus teacher hierarchical-summaries artifact from data/<corpus>/teacher-indexes/manifest.json.', 'app/pipelines/resolver.py')
    teacher_compact_grounding: bool = setting(False, 'boolean', 'Use compact Turn-1 teacher prefill budgets, passage-strict citation grounding rules, and tighter coverage-rewrite skipping for fast single-turn answers.', 'app/agent/latency.py')
    prefill_gap_tool_escalation: bool = setting(False, 'boolean', 'Force search/read_passage tool escalation whenever Turn-1 prefill does NOT explicitly state a requested fine-grained detail; prevents guessing or abstaining from insufficient prefill.', 'app/agent/latency.py')
    strict_out_of_corpus_abstention: bool = setting(False, 'boolean', 'Force strict abstention for out-of-corpus questions; never answer general knowledge from pretraining memory or fabricate citations.', 'app/agent/latency.py')
    passage_strict_inline_citations: bool = setting(False, 'boolean', 'Require every factual sentence to have an inline [xxxxxxxx] citation using exact 8-char passage IDs; cited passage must literally state the claim, not just be topically related.', 'app/agent/latency.py')
    concise_grounded_answers: bool = setting(False, 'boolean', 'Require concise direct answers without preamble, unrequested background, or repetitive recaps while preserving required facts and exact inline passage citations.', 'app/agent/latency.py')
    clean_uncited_review: bool = setting(False, 'boolean', 'Accept corpus-agnostic meta/help/clarification replies and natural contraction abstentions without redundant no-tool nudges, and filter generic filler stopwords when checking whether evidence matches question terms before abstention synthesis.', 'app/agent/latency.py')
    location_metadata_prefill: bool = setting(False, 'boolean', 'Resolve explicit chapter/section and paragraph references in the question directly against cached passage metadata during Turn-1 prefill and include the target passage with its immediately preceding passage.', 'app/agent/latency.py')
    neighbour_tail_reading: bool = setting(False, 'boolean', 'Keep the tail (with paragraph breaks) of preceding neighbours in read_passage instead of truncating their end at 350 characters, and attach grounded entity-card name resolution when the opened passage itself contains no named person.', 'app/agent/tools/reading.py')

    def __post_init__(self) -> None:
        validate_settings(self)

    def with_model(self, model: str) -> AgentSettings:
        return type(self)(**{**self.__dict__, 'model': model})


@dataclass(frozen=True)
class RuntimeLimits:
    nudge_limit: int = setting(2, 'nudges', 'Shared allowance for minimum-investigation and no-tool nudges.', 'app/agent/execution.py', minimum=0)
    compaction_recent_tools: int = setting(6, 'messages', 'Latest tool messages kept intact; compaction does not impose a final input bound.', 'app/context/conversation.py', minimum=1)
    compaction_chars: int = setting(22000, 'characters', 'Content-size trigger; excludes tool schemas and structured tool arguments.', 'app/context/conversation.py', minimum=0, approximate_tokens=True)
    compaction_ids: int = setting(8, 'IDs', 'Maximum matching passage IDs retained per older compacted tool result.', 'app/context/conversation.py', minimum=0)
    tool_result_chars: int = setting(9000, 'characters', 'Displayed JSON payload prefix before the existing ellipsis; not a tokenizer limit.', 'app/agent/protocol.py', minimum=0, approximate_tokens=True)
    http_connect_seconds: int = setting(10, 'seconds', 'Connection timeout for answering-agent HTTP calls.', 'app/models/agent.py', minimum=1)
    ollama_read_seconds: int = setting(900, 'seconds', 'Ollama answering-agent HTTP read timeout.', 'app/models/agent.py', minimum=1)
    openai_chat_read_seconds: int = setting(180, 'seconds', 'OpenAI Chat Completions HTTP read timeout.', 'app/models/agent.py', minimum=1)
    openai_responses_read_seconds: int = setting(300, 'seconds', 'OpenAI Responses HTTP read timeout.', 'app/models/agent.py', minimum=1)

    def __post_init__(self) -> None:
        validate_settings(self)


RUNTIME_LIMITS = RuntimeLimits()


def runtime_limits() -> RuntimeLimits:
    return RUNTIME_LIMITS


def runtime_settings_manifest() -> dict[str, Any]:
    return asdict(runtime_limits())


def validate_agent_value(name: str, value: Any) -> None:
    item = next(item for item in fields(AgentSettings) if item.name == name)
    item.metadata['definition'].validate(name, value, type(item.default))
