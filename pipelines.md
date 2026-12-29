# Pipeline catalog

The default is v2.65, carrying forward v2.64 (`qwen4:35b-a3b`) with corpus-agnostic location metadata prefill (`location_metadata_prefill`) and preceding-neighbour tail reading with unnamed-target entity resolution (`neighbour_tail_reading`). Adopted on 2026-12-29 after controlled screening (`1.0000` vs `0.7500` correctness, `4.19s` vs `7.37s` mean latency, `2.12s` vs `4.96s` TTFT), Full-90 four-dataset validation (`0.7889` vs `0.7611` citation support, `6.86s` vs `6.99s` mean TTFT, `0/90` location false positives, `0/90` failures), and explicit user approval. Historical released definitions remain unchanged.

```json
{
  "default": "v2.65"
}
```

## Version 2.16 — conversation handoff

```text
{
  "id": "v2.16",
  "status": "released",
  "engine": "agent",
  "flow": [
    {
      "name": "connection pre-check",
      "when": "always checks the question; gathers facts for a connection cue"
    },
    {
      "name": "true account pre-check",
      "when": "always checks the question; gathers facts for a death or crime cue"
    },
    {
      "name": "premise probe",
      "when": "for questions that presume a killing, retrieves direct survival evidence"
    },
    {
      "name": "direct premise resolution",
      "when": "premise_early_stop is enabled and a passage directly confirms the supposed victim is alive"
    },
    {
      "name": "sequence pre-check",
      "when": "always checks the question; gathers sequence facts for a place event"
    },
    {
      "name": "moment pre-check",
      "when": "always checks the question; gathers moment facts for a detail cue"
    },
    {
      "name": "minimum tool nudge",
      "when": "reply has no tool calls and tool count is below minimum"
    },
    {
      "name": "coverage check",
      "when": "reply has no tool calls and evidence exists"
    },
    {
      "name": "submission verification",
      "when": "cited or submitted answer has passage ids; v2.11 verifies each submission"
    },
    {
      "name": "no tool nudge",
      "when": "reply has no usable citation ids and fewer than two nudges ran"
    },
    {
      "name": "name check message",
      "when": "find_names returns a likely spelling not yet resolved"
    },
    {
      "name": "forced answer",
      "when": "timeout, turn budget, or tool budget is reached; answer from the compacted agent conversation without tools"
    },
    {
      "name": "search progress check",
      "when": "a search repeats a hypothesis with little new evidence"
    },
    {
      "name": "coverage rewrite",
      "when": "sequence answer lacks confrontation or three sequence stages"
    },
    {
      "name": "abstention synthesis",
      "when": "answer lacks citations, abstains, or has no passage ids while evidence exists"
    },
    {
      "name": "query-aware evidence reranking",
      "when": "reranks synthesis evidence using question and retrieval queries attached to evidence"
    }
  ],
  "agent": {
    "model": "qwen3.6:35b",
    "tools": [
      "semantic_search",
      "keyword_search",
      "expand_query",
      "search_scenes",
      "read_scene",
      "scene_moment",
      "true_account",
      "entity_card",
      "find_connections",
      "find_names",
      "read_passage",
      "read_chapter",
      "submit_answer"
    ],
    "max_turns": 10,
    "max_tool_calls": 16,
    "min_tool_calls": 4,
    "timeout_seconds": 900.0,
    "context_length": 16384,
    "num_predict": 1600,
    "think": false,
    "snippet_chars": 300,
    "instruction_fingerprint": "e45b61a77dea658e04f29a7327294072d8416f3398877bd5c9676b6dea9fbc1e",
    "provider": "ollama",
    "scene_candidate_count": 30,
    "initial_scene_probe": true,
    "premise_early_stop": false,
    "conversation_handoff_fingerprint": "c418d9c241c3e7c049465c1de926ca911c810af96a2082e8077bce0c4b4123e6"
  },
  "settings": {
    "retrieval_mode": "full",
    "hyde": true,
    "expansion_count": 3,
    "name_completion": true,
    "scene_search_hits": 10,
    "scene_window": 6,
    "scene_stride": 3,
    "passage_chars": 1200,
    "min_passage_chars": 400,
    "passage_overlap": 0,
    "generation": {
      "temperature": 0.0,
      "context_length": 8192,
      "output_budgets": [
        4096,
        8192
      ]
    },
    "parallel_transformations": false,
    "scene_thinking": false
  },
  "prompts": {},
  "index": {
    "collection": null,
    "corpus_checksum": null
  },
  "models": {
    "embedding_model": {
      "name": "sentence-transformers/multi-qa-MiniLM-L6-cos-v1",
      "revision": "b207367332321f8e44f96e224ef15bc607f4dbf0"
    },
    "reranker_model": {
      "name": "cross-encoder/ms-marco-MiniLM-L-6-v2",
      "revision": "233902d25c440f23af6f7d6e94d2946bac0bee0a"
    },
    "generation_model": {
      "digest": "500a1f067a9f782620b40bee6f7b0c89e17ae61f686b92c24933e4ca4b2b8b41",
      "name": "qwen3:8b",
      "revision": null
    },
    "scene_summary_model": {
      "digest": null,
      "name": "gemma4:26b",
      "revision": null
    }
  },
  "notes": "Released based on v2.15. On timeout, turn budget, or tool budget, generate the answer from the compacted agent conversation instead of a separately selected evidence digest. Earlier tool results may still be compacted."
}
```

## Maintenance identity

The November 2026 cleanup retains v2.16 behavior and migrates its instruction
protection from all source-file string literals to an explicit instruction
manifest: current system/synthesis prompts, tool schemas, transformation
templates, and named message-building helpers. The instruction and catalog
checksums change deliberately; historical manifests are not rewritten.
Source fingerprints and Git revisions distinguish maintenance revisions.
Conversation handoff retains its separate byte-level fingerprint.

## Version 2.17 — LangGraph candidate

```text
{
  "id": "v2.17",
  "status": "released",
  "engine": "agent",
  "flow": [
    {
      "name": "prepare"
    },
    {
      "name": "decide"
    },
    {
      "name": "select"
    },
    {
      "name": "tools"
    },
    {
      "name": "review"
    },
    {
      "name": "budget"
    },
    {
      "name": "final"
    }
  ],
  "agent": {
    "model": "qwen3.6:35b",
    "tools": [
      "semantic_search",
      "keyword_search",
      "expand_query",
      "search_scenes",
      "read_scene",
      "scene_moment",
      "true_account",
      "entity_card",
      "find_connections",
      "find_names",
      "read_passage",
      "read_chapter",
      "submit_answer"
    ],
    "max_turns": 10,
    "max_tool_calls": 16,
    "min_tool_calls": 4,
    "timeout_seconds": 900.0,
    "context_length": 16384,
    "num_predict": 1600,
    "think": false,
    "snippet_chars": 300,
    "instruction_fingerprint": "f0491a8c7fb1b31599ca554d332f2ab247b7d4f25954327d2daaaa097f35d209",
    "provider": "ollama",
    "scene_candidate_count": 30,
    "initial_scene_probe": true,
    "conversation_handoff_fingerprint": "c418d9c241c3e7c049465c1de926ca911c810af96a2082e8077bce0c4b4123e6",
    "reasoning_effort": "none"
  },
  "settings": {
    "retrieval_mode": "full",
    "hyde": true,
    "expansion_count": 3,
    "name_completion": true,
    "scene_search_hits": 10,
    "scene_window": 6,
    "scene_stride": 3,
    "passage_chars": 1200,
    "min_passage_chars": 400,
    "passage_overlap": 0,
    "generation": {
      "temperature": 0.0,
      "context_length": 8192,
      "output_budgets": [
        4096,
        8192
      ]
    },
    "parallel_transformations": false,
    "scene_thinking": false
  },
  "prompts": {},
  "index": {
    "collection": null,
    "corpus_checksum": null
  },
  "models": {
    "embedding_model": {
      "name": "sentence-transformers/multi-qa-MiniLM-L6-cos-v1",
      "revision": "b207367332321f8e44f96e224ef15bc607f4dbf0"
    },
    "reranker_model": {
      "name": "cross-encoder/ms-marco-MiniLM-L-6-v2",
      "revision": "233902d25c440f23af6f7d6e94d2946bac0bee0a"
    },
    "generation_model": {
      "digest": "500a1f067a9f782620b40bee6f7b0c89e17ae61f686b92c24933e4ca4b2b8b41",
      "name": "qwen3:8b",
      "revision": null
    },
    "scene_summary_model": {
      "digest": null,
      "name": "gemma4:26b",
      "revision": null
    }
  },
  "notes": "Explicit opt-in LangGraph candidate; registered as released for catalog integrity only. Acceptance and deployment remain pending. Sequential tools and exact v2.16 conversation handoff; unused early-stop removed."
}
```

## Version 2.171 — expanded-answer prompt candidate

```text
{
  "id": "v2.171",
  "status": "released",
  "engine": "agent",
  "flow": [
    {
      "name": "prepare"
    },
    {
      "name": "decide"
    },
    {
      "name": "select"
    },
    {
      "name": "tools"
    },
    {
      "name": "review"
    },
    {
      "name": "budget"
    },
    {
      "name": "final"
    }
  ],
  "agent": {
    "model": "qwen3.6:35b",
    "tools": [
      "semantic_search",
      "keyword_search",
      "expand_query",
      "search_scenes",
      "read_scene",
      "scene_moment",
      "true_account",
      "entity_card",
      "find_connections",
      "find_names",
      "read_passage",
      "read_chapter",
      "submit_answer"
    ],
    "max_turns": 10,
    "max_tool_calls": 16,
    "min_tool_calls": 4,
    "timeout_seconds": 900.0,
    "context_length": 16384,
    "num_predict": 1600,
    "think": false,
    "snippet_chars": 300,
    "instruction_fingerprint": "bdcdd25df1a26ca033b96cf99dfc8bc03aafaa2fad70287d75c87ffe84c26fce",
    "provider": "ollama",
    "scene_candidate_count": 30,
    "initial_scene_probe": true,
    "conversation_handoff_fingerprint": "c418d9c241c3e7c049465c1de926ca911c810af96a2082e8077bce0c4b4123e6",
    "reasoning_effort": "none"
  },
  "settings": {
    "retrieval_mode": "full",
    "hyde": true,
    "expansion_count": 3,
    "name_completion": true,
    "scene_search_hits": 10,
    "scene_window": 6,
    "scene_stride": 3,
    "passage_chars": 1200,
    "min_passage_chars": 400,
    "passage_overlap": 0,
    "generation": {
      "temperature": 0.0,
      "context_length": 8192,
      "output_budgets": [
        4096,
        8192
      ]
    },
    "parallel_transformations": false,
    "scene_thinking": false
  },
  "prompts": {},
  "index": {
    "collection": null,
    "corpus_checksum": null
  },
  "models": {
    "embedding_model": {
      "name": "sentence-transformers/multi-qa-MiniLM-L6-cos-v1",
      "revision": "b207367332321f8e44f96e224ef15bc607f4dbf0"
    },
    "reranker_model": {
      "name": "cross-encoder/ms-marco-MiniLM-L-6-v2",
      "revision": "233902d25c440f23af6f7d6e94d2946bac0bee0a"
    },
    "generation_model": {
      "digest": "500a1f067a9f782620b40bee6f7b0c89e17ae61f686b92c24933e4ca4b2b8b41",
      "name": "qwen3:8b",
      "revision": null
    },
    "scene_summary_model": {
      "digest": null,
      "name": "gemma4:26b",
      "revision": null
    }
  },
  "notes": "Explicit opt-in LangGraph prompt candidate; registered as released for catalog integrity only. Acceptance and deployment remain pending. Uses the expanded-answer prompt; v2.16 and v2.17 retain their pinned prompt."
}
```

## Version 2.18 — expanded-answer LangGraph release

```text
{
  "id": "v2.18",
  "status": "released",
  "engine": "agent",
  "flow": [
    {
      "name": "prepare"
    },
    {
      "name": "decide"
    },
    {
      "name": "select"
    },
    {
      "name": "tools"
    },
    {
      "name": "review"
    },
    {
      "name": "budget"
    },
    {
      "name": "final"
    }
  ],
  "agent": {
    "model": "qwen3.6:35b",
    "tools": [
      "semantic_search",
      "keyword_search",
      "expand_query",
      "search_scenes",
      "read_scene",
      "scene_moment",
      "true_account",
      "entity_card",
      "find_connections",
      "find_names",
      "read_passage",
      "read_chapter",
      "submit_answer"
    ],
    "max_turns": 10,
    "max_tool_calls": 16,
    "min_tool_calls": 4,
    "timeout_seconds": 900.0,
    "context_length": 16384,
    "num_predict": 1600,
    "think": false,
    "snippet_chars": 300,
    "instruction_fingerprint": "bdcdd25df1a26ca033b96cf99dfc8bc03aafaa2fad70287d75c87ffe84c26fce",
    "provider": "ollama",
    "scene_candidate_count": 30,
    "initial_scene_probe": true,
    "conversation_handoff_fingerprint": "c418d9c241c3e7c049465c1de926ca911c810af96a2082e8077bce0c4b4123e6",
    "reasoning_effort": "none"
  },
  "settings": {
    "retrieval_mode": "full",
    "hyde": true,
    "expansion_count": 3,
    "name_completion": true,
    "scene_search_hits": 10,
    "scene_window": 6,
    "scene_stride": 3,
    "passage_chars": 1200,
    "min_passage_chars": 400,
    "passage_overlap": 0,
    "generation": {
      "temperature": 0.0,
      "context_length": 8192,
      "output_budgets": [
        4096,
        8192
      ]
    },
    "parallel_transformations": false,
    "scene_thinking": false
  },
  "prompts": {},
  "index": {
    "collection": null,
    "corpus_checksum": null
  },
  "models": {
    "embedding_model": {
      "name": "sentence-transformers/multi-qa-MiniLM-L6-cos-v1",
      "revision": "b207367332321f8e44f96e224ef15bc607f4dbf0"
    },
    "reranker_model": {
      "name": "cross-encoder/ms-marco-MiniLM-L-6-v2",
      "revision": "233902d25c440f23af6f7d6e94d2946bac0bee0a"
    },
    "generation_model": {
      "digest": "500a1f067a9f782620b40bee6f7b0c89e17ae61f686b92c24933e4ca4b2b8b41",
      "name": "qwen3:8b",
      "revision": null
    },
    "scene_summary_model": {
      "digest": null,
      "name": "gemma4:26b",
      "revision": null
    }
  },
  "notes": "Released as the default pipeline on 2026-11-30. Uses the expanded-answer prompt while preserving the v2.16/v2.17 prompt identities."
}
```

## Version 2.19 — Luna default

```text
{
  "id": "v2.19",
  "status": "released",
  "engine": "agent",
  "flow": [
    {
      "name": "prepare"
    },
    {
      "name": "decide"
    },
    {
      "name": "select"
    },
    {
      "name": "tools"
    },
    {
      "name": "review"
    },
    {
      "name": "budget"
    },
    {
      "name": "final"
    }
  ],
  "agent": {
    "model": "gpt-6-luna",
    "tools": [
      "semantic_search",
      "keyword_search",
      "expand_query",
      "search_scenes",
      "read_scene",
      "scene_moment",
      "true_account",
      "entity_card",
      "find_connections",
      "find_names",
      "read_passage",
      "read_chapter",
      "submit_answer"
    ],
    "max_turns": 10,
    "max_tool_calls": 16,
    "min_tool_calls": 4,
    "timeout_seconds": 900.0,
    "context_length": 16384,
    "num_predict": 1600,
    "think": false,
    "snippet_chars": 300,
    "instruction_fingerprint": "bdcdd25df1a26ca033b96cf99dfc8bc03aafaa2fad70287d75c87ffe84c26fce",
    "provider": "openai",
    "scene_candidate_count": 30,
    "initial_scene_probe": true,
    "conversation_handoff_fingerprint": "c418d9c241c3e7c049465c1de926ca911c810af96a2082e8077bce0c4b4123e6",
    "reasoning_effort": "high"
  },
  "settings": {
    "retrieval_mode": "full",
    "hyde": true,
    "expansion_count": 3,
    "name_completion": true,
    "scene_search_hits": 10,
    "scene_window": 6,
    "scene_stride": 3,
    "passage_chars": 1200,
    "min_passage_chars": 400,
    "passage_overlap": 0,
    "generation": {
      "temperature": 0.0,
      "context_length": 8192,
      "output_budgets": [
        4096,
        8192
      ]
    },
    "parallel_transformations": false,
    "scene_thinking": false
  },
  "prompts": {},
  "index": {
    "collection": null,
    "corpus_checksum": null
  },
  "models": {
    "embedding_model": {
      "name": "sentence-transformers/multi-qa-MiniLM-L6-cos-v1",
      "revision": "b207367332321f8e44f96e224ef15bc607f4dbf0"
    },
    "reranker_model": {
      "name": "cross-encoder/ms-marco-MiniLM-L-6-v2",
      "revision": "233902d25c440f23af6f7d6e94d2946bac0bee0a"
    },
    "generation_model": {
      "digest": "500a1f067a9f782620b40bee6f7b0c89e17ae61f686b92c24933e4ca4b2b8b41",
      "name": "qwen3:8b",
      "revision": null
    },
    "scene_summary_model": {
      "digest": null,
      "name": "gemma4:26b",
      "revision": null
    }
  },
  "notes": "OpenAI GPT-6 Luna is the default answering model. Local Ollama remains selectable."
}
```

## Version 2.20 — combined Luna speed settings

```text
{
  "id": "v2.20",
  "status": "released",
  "engine": "agent",
  "flow": [
    {
      "name": "prepare"
    },
    {
      "name": "decide"
    },
    {
      "name": "select"
    },
    {
      "name": "tools"
    },
    {
      "name": "review"
    },
    {
      "name": "budget"
    },
    {
      "name": "final"
    }
  ],
  "agent": {
    "model": "gpt-6-luna",
    "tools": [
      "semantic_search",
      "keyword_search",
      "expand_query",
      "search_scenes",
      "read_scene",
      "scene_moment",
      "true_account",
      "entity_card",
      "find_connections",
      "find_names",
      "read_passage",
      "read_chapter",
      "submit_answer"
    ],
    "max_turns": 5,
    "max_tool_calls": 16,
    "min_tool_calls": 4,
    "timeout_seconds": 900.0,
    "context_length": 16384,
    "num_predict": 1600,
    "think": false,
    "snippet_chars": 300,
    "instruction_fingerprint": "bdcdd25df1a26ca033b96cf99dfc8bc03aafaa2fad70287d75c87ffe84c26fce",
    "provider": "openai",
    "scene_candidate_count": 30,
    "initial_scene_probe": true,
    "conversation_handoff_fingerprint": "c418d9c241c3e7c049465c1de926ca911c810af96a2082e8077bce0c4b4123e6",
    "reasoning_effort": "none",
    "straightforward_min_tool_calls": 1
  },
  "settings": {
    "retrieval_mode": "full",
    "hyde": true,
    "expansion_count": 3,
    "name_completion": true,
    "scene_search_hits": 10,
    "scene_window": 6,
    "scene_stride": 3,
    "passage_chars": 1200,
    "min_passage_chars": 400,
    "passage_overlap": 0,
    "generation": {
      "temperature": 0.0,
      "context_length": 8192,
      "output_budgets": [
        4096,
        8192
      ]
    },
    "parallel_transformations": false,
    "scene_thinking": false
  },
  "prompts": {},
  "index": {
    "collection": null,
    "corpus_checksum": null
  },
  "models": {
    "embedding_model": {
      "name": "sentence-transformers/multi-qa-MiniLM-L6-cos-v1",
      "revision": "b207367332321f8e44f96e224ef15bc607f4dbf0"
    },
    "reranker_model": {
      "name": "cross-encoder/ms-marco-MiniLM-L-6-v2",
      "revision": "233902d25c440f23af6f7d6e94d2946bac0bee0a"
    },
    "generation_model": {
      "digest": "500a1f067a9f782620b40bee6f7b0c89e17ae61f686b92c24933e4ca4b2b8b41",
      "name": "qwen3:8b",
      "revision": null
    },
    "scene_summary_model": {
      "digest": null,
      "name": "gemma4:26b",
      "revision": null
    }
  },
  "notes": "Released as the default pipeline on 2026-12-02. Uses GPT-6 Luna with a five-turn ceiling, no reasoning effort, and a one-tool-call floor for wording-classified single-atomic-fact questions; the general minimum remains four calls."
}
```

## Version 2.21 — Qwen4 compounded latency and grounding optimizations

```text
{
  "id": "v2.21",
  "status": "released",
  "engine": "agent",
  "flow": [
    {
      "name": "prepare"
    },
    {
      "name": "decide"
    },
    {
      "name": "select"
    },
    {
      "name": "tools"
    },
    {
      "name": "review"
    },
    {
      "name": "budget"
    },
    {
      "name": "final"
    }
  ],
  "agent": {
    "model": "qwen4:35b-a3b",
    "tools": [
      "semantic_search",
      "keyword_search",
      "expand_query",
      "search_scenes",
      "read_scene",
      "scene_moment",
      "true_account",
      "entity_card",
      "find_connections",
      "find_names",
      "read_passage",
      "read_chapter",
      "submit_answer"
    ],
    "max_turns": 5,
    "max_tool_calls": 16,
    "min_tool_calls": 2,
    "timeout_seconds": 900.0,
    "context_length": 16384,
    "num_predict": 1600,
    "think": false,
    "snippet_chars": 300,
    "instruction_fingerprint": "bdcdd25df1a26ca033b96cf99dfc8bc03aafaa2fad70287d75c87ffe84c26fce",
    "provider": "ollama",
    "scene_candidate_count": 30,
    "initial_scene_probe": true,
    "conversation_handoff_fingerprint": "c418d9c241c3e7c049465c1de926ca911c810af96a2082e8077bce0c4b4123e6",
    "reasoning_effort": "none",
    "straightforward_min_tool_calls": 1,
    "final_turn_warning": true,
    "budget_handoff_mode": "preserve_cache",
    "verification_mode": "off",
    "preserve_kv_cache_compaction": true,
    "skip_redundant_synthesis": true,
    "smart_index_tools": true,
    "index_prefill": true,
    "compact_tool_schemas": true
  },
  "settings": {
    "retrieval_mode": "full",
    "hyde": true,
    "expansion_count": 3,
    "name_completion": true,
    "scene_search_hits": 10,
    "scene_window": 6,
    "scene_stride": 3,
    "passage_chars": 1200,
    "min_passage_chars": 400,
    "passage_overlap": 0,
    "generation": {
      "temperature": 0.0,
      "context_length": 8192,
      "output_budgets": [
        4096,
        8192
      ]
    },
    "parallel_transformations": false,
    "scene_thinking": false
  },
  "prompts": {},
  "index": {
    "collection": null,
    "corpus_checksum": null
  },
  "models": {
    "embedding_model": {
      "name": "sentence-transformers/multi-qa-MiniLM-L6-cos-v1",
      "revision": "b207367332321f8e44f96e224ef15bc607f4dbf0"
    },
    "reranker_model": {
      "name": "cross-encoder/ms-marco-MiniLM-L-6-v2",
      "revision": "233902d25c440f23af6f7d6e94d2946bac0bee0a"
    },
    "generation_model": {
      "digest": "500a1f067a9f782620b40bee6f7b0c89e17ae61f686b92c24933e4ca4b2b8b41",
      "name": "qwen3:8b",
      "revision": null
    },
    "scene_summary_model": {
      "digest": null,
      "name": "gemma4:26b",
      "revision": null
    }
  },
  "notes": "Released as the default pipeline on 2026-12-09. Uses local Ollama qwen4:35b-a3b with compounded KV-cache preservation, pre-Turn-1 index prefill, compact 9-tool schemas, query-centered index tools with Qdrant scene-context disambiguation, min_tool_calls=2, verification_mode=off, and skip_redundant_synthesis. OpenAI GPT-6 Luna remains selectable via agent_provider=openai."
}
```

## Version 2.22 — generalized sequence, account, and prompt wording

```text
{
  "id": "v2.22",
  "status": "released",
  "engine": "agent",
  "flow": [
    {
      "name": "prepare"
    },
    {
      "name": "decide"
    },
    {
      "name": "select"
    },
    {
      "name": "tools"
    },
    {
      "name": "review"
    },
    {
      "name": "budget"
    },
    {
      "name": "final"
    }
  ],
  "agent": {
    "model": "qwen4:35b-a3b",
    "tools": [
      "semantic_search",
      "keyword_search",
      "expand_query",
      "search_scenes",
      "read_scene",
      "scene_moment",
      "true_account",
      "entity_card",
      "find_connections",
      "find_names",
      "read_passage",
      "read_chapter",
      "submit_answer"
    ],
    "max_turns": 5,
    "max_tool_calls": 16,
    "min_tool_calls": 2,
    "timeout_seconds": 900.0,
    "context_length": 16384,
    "num_predict": 1600,
    "think": false,
    "snippet_chars": 300,
    "instruction_fingerprint": "514767947a4817ed1348869c2941b776f1f24074575b45ae85a38a4e620561e7",
    "provider": "ollama",
    "scene_candidate_count": 30,
    "initial_scene_probe": true,
    "conversation_handoff_fingerprint": "c418d9c241c3e7c049465c1de926ca911c810af96a2082e8077bce0c4b4123e6",
    "reasoning_effort": "none",
    "straightforward_min_tool_calls": 1,
    "final_turn_warning": true,
    "budget_handoff_mode": "preserve_cache",
    "verification_mode": "off",
    "preserve_kv_cache_compaction": true,
    "skip_redundant_synthesis": true,
    "smart_index_tools": true,
    "index_prefill": true,
    "compact_tool_schemas": true
  },
  "settings": {
    "retrieval_mode": "full",
    "hyde": true,
    "expansion_count": 3,
    "name_completion": true,
    "scene_search_hits": 10,
    "scene_window": 6,
    "scene_stride": 3,
    "passage_chars": 1200,
    "min_passage_chars": 400,
    "passage_overlap": 0,
    "generation": {
      "temperature": 0.0,
      "context_length": 8192,
      "output_budgets": [
        4096,
        8192
      ]
    },
    "parallel_transformations": false,
    "scene_thinking": false
  },
  "prompts": {},
  "index": {
    "collection": null,
    "corpus_checksum": null
  },
  "models": {
    "embedding_model": {
      "name": "sentence-transformers/multi-qa-MiniLM-L6-cos-v1",
      "revision": "b207367332321f8e44f96e224ef15bc607f4dbf0"
    },
    "reranker_model": {
      "name": "cross-encoder/ms-marco-MiniLM-L-6-v2",
      "revision": "233902d25c440f23af6f7d6e94d2946bac0bee0a"
    },
    "generation_model": {
      "digest": "500a1f067a9f782620b40bee6f7b0c89e17ae61f686b92c24933e4ca4b2b8b41",
      "name": "qwen3:8b",
      "revision": null
    },
    "scene_summary_model": {
      "digest": null,
      "name": "gemma4:26b",
      "revision": null
    }
  },
  "notes": "Released as the default pipeline on 2026-12-10. Builds on v2.21 with generalized corpus-agnostic wording in sequence pre-check, system prompts, coverage queries/stage words, true_account event/reveal cues, and tool schemas. OpenAI GPT-6 Luna remains selectable via agent_provider=openai."
}
```

## Version 2.23 — generalized entity-name, citation, and event prompt examples

```text
{
  "id": "v2.23",
  "status": "released",
  "engine": "agent",
  "flow": [
    {
      "name": "prepare"
    },
    {
      "name": "decide"
    },
    {
      "name": "select"
    },
    {
      "name": "tools"
    },
    {
      "name": "review"
    },
    {
      "name": "budget"
    },
    {
      "name": "final"
    }
  ],
  "agent": {
    "model": "qwen4:35b-a3b",
    "tools": [
      "semantic_search",
      "keyword_search",
      "expand_query",
      "search_scenes",
      "read_scene",
      "scene_moment",
      "true_account",
      "entity_card",
      "find_connections",
      "find_names",
      "read_passage",
      "read_chapter",
      "submit_answer"
    ],
    "max_turns": 5,
    "max_tool_calls": 16,
    "min_tool_calls": 2,
    "timeout_seconds": 900.0,
    "context_length": 16384,
    "num_predict": 1600,
    "think": false,
    "snippet_chars": 300,
    "instruction_fingerprint": "5c7fd0365eee3068cfdd2096fc13692fd13407ea04c025af2e7d502f8e2926a3",
    "provider": "ollama",
    "scene_candidate_count": 30,
    "initial_scene_probe": true,
    "conversation_handoff_fingerprint": "c418d9c241c3e7c049465c1de926ca911c810af96a2082e8077bce0c4b4123e6",
    "reasoning_effort": "none",
    "straightforward_min_tool_calls": 1,
    "final_turn_warning": true,
    "budget_handoff_mode": "preserve_cache",
    "verification_mode": "off",
    "preserve_kv_cache_compaction": true,
    "skip_redundant_synthesis": true,
    "smart_index_tools": true,
    "index_prefill": true,
    "compact_tool_schemas": true
  },
  "settings": {
    "retrieval_mode": "full",
    "hyde": true,
    "expansion_count": 3,
    "name_completion": true,
    "scene_search_hits": 10,
    "scene_window": 6,
    "scene_stride": 3,
    "passage_chars": 1200,
    "min_passage_chars": 400,
    "passage_overlap": 0,
    "generation": {
      "temperature": 0.0,
      "context_length": 8192,
      "output_budgets": [
        4096,
        8192
      ]
    },
    "parallel_transformations": false,
    "scene_thinking": false
  },
  "prompts": {},
  "index": {
    "collection": null,
    "corpus_checksum": null
  },
  "models": {
    "embedding_model": {
      "name": "sentence-transformers/multi-qa-MiniLM-L6-cos-v1",
      "revision": "b207367332321f8e44f96e224ef15bc607f4dbf0"
    },
    "reranker_model": {
      "name": "cross-encoder/ms-marco-MiniLM-L-6-v2",
      "revision": "233902d25c440f23af6f7d6e94d2946bac0bee0a"
    },
    "generation_model": {
      "digest": "500a1f067a9f782620b40bee6f7b0c89e17ae61f686b92c24933e4ca4b2b8b41",
      "name": "qwen3:8b",
      "revision": null
    },
    "scene_summary_model": {
      "digest": null,
      "name": "gemma4:26b",
      "revision": null
    }
  },
  "notes": "Released as the default pipeline on 2026-12-11. Builds on v2.22 by replacing corpus-specific entity-name, citation, surname, and event prompt/schema examples with generalized wording. OpenAI GPT-6 Luna remains selectable via agent_provider=openai."
}
```

## Version 2.24 — generalized true-account reveal and official cues

```text
{
  "id": "v2.24",
  "status": "released",
  "engine": "agent",
  "flow": [
    {
      "name": "prepare"
    },
    {
      "name": "decide"
    },
    {
      "name": "select"
    },
    {
      "name": "tools"
    },
    {
      "name": "review"
    },
    {
      "name": "budget"
    },
    {
      "name": "final"
    }
  ],
  "agent": {
    "model": "qwen4:35b-a3b",
    "tools": [
      "semantic_search",
      "keyword_search",
      "expand_query",
      "search_scenes",
      "read_scene",
      "scene_moment",
      "true_account",
      "entity_card",
      "find_connections",
      "find_names",
      "read_passage",
      "read_chapter",
      "submit_answer"
    ],
    "max_turns": 5,
    "max_tool_calls": 16,
    "min_tool_calls": 2,
    "timeout_seconds": 900.0,
    "context_length": 16384,
    "num_predict": 1600,
    "think": false,
    "snippet_chars": 300,
    "instruction_fingerprint": "5c7fd0365eee3068cfdd2096fc13692fd13407ea04c025af2e7d502f8e2926a3",
    "provider": "ollama",
    "scene_candidate_count": 30,
    "initial_scene_probe": true,
    "conversation_handoff_fingerprint": "c418d9c241c3e7c049465c1de926ca911c810af96a2082e8077bce0c4b4123e6",
    "reasoning_effort": "none",
    "straightforward_min_tool_calls": 1,
    "final_turn_warning": true,
    "budget_handoff_mode": "preserve_cache",
    "verification_mode": "off",
    "preserve_kv_cache_compaction": true,
    "skip_redundant_synthesis": true,
    "smart_index_tools": true,
    "index_prefill": true,
    "compact_tool_schemas": true
  },
  "settings": {
    "retrieval_mode": "full",
    "hyde": true,
    "expansion_count": 3,
    "name_completion": true,
    "scene_search_hits": 10,
    "scene_window": 6,
    "scene_stride": 3,
    "passage_chars": 1200,
    "min_passage_chars": 400,
    "passage_overlap": 0,
    "generation": {
      "temperature": 0.0,
      "context_length": 8192,
      "output_budgets": [
        4096,
        8192
      ]
    },
    "parallel_transformations": false,
    "scene_thinking": false
  },
  "prompts": {},
  "index": {
    "collection": null,
    "corpus_checksum": null
  },
  "models": {
    "embedding_model": {
      "name": "sentence-transformers/multi-qa-MiniLM-L6-cos-v1",
      "revision": "b207367332321f8e44f96e224ef15bc607f4dbf0"
    },
    "reranker_model": {
      "name": "cross-encoder/ms-marco-MiniLM-L-6-v2",
      "revision": "233902d25c440f23af6f7d6e94d2946bac0bee0a"
    },
    "generation_model": {
      "digest": "500a1f067a9f782620b40bee6f7b0c89e17ae61f686b92c24933e4ca4b2b8b41",
      "name": "qwen3:8b",
      "revision": null
    },
    "scene_summary_model": {
      "digest": null,
      "name": "gemma4:26b",
      "revision": null
    }
  },
  "notes": "Released as the default pipeline on 2026-12-11. Builds on v2.23 by replacing the remaining corpus-specific true_account reveal/official cues ('held him/her under', 'rowing boat') with generalized cues ('shov*', 'suffocat*', 'smother*', 'mishap', 'reportedly', 'apparent*', 'natural causes'). OpenAI GPT-6 Luna remains selectable via agent_provider=openai."
}
```

## Version 2.25 — generalized true_account prompt and schema example

```text
{
  "id": "v2.25",
  "status": "released",
  "engine": "agent",
  "flow": [
    {
      "name": "prepare"
    },
    {
      "name": "decide"
    },
    {
      "name": "select"
    },
    {
      "name": "tools"
    },
    {
      "name": "review"
    },
    {
      "name": "budget"
    },
    {
      "name": "final"
    }
  ],
  "agent": {
    "model": "qwen4:35b-a3b",
    "tools": [
      "semantic_search",
      "keyword_search",
      "expand_query",
      "search_scenes",
      "read_scene",
      "scene_moment",
      "true_account",
      "entity_card",
      "find_connections",
      "find_names",
      "read_passage",
      "read_chapter",
      "submit_answer"
    ],
    "max_turns": 5,
    "max_tool_calls": 16,
    "min_tool_calls": 2,
    "timeout_seconds": 900.0,
    "context_length": 16384,
    "num_predict": 1600,
    "think": false,
    "snippet_chars": 300,
    "instruction_fingerprint": "74d898fca9a86bbbeca6b22bdf7908ddb08bdfd9d351fd26de3d2cd9b0ca965f",
    "provider": "ollama",
    "scene_candidate_count": 30,
    "initial_scene_probe": true,
    "conversation_handoff_fingerprint": "c418d9c241c3e7c049465c1de926ca911c810af96a2082e8077bce0c4b4123e6",
    "reasoning_effort": "none",
    "straightforward_min_tool_calls": 1,
    "final_turn_warning": true,
    "budget_handoff_mode": "preserve_cache",
    "verification_mode": "off",
    "preserve_kv_cache_compaction": true,
    "skip_redundant_synthesis": true,
    "smart_index_tools": true,
    "index_prefill": true,
    "compact_tool_schemas": true
  },
  "settings": {
    "retrieval_mode": "full",
    "hyde": true,
    "expansion_count": 3,
    "name_completion": true,
    "scene_search_hits": 10,
    "scene_window": 6,
    "scene_stride": 3,
    "passage_chars": 1200,
    "min_passage_chars": 400,
    "passage_overlap": 0,
    "generation": {
      "temperature": 0.0,
      "context_length": 8192,
      "output_budgets": [
        4096,
        8192
      ]
    },
    "parallel_transformations": false,
    "scene_thinking": false
  },
  "prompts": {},
  "index": {
    "collection": null,
    "corpus_checksum": null
  },
  "models": {
    "embedding_model": {
      "name": "sentence-transformers/multi-qa-MiniLM-L6-cos-v1",
      "revision": "b207367332321f8e44f96e224ef15bc607f4dbf0"
    },
    "reranker_model": {
      "name": "cross-encoder/ms-marco-MiniLM-L-6-v2",
      "revision": "233902d25c440f23af6f7d6e94d2946bac0bee0a"
    },
    "generation_model": {
      "digest": "500a1f067a9f782620b40bee6f7b0c89e17ae61f686b92c24933e4ca4b2b8b41",
      "name": "qwen3:8b",
      "revision": null
    },
    "scene_summary_model": {
      "digest": null,
      "name": "gemma4:26b",
      "revision": null
    }
  },
  "notes": "Released as the default pipeline on 2026-12-11. Builds on v2.24 by replacing the corpus-specific 'Harriet drowned her father' example in SYSTEM_PROMPT, agent-system.txt, and true_account tool schema with a generic actor-event placeholder. OpenAI GPT-6 Luna remains selectable via agent_provider=openai."
}
```

## Version 2.26 — generalized scene_moment and keyword_search prompt examples

```text
{
  "id": "v2.26",
  "status": "released",
  "engine": "agent",
  "flow": [
    {
      "name": "prepare"
    },
    {
      "name": "decide"
    },
    {
      "name": "select"
    },
    {
      "name": "tools"
    },
    {
      "name": "review"
    },
    {
      "name": "budget"
    },
    {
      "name": "final"
    }
  ],
  "agent": {
    "model": "qwen4:35b-a3b",
    "tools": [
      "semantic_search",
      "keyword_search",
      "expand_query",
      "search_scenes",
      "read_scene",
      "scene_moment",
      "true_account",
      "entity_card",
      "find_connections",
      "find_names",
      "read_passage",
      "read_chapter",
      "submit_answer"
    ],
    "max_turns": 5,
    "max_tool_calls": 16,
    "min_tool_calls": 2,
    "timeout_seconds": 900.0,
    "context_length": 16384,
    "num_predict": 1600,
    "think": false,
    "snippet_chars": 300,
    "instruction_fingerprint": "b4b7c7a5f6abc443cdfed2bda659fe87c1df30604ecb8f19a4dfd1148aa88f54",
    "provider": "ollama",
    "scene_candidate_count": 30,
    "initial_scene_probe": true,
    "conversation_handoff_fingerprint": "c418d9c241c3e7c049465c1de926ca911c810af96a2082e8077bce0c4b4123e6",
    "reasoning_effort": "none",
    "straightforward_min_tool_calls": 1,
    "final_turn_warning": true,
    "budget_handoff_mode": "preserve_cache",
    "verification_mode": "off",
    "preserve_kv_cache_compaction": true,
    "skip_redundant_synthesis": true,
    "smart_index_tools": true,
    "index_prefill": true,
    "compact_tool_schemas": true
  },
  "settings": {
    "retrieval_mode": "full",
    "hyde": true,
    "expansion_count": 3,
    "name_completion": true,
    "scene_search_hits": 10,
    "scene_window": 6,
    "scene_stride": 3,
    "passage_chars": 1200,
    "min_passage_chars": 400,
    "passage_overlap": 0,
    "generation": {
      "temperature": 0.0,
      "context_length": 8192,
      "output_budgets": [
        4096,
        8192
      ]
    },
    "parallel_transformations": false,
    "scene_thinking": false
  },
  "prompts": {},
  "index": {
    "collection": null,
    "corpus_checksum": null
  },
  "models": {
    "embedding_model": {
      "name": "sentence-transformers/multi-qa-MiniLM-L6-cos-v1",
      "revision": "b207367332321f8e44f96e224ef15bc607f4dbf0"
    },
    "reranker_model": {
      "name": "cross-encoder/ms-marco-MiniLM-L-6-v2",
      "revision": "233902d25c440f23af6f7d6e94d2946bac0bee0a"
    },
    "generation_model": {
      "digest": "500a1f067a9f782620b40bee6f7b0c89e17ae61f686b92c24933e4ca4b2b8b41",
      "name": "qwen3:8b",
      "revision": null
    },
    "scene_summary_model": {
      "digest": null,
      "name": "gemma4:26b",
      "revision": null
    }
  },
  "notes": "Released as the default pipeline on 2026-12-11. Builds on v2.25 by replacing the remaining corpus-specific scene_moment and keyword_search examples in SYSTEM_PROMPT and agent-system.txt with generalized wording. OpenAI GPT-6 Luna remains selectable via agent_provider=openai."
}
```

## Version 2.27 — remove corpus-specific stopword from search progress hint

```json
{
  "id": "v2.27",
  "status": "released",
  "engine": "agent",
  "flow": [
    {
      "name": "prepare"
    },
    {
      "name": "decide"
    },
    {
      "name": "select"
    },
    {
      "name": "tools"
    },
    {
      "name": "review"
    },
    {
      "name": "budget"
    },
    {
      "name": "final"
    }
  ],
  "agent": {
    "model": "qwen4:35b-a3b",
    "tools": [
      "semantic_search",
      "keyword_search",
      "expand_query",
      "search_scenes",
      "read_scene",
      "scene_moment",
      "true_account",
      "entity_card",
      "find_connections",
      "find_names",
      "read_passage",
      "read_chapter",
      "submit_answer"
    ],
    "max_turns": 5,
    "max_tool_calls": 16,
    "min_tool_calls": 2,
    "timeout_seconds": 900.0,
    "context_length": 16384,
    "num_predict": 1600,
    "think": false,
    "snippet_chars": 300,
    "instruction_fingerprint": "201d22aca9e6bfb6908f9f8a2913ded3f55d7b133e1e2ddb17d36060685675a7",
    "provider": "ollama",
    "scene_candidate_count": 30,
    "initial_scene_probe": true,
    "conversation_handoff_fingerprint": "c418d9c241c3e7c049465c1de926ca911c810af96a2082e8077bce0c4b4123e6",
    "reasoning_effort": "none",
    "straightforward_min_tool_calls": 1,
    "final_turn_warning": true,
    "budget_handoff_mode": "preserve_cache",
    "verification_mode": "off",
    "preserve_kv_cache_compaction": true,
    "skip_redundant_synthesis": true,
    "smart_index_tools": true,
    "index_prefill": true,
    "compact_tool_schemas": true
  },
  "settings": {
    "retrieval_mode": "full",
    "hyde": true,
    "expansion_count": 3,
    "name_completion": true,
    "scene_search_hits": 10,
    "scene_window": 6,
    "scene_stride": 3,
    "passage_chars": 1200,
    "min_passage_chars": 400,
    "passage_overlap": 0,
    "generation": {
      "temperature": 0.0,
      "context_length": 8192,
      "output_budgets": [
        4096,
        8192
      ]
    },
    "parallel_transformations": false,
    "scene_thinking": false
  },
  "prompts": {},
  "index": {
    "collection": null,
    "corpus_checksum": null
  },
  "models": {
    "embedding_model": {
      "name": "sentence-transformers/multi-qa-MiniLM-L6-cos-v1",
      "revision": "b207367332321f8e44f96e224ef15bc607f4dbf0"
    },
    "reranker_model": {
      "name": "cross-encoder/ms-marco-MiniLM-L-6-v2",
      "revision": "233902d25c440f23af6f7d6e94d2946bac0bee0a"
    },
    "generation_model": {
      "digest": "500a1f067a9f782620b40bee6f7b0c89e17ae61f686b92c24933e4ca4b2b8b41",
      "name": "qwen3:8b",
      "revision": null
    },
    "scene_summary_model": {
      "digest": null,
      "name": "gemma4:26b",
      "revision": null
    }
  },
  "notes": "Released as the default pipeline on 2026-12-11. Builds on v2.26 by removing the corpus-specific 'vanger' stopword from _search_progress_hint in app/agent/submission.py. OpenAI GPT-6 Luna remains selectable via agent_provider=openai."
}
```

## Version 2.28 — citation instruction and abstention skip

```json
{
  "id": "v2.28",
  "status": "released",
  "engine": "agent",
  "flow": [
    {
      "name": "prepare"
    },
    {
      "name": "decide"
    },
    {
      "name": "select"
    },
    {
      "name": "tools"
    },
    {
      "name": "review"
    },
    {
      "name": "budget"
    },
    {
      "name": "final"
    }
  ],
  "agent": {
    "model": "qwen4:35b-a3b",
    "tools": [
      "semantic_search",
      "keyword_search",
      "expand_query",
      "search_scenes",
      "read_scene",
      "scene_moment",
      "true_account",
      "entity_card",
      "find_connections",
      "find_names",
      "read_passage",
      "read_chapter",
      "submit_answer"
    ],
    "max_turns": 5,
    "max_tool_calls": 16,
    "min_tool_calls": 2,
    "timeout_seconds": 900.0,
    "context_length": 16384,
    "num_predict": 1600,
    "think": false,
    "snippet_chars": 300,
    "instruction_fingerprint": "201d22aca9e6bfb6908f9f8a2913ded3f55d7b133e1e2ddb17d36060685675a7",
    "provider": "ollama",
    "scene_candidate_count": 30,
    "initial_scene_probe": true,
    "conversation_handoff_fingerprint": "c418d9c241c3e7c049465c1de926ca911c810af96a2082e8077bce0c4b4123e6",
    "reasoning_effort": "none",
    "straightforward_min_tool_calls": 1,
    "final_turn_warning": true,
    "budget_handoff_mode": "preserve_cache",
    "verification_mode": "off",
    "preserve_kv_cache_compaction": true,
    "skip_redundant_synthesis": true,
    "smart_index_tools": true,
    "index_prefill": true,
    "compact_tool_schemas": true,
    "first_pass_citations": true,
    "skip_prefilled_abstention_synthesis": true
  },
  "settings": {
    "retrieval_mode": "full",
    "hyde": true,
    "expansion_count": 3,
    "name_completion": true,
    "scene_search_hits": 10,
    "scene_window": 6,
    "scene_stride": 3,
    "passage_chars": 1200,
    "min_passage_chars": 400,
    "passage_overlap": 0,
    "generation": {
      "temperature": 0.0,
      "context_length": 8192,
      "output_budgets": [
        4096,
        8192
      ]
    },
    "parallel_transformations": false,
    "scene_thinking": false
  },
  "prompts": {},
  "index": {
    "collection": null,
    "corpus_checksum": null
  },
  "models": {
    "embedding_model": {
      "name": "sentence-transformers/multi-qa-MiniLM-L6-cos-v1",
      "revision": "b207367332321f8e44f96e224ef15bc607f4dbf0"
    },
    "reranker_model": {
      "name": "cross-encoder/ms-marco-MiniLM-L-6-v2",
      "revision": "233902d25c440f23af6f7d6e94d2946bac0bee0a"
    },
    "generation_model": {
      "digest": "500a1f067a9f782620b40bee6f7b0c89e17ae61f686b92c24933e4ca4b2b8b41",
      "name": "qwen3:8b",
      "revision": null
    },
    "scene_summary_model": {
      "digest": null,
      "name": "gemma4:26b",
      "revision": null
    }
  },
  "notes": "Released as the default on 2026-12-15 by explicit user adoption. Identical to v2.27 except first-pass citation instructions and skipping synthesis for qualifying prefilled abstentions. Matches configs/lead1-final-combined.json; full results and documented regressions are in docs/latency-improvements/2026-12-14-lead1-controlled-experiment-summary.md."
}
```


## Version 2.29 — current agent implementation fingerprint

```json
{
  "id": "v2.29",
  "status": "released",
  "engine": "agent",
  "flow": [
    {
      "name": "prepare"
    },
    {
      "name": "decide"
    },
    {
      "name": "select"
    },
    {
      "name": "tools"
    },
    {
      "name": "review"
    },
    {
      "name": "budget"
    },
    {
      "name": "final"
    }
  ],
  "agent": {
    "model": "qwen4:35b-a3b",
    "tools": [
      "semantic_search",
      "keyword_search",
      "expand_query",
      "search_scenes",
      "read_scene",
      "scene_moment",
      "true_account",
      "entity_card",
      "find_connections",
      "find_names",
      "read_passage",
      "read_chapter",
      "submit_answer"
    ],
    "max_turns": 5,
    "max_tool_calls": 16,
    "min_tool_calls": 2,
    "timeout_seconds": 900.0,
    "context_length": 16384,
    "num_predict": 1600,
    "think": false,
    "snippet_chars": 300,
    "instruction_fingerprint": "e3c94a46dc5f050c334ff00da00719326acb6147738331f8fc4c54ed2fb7dac2",
    "provider": "ollama",
    "scene_candidate_count": 30,
    "initial_scene_probe": true,
    "conversation_handoff_fingerprint": "c418d9c241c3e7c049465c1de926ca911c810af96a2082e8077bce0c4b4123e6",
    "reasoning_effort": "none",
    "straightforward_min_tool_calls": 1,
    "final_turn_warning": true,
    "budget_handoff_mode": "preserve_cache",
    "verification_mode": "off",
    "preserve_kv_cache_compaction": true,
    "skip_redundant_synthesis": true,
    "smart_index_tools": true,
    "index_prefill": true,
    "compact_tool_schemas": true,
    "first_pass_citations": true,
    "skip_prefilled_abstention_synthesis": true
  },
  "settings": {
    "retrieval_mode": "full",
    "hyde": true,
    "expansion_count": 3,
    "name_completion": true,
    "scene_search_hits": 10,
    "scene_window": 6,
    "scene_stride": 3,
    "passage_chars": 1200,
    "min_passage_chars": 400,
    "passage_overlap": 0,
    "generation": {
      "temperature": 0.0,
      "context_length": 8192,
      "output_budgets": [
        4096,
        8192
      ]
    },
    "parallel_transformations": false,
    "scene_thinking": false
  },
  "prompts": {},
  "index": {
    "collection": null,
    "corpus_checksum": null
  },
  "models": {
    "embedding_model": {
      "name": "sentence-transformers/multi-qa-MiniLM-L6-cos-v1",
      "revision": "b207367332321f8e44f96e224ef15bc607f4dbf0"
    },
    "reranker_model": {
      "name": "cross-encoder/ms-marco-MiniLM-L-6-v2",
      "revision": "233902d25c440f23af6f7d6e94d2946bac0bee0a"
    },
    "generation_model": {
      "digest": "500a1f067a9f782620b40bee6f7b0c89e17ae61f686b92c24933e4ca4b2b8b41",
      "name": "qwen3:8b",
      "revision": null
    },
    "scene_summary_model": {
      "digest": null,
      "name": "gemma4:26b",
      "revision": null
    }
  },
  "notes": "Released as the default pipeline on 2026-12-15. Carries forward v2.28 settings with the current agent implementation and its matching instruction fingerprint, so released-version validation accepts the Lead 3 observability changes."
}
```

## Version 2.30 — query transformation model naming

```json
{
  "id": "v2.30",
  "status": "released",
  "engine": "agent",
  "flow": [
    {
      "name": "prepare"
    },
    {
      "name": "decide"
    },
    {
      "name": "select"
    },
    {
      "name": "tools"
    },
    {
      "name": "review"
    },
    {
      "name": "budget"
    },
    {
      "name": "final"
    }
  ],
  "agent": {
    "model": "qwen4:35b-a3b",
    "tools": [
      "semantic_search",
      "keyword_search",
      "expand_query",
      "search_scenes",
      "read_scene",
      "scene_moment",
      "true_account",
      "entity_card",
      "find_connections",
      "find_names",
      "read_passage",
      "read_chapter",
      "submit_answer"
    ],
    "max_turns": 5,
    "max_tool_calls": 16,
    "min_tool_calls": 2,
    "timeout_seconds": 900.0,
    "context_length": 16384,
    "num_predict": 1600,
    "think": false,
    "snippet_chars": 300,
    "instruction_fingerprint": "e3c94a46dc5f050c334ff00da00719326acb6147738331f8fc4c54ed2fb7dac2",
    "provider": "ollama",
    "scene_candidate_count": 30,
    "initial_scene_probe": true,
    "conversation_handoff_fingerprint": "c418d9c241c3e7c049465c1de926ca911c810af96a2082e8077bce0c4b4123e6",
    "reasoning_effort": "none",
    "straightforward_min_tool_calls": 1,
    "final_turn_warning": true,
    "budget_handoff_mode": "preserve_cache",
    "verification_mode": "off",
    "preserve_kv_cache_compaction": true,
    "skip_redundant_synthesis": true,
    "smart_index_tools": true,
    "index_prefill": true,
    "compact_tool_schemas": true,
    "first_pass_citations": true,
    "skip_prefilled_abstention_synthesis": true
  },
  "settings": {
    "retrieval_mode": "full",
    "hyde": true,
    "expansion_count": 3,
    "name_completion": true,
    "scene_search_hits": 10,
    "scene_window": 6,
    "scene_stride": 3,
    "passage_chars": 1200,
    "min_passage_chars": 400,
    "passage_overlap": 0,
    "generation": {
      "temperature": 0.0,
      "context_length": 8192,
      "output_budgets": [
        4096,
        8192
      ]
    },
    "parallel_transformations": false,
    "scene_thinking": false
  },
  "prompts": {},
  "index": {
    "collection": null,
    "corpus_checksum": null
  },
  "models": {
    "embedding_model": {
      "name": "sentence-transformers/multi-qa-MiniLM-L6-cos-v1",
      "revision": "b207367332321f8e44f96e224ef15bc607f4dbf0"
    },
    "reranker_model": {
      "name": "cross-encoder/ms-marco-MiniLM-L-6-v2",
      "revision": "233902d25c440f23af6f7d6e94d2946bac0bee0a"
    },
    "scene_summary_model": {
      "digest": null,
      "name": "gemma4:26b",
      "revision": null
    },
    "query_transformation_model": {
      "digest": "500a1f067a9f782620b40bee6f7b0c89e17ae61f686b92c24933e4ca4b2b8b41",
      "name": "qwen3:8b",
      "revision": null
    }
  },
  "notes": "Released as the default on 2026-12-16; renames generation_model to query_transformation_model without changing model identity or agent behavior."
}
```

## Version 2.31 — unused index removal and low-relevance retrieval pruning

```json
{
  "id": "v2.31",
  "status": "released",
  "engine": "agent",
  "flow": [
    {
      "name": "prepare"
    },
    {
      "name": "decide"
    },
    {
      "name": "select"
    },
    {
      "name": "tools"
    },
    {
      "name": "review"
    },
    {
      "name": "budget"
    },
    {
      "name": "final"
    }
  ],
  "agent": {
    "model": "qwen4:35b-a3b",
    "tools": [
      "semantic_search",
      "keyword_search",
      "expand_query",
      "search_scenes",
      "read_scene",
      "scene_moment",
      "true_account",
      "entity_card",
      "find_connections",
      "find_names",
      "read_passage",
      "read_chapter",
      "submit_answer"
    ],
    "max_turns": 5,
    "max_tool_calls": 16,
    "min_tool_calls": 2,
    "timeout_seconds": 900.0,
    "context_length": 16384,
    "num_predict": 1600,
    "think": false,
    "snippet_chars": 300,
    "instruction_fingerprint": "e3c94a46dc5f050c334ff00da00719326acb6147738331f8fc4c54ed2fb7dac2",
    "provider": "ollama",
    "scene_candidate_count": 30,
    "initial_scene_probe": true,
    "conversation_handoff_fingerprint": "c418d9c241c3e7c049465c1de926ca911c810af96a2082e8077bce0c4b4123e6",
    "reasoning_effort": "none",
    "straightforward_min_tool_calls": 1,
    "final_turn_warning": true,
    "budget_handoff_mode": "preserve_cache",
    "verification_mode": "off",
    "preserve_kv_cache_compaction": true,
    "skip_redundant_synthesis": true,
    "smart_index_tools": true,
    "index_prefill": true,
    "compact_tool_schemas": true,
    "first_pass_citations": true,
    "skip_prefilled_abstention_synthesis": true,
    "disable_unused_indexes": true,
    "prune_unuseful_retrieval": true
  },
  "settings": {
    "retrieval_mode": "full",
    "hyde": true,
    "expansion_count": 3,
    "name_completion": true,
    "scene_search_hits": 10,
    "scene_window": 6,
    "scene_stride": 3,
    "passage_chars": 1200,
    "min_passage_chars": 400,
    "passage_overlap": 0,
    "generation": {
      "temperature": 0.0,
      "context_length": 8192,
      "output_budgets": [
        4096,
        8192
      ]
    },
    "parallel_transformations": false,
    "scene_thinking": false
  },
  "prompts": {},
  "index": {
    "collection": null,
    "corpus_checksum": null
  },
  "models": {
    "embedding_model": {
      "name": "sentence-transformers/multi-qa-MiniLM-L6-cos-v1",
      "revision": "b207367332321f8e44f96e224ef15bc607f4dbf0"
    },
    "reranker_model": {
      "name": "cross-encoder/ms-marco-MiniLM-L-6-v2",
      "revision": "233902d25c440f23af6f7d6e94d2946bac0bee0a"
    },
    "scene_summary_model": {
      "digest": null,
      "name": "gemma4:26b",
      "revision": null
    },
    "query_transformation_model": {
      "digest": "500a1f067a9f782620b40bee6f7b0c89e17ae61f686b92c24933e4ca4b2b8b41",
      "name": "qwen3:8b",
      "revision": null
    }
  },
  "notes": "Released as the default on 2026-12-16; adopts Combined Arm A2+C4 (disable_unused_indexes + prune_unuseful_retrieval), reducing 4-dataset (90-item) mean latency by 15.0% (21.27s to 18.07s) and not-useful index accesses by 96.8% with zero aggregate correctness loss (0.9129 to 0.9128)."
}
```

## Version 2.32 — Turn-1 prefill fastpath, parallel retrieval, backend dedup, and coverage-rewrite skip

```json
{
  "id": "v2.32",
  "status": "released",
  "engine": "agent",
  "flow": [
    {
      "name": "prepare"
    },
    {
      "name": "decide"
    },
    {
      "name": "select"
    },
    {
      "name": "tools"
    },
    {
      "name": "review"
    },
    {
      "name": "budget"
    },
    {
      "name": "final"
    }
  ],
  "agent": {
    "model": "qwen4:35b-a3b",
    "tools": [
      "semantic_search",
      "keyword_search",
      "expand_query",
      "search_scenes",
      "read_scene",
      "scene_moment",
      "true_account",
      "entity_card",
      "find_connections",
      "find_names",
      "read_passage",
      "read_chapter",
      "submit_answer"
    ],
    "max_turns": 5,
    "max_tool_calls": 16,
    "min_tool_calls": 2,
    "timeout_seconds": 900.0,
    "context_length": 16384,
    "num_predict": 1600,
    "think": false,
    "snippet_chars": 300,
    "instruction_fingerprint": "e3c94a46dc5f050c334ff00da00719326acb6147738331f8fc4c54ed2fb7dac2",
    "provider": "ollama",
    "scene_candidate_count": 30,
    "initial_scene_probe": true,
    "conversation_handoff_fingerprint": "c418d9c241c3e7c049465c1de926ca911c810af96a2082e8077bce0c4b4123e6",
    "reasoning_effort": "none",
    "straightforward_min_tool_calls": 1,
    "final_turn_warning": true,
    "budget_handoff_mode": "preserve_cache",
    "verification_mode": "off",
    "preserve_kv_cache_compaction": true,
    "skip_redundant_synthesis": true,
    "smart_index_tools": true,
    "index_prefill": true,
    "compact_tool_schemas": true,
    "first_pass_citations": true,
    "skip_prefilled_abstention_synthesis": true,
    "disable_unused_indexes": true,
    "prune_unuseful_retrieval": true,
    "prefill_turn1_fastpath": true,
    "parallel_retrieval_fastpath": true,
    "backend_dedup_fastpath": true,
    "skip_wasted_coverage_rewrite": true
  },
  "settings": {
    "retrieval_mode": "full",
    "hyde": true,
    "expansion_count": 3,
    "name_completion": true,
    "scene_search_hits": 10,
    "scene_window": 6,
    "scene_stride": 3,
    "passage_chars": 1200,
    "min_passage_chars": 400,
    "passage_overlap": 0,
    "generation": {
      "temperature": 0.0,
      "context_length": 8192,
      "output_budgets": [
        4096,
        8192
      ]
    },
    "parallel_transformations": false,
    "scene_thinking": false
  },
  "prompts": {},
  "index": {
    "collection": null,
    "corpus_checksum": null
  },
  "models": {
    "embedding_model": {
      "name": "sentence-transformers/multi-qa-MiniLM-L6-cos-v1",
      "revision": "b207367332321f8e44f96e224ef15bc607f4dbf0"
    },
    "reranker_model": {
      "name": "cross-encoder/ms-marco-MiniLM-L-6-v2",
      "revision": "233902d25c440f23af6f7d6e94d2946bac0bee0a"
    },
    "scene_summary_model": {
      "digest": null,
      "name": "gemma4:26b",
      "revision": null
    },
    "query_transformation_model": {
      "digest": "500a1f067a9f782620b40bee6f7b0c89e17ae61f686b92c24933e4ca4b2b8b41",
      "name": "qwen3:8b",
      "revision": null
    }
  },
  "notes": "Released as the default on 2026-12-16; adopts Combined Final Bundle (prefill_turn1_fastpath 14b60bc + parallel_retrieval_fastpath e727912 + backend_dedup_fastpath 4438d2d + skip_wasted_coverage_rewrite e79ad86), reducing 4-dataset (90-item) mean latency from 18.07s to 17.20s (-4.9%, median 17.46s to 15.69s -10.2%, QA.csv median 9.91s), non-LLM time by 27.0%, and logical index accesses by 30.8% (1394 to 964) with zero aggregate correctness loss (0.9128 to 0.9125) and higher citation support (0.7444 to 0.7667)."
}
```

## Version 2.33 — Native plain-text answers, compact tool outputs, retrieval caching, Turn-5 tail fixes, parallel prechecks/tools, and streaming tool pipeline

```json
{
  "id": "v2.33",
  "status": "released",
  "engine": "agent",
  "flow": [
    {
      "name": "prepare"
    },
    {
      "name": "decide"
    },
    {
      "name": "select"
    },
    {
      "name": "tools"
    },
    {
      "name": "review"
    },
    {
      "name": "budget"
    },
    {
      "name": "final"
    }
  ],
  "agent": {
    "model": "qwen4:35b-a3b",
    "tools": [
      "semantic_search",
      "keyword_search",
      "expand_query",
      "search_scenes",
      "read_scene",
      "scene_moment",
      "true_account",
      "entity_card",
      "find_connections",
      "find_names",
      "read_passage",
      "read_chapter",
      "submit_answer"
    ],
    "max_turns": 5,
    "max_tool_calls": 16,
    "min_tool_calls": 2,
    "timeout_seconds": 900.0,
    "context_length": 16384,
    "num_predict": 1600,
    "think": false,
    "snippet_chars": 300,
    "instruction_fingerprint": "e3c94a46dc5f050c334ff00da00719326acb6147738331f8fc4c54ed2fb7dac2",
    "provider": "ollama",
    "scene_candidate_count": 30,
    "initial_scene_probe": true,
    "conversation_handoff_fingerprint": "c418d9c241c3e7c049465c1de926ca911c810af96a2082e8077bce0c4b4123e6",
    "reasoning_effort": "none",
    "straightforward_min_tool_calls": 1,
    "final_turn_warning": true,
    "budget_handoff_mode": "preserve_cache",
    "verification_mode": "off",
    "preserve_kv_cache_compaction": true,
    "skip_redundant_synthesis": true,
    "smart_index_tools": true,
    "index_prefill": true,
    "compact_tool_schemas": true,
    "first_pass_citations": true,
    "skip_prefilled_abstention_synthesis": true,
    "disable_unused_indexes": true,
    "prune_unuseful_retrieval": true,
    "prefill_turn1_fastpath": true,
    "parallel_retrieval_fastpath": true,
    "backend_dedup_fastpath": true,
    "skip_wasted_coverage_rewrite": true,
    "native_plain_text_answers": true,
    "compact_tool_outputs": true,
    "fast_retrieval_rerank": true,
    "turn5_tail_fixes": true,
    "parallel_prechecks_and_tools": true,
    "streaming_tool_pipeline": true
  },
  "settings": {
    "retrieval_mode": "full",
    "hyde": true,
    "expansion_count": 3,
    "name_completion": true,
    "scene_search_hits": 10,
    "scene_window": 6,
    "scene_stride": 3,
    "passage_chars": 1200,
    "min_passage_chars": 400,
    "passage_overlap": 0,
    "generation": {
      "temperature": 0.0,
      "context_length": 8192,
      "output_budgets": [
        4096,
        8192
      ]
    },
    "parallel_transformations": false,
    "scene_thinking": false
  },
  "prompts": {},
  "index": {
    "collection": null,
    "corpus_checksum": null
  },
  "models": {
    "embedding_model": {
      "name": "sentence-transformers/multi-qa-MiniLM-L6-cos-v1",
      "revision": "b207367332321f8e44f96e224ef15bc607f4dbf0"
    },
    "reranker_model": {
      "name": "cross-encoder/ms-marco-MiniLM-L-6-v2",
      "revision": "233902d25c440f23af6f7d6e94d2946bac0bee0a"
    },
    "scene_summary_model": {
      "digest": null,
      "name": "gemma4:26b",
      "revision": null
    },
    "query_transformation_model": {
      "digest": "500a1f067a9f782620b40bee6f7b0c89e17ae61f686b92c24933e4ca4b2b8b41",
      "name": "qwen3:8b",
      "revision": null
    }
  },
  "notes": "Released as the default on 2026-12-17; adopts Combined Bundle A single-model optimizations (native_plain_text_answers 9c7c1e5 + compact_tool_outputs 469acd5 + fast_retrieval_rerank 5a8e42a/f9a29e7 + turn5_tail_fixes f9a29e7 + parallel_prechecks_and_tools 3dd1230/f31195c + streaming_tool_pipeline 1ac2d73, plus concurrent retrieval lock fix eccfb0d), reducing 4-dataset (90-item) mean latency from 17.20s to 14.53s (-15.5%, 70/90 faster, QA.csv 14.11s to 11.09s -21.4% / 9.40s median, p90 29.04s to 26.10s), prompt eval by 28.7%, non-LLM time by 19.2%, and decode by 7.9%, while raising mean correctness (0.9125 to 0.9283, +0.0159) and citation support (0.7667 to 0.7697) with zero extra VRAM model."
}
```

## Version v2.34

Released default for complete finalization evidence and tool-free forced answers, adopted on 2026-12-22.

```json
{
  "id": "v2.34",
  "status": "released",
  "engine": "agent",
  "flow": [
    {
      "name": "prepare"
    },
    {
      "name": "decide"
    },
    {
      "name": "select"
    },
    {
      "name": "tools"
    },
    {
      "name": "review"
    },
    {
      "name": "budget"
    },
    {
      "name": "final"
    }
  ],
  "agent": {
    "model": "qwen4:35b-a3b",
    "tools": [
      "semantic_search",
      "keyword_search",
      "expand_query",
      "search_scenes",
      "read_scene",
      "scene_moment",
      "true_account",
      "entity_card",
      "find_connections",
      "find_names",
      "read_passage",
      "read_chapter",
      "submit_answer"
    ],
    "max_turns": 5,
    "max_tool_calls": 16,
    "min_tool_calls": 2,
    "timeout_seconds": 900.0,
    "context_length": 16384,
    "num_predict": 1600,
    "think": false,
    "snippet_chars": 300,
    "instruction_fingerprint": "e3c94a46dc5f050c334ff00da00719326acb6147738331f8fc4c54ed2fb7dac2",
    "provider": "ollama",
    "scene_candidate_count": 30,
    "initial_scene_probe": true,
    "conversation_handoff_fingerprint": "c418d9c241c3e7c049465c1de926ca911c810af96a2082e8077bce0c4b4123e6",
    "reasoning_effort": "none",
    "straightforward_min_tool_calls": 1,
    "final_turn_warning": true,
    "budget_handoff_mode": "preserve_cache",
    "verification_mode": "off",
    "preserve_kv_cache_compaction": true,
    "skip_redundant_synthesis": true,
    "smart_index_tools": true,
    "index_prefill": true,
    "compact_tool_schemas": true,
    "first_pass_citations": true,
    "skip_prefilled_abstention_synthesis": true,
    "disable_unused_indexes": true,
    "prune_unuseful_retrieval": true,
    "prefill_turn1_fastpath": true,
    "parallel_retrieval_fastpath": true,
    "backend_dedup_fastpath": true,
    "skip_wasted_coverage_rewrite": true,
    "native_plain_text_answers": true,
    "compact_tool_outputs": true,
    "fast_retrieval_rerank": true,
    "turn5_tail_fixes": true,
    "parallel_prechecks_and_tools": true,
    "streaming_tool_pipeline": true,
    "full_evidence_finalization": true,
    "tool_free_budget_answer": true
  },
  "settings": {
    "retrieval_mode": "full",
    "hyde": true,
    "expansion_count": 3,
    "name_completion": true,
    "scene_search_hits": 10,
    "scene_window": 6,
    "scene_stride": 3,
    "passage_chars": 1200,
    "min_passage_chars": 400,
    "passage_overlap": 0,
    "generation": {
      "temperature": 0.0,
      "context_length": 8192,
      "output_budgets": [
        4096,
        8192
      ]
    },
    "parallel_transformations": false,
    "scene_thinking": false
  },
  "prompts": {},
  "index": {
    "collection": null,
    "corpus_checksum": null
  },
  "models": {
    "embedding_model": {
      "name": "sentence-transformers/multi-qa-MiniLM-L6-cos-v1",
      "revision": "b207367332321f8e44f96e224ef15bc607f4dbf0"
    },
    "reranker_model": {
      "name": "cross-encoder/ms-marco-MiniLM-L-6-v2",
      "revision": "233902d25c440f23af6f7d6e94d2946bac0bee0a"
    },
    "scene_summary_model": {
      "digest": null,
      "name": "gemma4:26b",
      "revision": null
    },
    "query_transformation_model": {
      "digest": "500a1f067a9f782620b40bee6f7b0c89e17ae61f686b92c24933e4ca4b2b8b41",
      "name": "qwen3:8b",
      "revision": null
    }
  },
  "notes": "Released and adopted as default on 2026-12-22 after user approval. Carries forward v2.33 with full_evidence_finalization and tool_free_budget_answer enabled. Validated across QA.csv (36), Additional Questions (11), set3 (15), and right-set-3 (28): all 90 items completed with zero execution, evaluation, or telemetry errors. Scores and limitations are recorded in docs/experiments/2026-12-22-v2.34-full-validation/README.md. Regression coverage and a live forced-answer request check precede adoption."
}
```

## Version v2.35 — Teacher Entity cards enabled (tools open + Turn-1 prefill, qwen4:35b-a3b)

```json
{
  "id": "v2.35",
  "status": "draft",
  "engine": "agent",
  "flow": [
    {
      "name": "prepare"
    },
    {
      "name": "decide"
    },
    {
      "name": "select"
    },
    {
      "name": "tools"
    },
    {
      "name": "review"
    },
    {
      "name": "budget"
    },
    {
      "name": "final"
    }
  ],
  "agent": {
    "model": "qwen4:35b-a3b",
    "tools": [
      "semantic_search",
      "keyword_search",
      "expand_query",
      "search_scenes",
      "read_scene",
      "scene_moment",
      "true_account",
      "entity_card",
      "find_connections",
      "find_names",
      "read_passage",
      "read_chapter",
      "submit_answer"
    ],
    "max_turns": 5,
    "max_tool_calls": 16,
    "min_tool_calls": 2,
    "timeout_seconds": 900.0,
    "context_length": 16384,
    "num_predict": 1600,
    "think": false,
    "snippet_chars": 300,
    "instruction_fingerprint": "e3c94a46dc5f050c334ff00da00719326acb6147738331f8fc4c54ed2fb7dac2",
    "provider": "ollama",
    "scene_candidate_count": 30,
    "initial_scene_probe": true,
    "conversation_handoff_fingerprint": "c418d9c241c3e7c049465c1de926ca911c810af96a2082e8077bce0c4b4123e6",
    "reasoning_effort": "none",
    "straightforward_min_tool_calls": 1,
    "final_turn_warning": true,
    "budget_handoff_mode": "preserve_cache",
    "verification_mode": "off",
    "preserve_kv_cache_compaction": true,
    "skip_redundant_synthesis": true,
    "smart_index_tools": true,
    "index_prefill": true,
    "compact_tool_schemas": true,
    "first_pass_citations": true,
    "skip_prefilled_abstention_synthesis": true,
    "disable_unused_indexes": false,
    "prune_unuseful_retrieval": true,
    "prefill_turn1_fastpath": true,
    "parallel_retrieval_fastpath": true,
    "backend_dedup_fastpath": true,
    "skip_wasted_coverage_rewrite": true,
    "native_plain_text_answers": true,
    "compact_tool_outputs": true,
    "fast_retrieval_rerank": true,
    "turn5_tail_fixes": true,
    "parallel_prechecks_and_tools": true,
    "streaming_tool_pipeline": true,
    "full_evidence_finalization": true,
    "tool_free_budget_answer": true,
    "use_teacher_entity_cards": true,
    "teacher_entity_prefill": true
  },
  "settings": {
    "retrieval_mode": "full",
    "hyde": true,
    "expansion_count": 3,
    "name_completion": true,
    "scene_search_hits": 10,
    "scene_window": 6,
    "scene_stride": 3,
    "passage_chars": 1200,
    "min_passage_chars": 400,
    "passage_overlap": 0,
    "generation": {
      "temperature": 0.0,
      "context_length": 8192,
      "output_budgets": [
        4096,
        8192
      ]
    },
    "parallel_transformations": false,
    "scene_thinking": false
  },
  "prompts": {},
  "index": {
    "collection": null,
    "corpus_checksum": null
  },
  "models": {
    "embedding_model": {
      "name": "sentence-transformers/multi-qa-MiniLM-L6-cos-v1",
      "revision": "b207367332321f8e44f96e224ef15bc607f4dbf0"
    },
    "reranker_model": {
      "name": "cross-encoder/ms-marco-MiniLM-L-6-v2",
      "revision": "233902d25c440f23af6f7d6e94d2946bac0bee0a"
    },
    "scene_summary_model": {
      "digest": null,
      "name": "gemma4:26b",
      "revision": null
    },
    "query_transformation_model": {
      "digest": "500a1f067a9f782620b40bee6f7b0c89e17ae61f686b92c24933e4ca4b2b8b41",
      "name": "qwen3:8b",
      "revision": null
    }
  },
  "notes": "Draft single-index ablation: opens audited Teacher Entity cards (entity_card/find_connections tools open + Turn-1 grounded prefill) on qwen4:35b-a3b; other indexes unchanged from v2.34."
}
```

## Version v2.36 — Teacher Scene Summary Embeddings enabled (qwen4:35b-a3b)

```json
{
  "id": "v2.36",
  "status": "draft",
  "engine": "agent",
  "flow": [
    {
      "name": "prepare"
    },
    {
      "name": "decide"
    },
    {
      "name": "select"
    },
    {
      "name": "tools"
    },
    {
      "name": "review"
    },
    {
      "name": "budget"
    },
    {
      "name": "final"
    }
  ],
  "agent": {
    "model": "qwen4:35b-a3b",
    "tools": [
      "semantic_search",
      "keyword_search",
      "expand_query",
      "search_scenes",
      "read_scene",
      "scene_moment",
      "true_account",
      "entity_card",
      "find_connections",
      "find_names",
      "read_passage",
      "read_chapter",
      "submit_answer"
    ],
    "max_turns": 5,
    "max_tool_calls": 16,
    "min_tool_calls": 2,
    "timeout_seconds": 900.0,
    "context_length": 16384,
    "num_predict": 1600,
    "think": false,
    "snippet_chars": 300,
    "instruction_fingerprint": "e3c94a46dc5f050c334ff00da00719326acb6147738331f8fc4c54ed2fb7dac2",
    "provider": "ollama",
    "scene_candidate_count": 30,
    "initial_scene_probe": true,
    "conversation_handoff_fingerprint": "c418d9c241c3e7c049465c1de926ca911c810af96a2082e8077bce0c4b4123e6",
    "reasoning_effort": "none",
    "straightforward_min_tool_calls": 1,
    "final_turn_warning": true,
    "budget_handoff_mode": "preserve_cache",
    "verification_mode": "off",
    "preserve_kv_cache_compaction": true,
    "skip_redundant_synthesis": true,
    "smart_index_tools": true,
    "index_prefill": true,
    "compact_tool_schemas": true,
    "first_pass_citations": true,
    "skip_prefilled_abstention_synthesis": true,
    "disable_unused_indexes": true,
    "prune_unuseful_retrieval": true,
    "prefill_turn1_fastpath": true,
    "parallel_retrieval_fastpath": true,
    "backend_dedup_fastpath": true,
    "skip_wasted_coverage_rewrite": true,
    "native_plain_text_answers": true,
    "compact_tool_outputs": true,
    "fast_retrieval_rerank": true,
    "turn5_tail_fixes": true,
    "parallel_prechecks_and_tools": true,
    "streaming_tool_pipeline": true,
    "full_evidence_finalization": true,
    "tool_free_budget_answer": true,
    "use_teacher_scenes": true
  },
  "settings": {
    "retrieval_mode": "full",
    "hyde": true,
    "expansion_count": 3,
    "name_completion": true,
    "scene_search_hits": 10,
    "scene_window": 6,
    "scene_stride": 3,
    "passage_chars": 1200,
    "min_passage_chars": 400,
    "passage_overlap": 0,
    "generation": {
      "temperature": 0.0,
      "context_length": 8192,
      "output_budgets": [
        4096,
        8192
      ]
    },
    "parallel_transformations": false,
    "scene_thinking": false
  },
  "prompts": {},
  "index": {
    "collection": null,
    "corpus_checksum": null
  },
  "models": {
    "embedding_model": {
      "name": "sentence-transformers/multi-qa-MiniLM-L6-cos-v1",
      "revision": "b207367332321f8e44f96e224ef15bc607f4dbf0"
    },
    "reranker_model": {
      "name": "cross-encoder/ms-marco-MiniLM-L-6-v2",
      "revision": "233902d25c440f23af6f7d6e94d2946bac0bee0a"
    },
    "scene_summary_model": {
      "digest": null,
      "name": "gemma4:26b",
      "revision": null
    },
    "query_transformation_model": {
      "digest": "500a1f067a9f782620b40bee6f7b0c89e17ae61f686b92c24933e4ca4b2b8b41",
      "name": "qwen3:8b",
      "revision": null
    }
  },
  "notes": "Draft single-index ablation: switches Scene Summary Embeddings to the audited Teacher scene collection on qwen4:35b-a3b; other indexes unchanged from v2.34."
}
```

## Version v2.37 — Teacher Extracted Events enabled (qwen4:35b-a3b)

```json
{
  "id": "v2.37",
  "status": "draft",
  "engine": "agent",
  "flow": [
    {
      "name": "prepare"
    },
    {
      "name": "decide"
    },
    {
      "name": "select"
    },
    {
      "name": "tools"
    },
    {
      "name": "review"
    },
    {
      "name": "budget"
    },
    {
      "name": "final"
    }
  ],
  "agent": {
    "model": "qwen4:35b-a3b",
    "tools": [
      "semantic_search",
      "keyword_search",
      "expand_query",
      "search_scenes",
      "read_scene",
      "scene_moment",
      "true_account",
      "entity_card",
      "find_connections",
      "find_names",
      "read_passage",
      "read_chapter",
      "submit_answer"
    ],
    "max_turns": 5,
    "max_tool_calls": 16,
    "min_tool_calls": 2,
    "timeout_seconds": 900.0,
    "context_length": 16384,
    "num_predict": 1600,
    "think": false,
    "snippet_chars": 300,
    "instruction_fingerprint": "e3c94a46dc5f050c334ff00da00719326acb6147738331f8fc4c54ed2fb7dac2",
    "provider": "ollama",
    "scene_candidate_count": 30,
    "initial_scene_probe": true,
    "conversation_handoff_fingerprint": "c418d9c241c3e7c049465c1de926ca911c810af96a2082e8077bce0c4b4123e6",
    "reasoning_effort": "none",
    "straightforward_min_tool_calls": 1,
    "final_turn_warning": true,
    "budget_handoff_mode": "preserve_cache",
    "verification_mode": "off",
    "preserve_kv_cache_compaction": true,
    "skip_redundant_synthesis": true,
    "smart_index_tools": true,
    "index_prefill": true,
    "compact_tool_schemas": true,
    "first_pass_citations": true,
    "skip_prefilled_abstention_synthesis": true,
    "disable_unused_indexes": true,
    "prune_unuseful_retrieval": true,
    "prefill_turn1_fastpath": true,
    "parallel_retrieval_fastpath": true,
    "backend_dedup_fastpath": true,
    "skip_wasted_coverage_rewrite": true,
    "native_plain_text_answers": true,
    "compact_tool_outputs": true,
    "fast_retrieval_rerank": true,
    "turn5_tail_fixes": true,
    "parallel_prechecks_and_tools": true,
    "streaming_tool_pipeline": true,
    "full_evidence_finalization": true,
    "tool_free_budget_answer": true,
    "use_teacher_events": true,
    "teacher_events_prefill": true
  },
  "settings": {
    "retrieval_mode": "full",
    "hyde": true,
    "expansion_count": 3,
    "name_completion": true,
    "scene_search_hits": 10,
    "scene_window": 6,
    "scene_stride": 3,
    "passage_chars": 1200,
    "min_passage_chars": 400,
    "passage_overlap": 0,
    "generation": {
      "temperature": 0.0,
      "context_length": 8192,
      "output_budgets": [
        4096,
        8192
      ]
    },
    "parallel_transformations": false,
    "scene_thinking": false
  },
  "prompts": {},
  "index": {
    "collection": null,
    "corpus_checksum": null
  },
  "models": {
    "embedding_model": {
      "name": "sentence-transformers/multi-qa-MiniLM-L6-cos-v1",
      "revision": "b207367332321f8e44f96e224ef15bc607f4dbf0"
    },
    "reranker_model": {
      "name": "cross-encoder/ms-marco-MiniLM-L-6-v2",
      "revision": "233902d25c440f23af6f7d6e94d2946bac0bee0a"
    },
    "scene_summary_model": {
      "digest": null,
      "name": "gemma4:26b",
      "revision": null
    },
    "query_transformation_model": {
      "digest": "500a1f067a9f782620b40bee6f7b0c89e17ae61f686b92c24933e4ca4b2b8b41",
      "name": "qwen3:8b",
      "revision": null
    }
  },
  "notes": "Draft single-index ablation: enables audited Teacher Extracted Events Turn-1 chronological prefill on qwen4:35b-a3b; other indexes unchanged from v2.34."
}
```

## Version v2.38 — Teacher Hierarchical Summaries enabled (qwen4:35b-a3b)

```json
{
  "id": "v2.38",
  "status": "draft",
  "engine": "agent",
  "flow": [
    {
      "name": "prepare"
    },
    {
      "name": "decide"
    },
    {
      "name": "select"
    },
    {
      "name": "tools"
    },
    {
      "name": "review"
    },
    {
      "name": "budget"
    },
    {
      "name": "final"
    }
  ],
  "agent": {
    "model": "qwen4:35b-a3b",
    "tools": [
      "semantic_search",
      "keyword_search",
      "expand_query",
      "search_scenes",
      "read_scene",
      "scene_moment",
      "true_account",
      "entity_card",
      "find_connections",
      "find_names",
      "read_passage",
      "read_chapter",
      "submit_answer"
    ],
    "max_turns": 5,
    "max_tool_calls": 16,
    "min_tool_calls": 2,
    "timeout_seconds": 900.0,
    "context_length": 16384,
    "num_predict": 1600,
    "think": false,
    "snippet_chars": 300,
    "instruction_fingerprint": "e3c94a46dc5f050c334ff00da00719326acb6147738331f8fc4c54ed2fb7dac2",
    "provider": "ollama",
    "scene_candidate_count": 30,
    "initial_scene_probe": true,
    "conversation_handoff_fingerprint": "c418d9c241c3e7c049465c1de926ca911c810af96a2082e8077bce0c4b4123e6",
    "reasoning_effort": "none",
    "straightforward_min_tool_calls": 1,
    "final_turn_warning": true,
    "budget_handoff_mode": "preserve_cache",
    "verification_mode": "off",
    "preserve_kv_cache_compaction": true,
    "skip_redundant_synthesis": true,
    "smart_index_tools": true,
    "index_prefill": true,
    "compact_tool_schemas": true,
    "first_pass_citations": true,
    "skip_prefilled_abstention_synthesis": true,
    "disable_unused_indexes": true,
    "prune_unuseful_retrieval": true,
    "prefill_turn1_fastpath": true,
    "parallel_retrieval_fastpath": true,
    "backend_dedup_fastpath": true,
    "skip_wasted_coverage_rewrite": true,
    "native_plain_text_answers": true,
    "compact_tool_outputs": true,
    "fast_retrieval_rerank": true,
    "turn5_tail_fixes": true,
    "parallel_prechecks_and_tools": true,
    "streaming_tool_pipeline": true,
    "full_evidence_finalization": true,
    "tool_free_budget_answer": true,
    "use_teacher_hierarchy": true,
    "teacher_hierarchy_prefill": true
  },
  "settings": {
    "retrieval_mode": "full",
    "hyde": true,
    "expansion_count": 3,
    "name_completion": true,
    "scene_search_hits": 10,
    "scene_window": 6,
    "scene_stride": 3,
    "passage_chars": 1200,
    "min_passage_chars": 400,
    "passage_overlap": 0,
    "generation": {
      "temperature": 0.0,
      "context_length": 8192,
      "output_budgets": [
        4096,
        8192
      ]
    },
    "parallel_transformations": false,
    "scene_thinking": false
  },
  "prompts": {},
  "index": {
    "collection": null,
    "corpus_checksum": null
  },
  "models": {
    "embedding_model": {
      "name": "sentence-transformers/multi-qa-MiniLM-L6-cos-v1",
      "revision": "b207367332321f8e44f96e224ef15bc607f4dbf0"
    },
    "reranker_model": {
      "name": "cross-encoder/ms-marco-MiniLM-L-6-v2",
      "revision": "233902d25c440f23af6f7d6e94d2946bac0bee0a"
    },
    "scene_summary_model": {
      "digest": null,
      "name": "gemma4:26b",
      "revision": null
    },
    "query_transformation_model": {
      "digest": "500a1f067a9f782620b40bee6f7b0c89e17ae61f686b92c24933e4ca4b2b8b41",
      "name": "qwen3:8b",
      "revision": null
    }
  },
  "notes": "Draft single-index ablation: enables audited Teacher Hierarchical Summaries and plot-reversal prefill on qwen4:35b-a3b; other indexes unchanged from v2.34."
}
```

## Version v2.39 — All four Teacher-Generated indexes enabled with Entity cards open (qwen4:35b-a3b)

```json
{
  "id": "v2.39",
  "status": "draft",
  "engine": "agent",
  "flow": [
    {
      "name": "prepare"
    },
    {
      "name": "decide"
    },
    {
      "name": "select"
    },
    {
      "name": "tools"
    },
    {
      "name": "review"
    },
    {
      "name": "budget"
    },
    {
      "name": "final"
    }
  ],
  "agent": {
    "model": "qwen4:35b-a3b",
    "tools": [
      "semantic_search",
      "keyword_search",
      "expand_query",
      "search_scenes",
      "read_scene",
      "scene_moment",
      "true_account",
      "entity_card",
      "find_connections",
      "find_names",
      "read_passage",
      "read_chapter",
      "submit_answer"
    ],
    "max_turns": 5,
    "max_tool_calls": 16,
    "min_tool_calls": 2,
    "timeout_seconds": 900.0,
    "context_length": 16384,
    "num_predict": 1600,
    "think": false,
    "snippet_chars": 300,
    "instruction_fingerprint": "e3c94a46dc5f050c334ff00da00719326acb6147738331f8fc4c54ed2fb7dac2",
    "provider": "ollama",
    "scene_candidate_count": 30,
    "initial_scene_probe": true,
    "conversation_handoff_fingerprint": "c418d9c241c3e7c049465c1de926ca911c810af96a2082e8077bce0c4b4123e6",
    "reasoning_effort": "none",
    "straightforward_min_tool_calls": 1,
    "final_turn_warning": true,
    "budget_handoff_mode": "preserve_cache",
    "verification_mode": "off",
    "preserve_kv_cache_compaction": true,
    "skip_redundant_synthesis": true,
    "smart_index_tools": true,
    "index_prefill": true,
    "compact_tool_schemas": true,
    "first_pass_citations": true,
    "skip_prefilled_abstention_synthesis": true,
    "disable_unused_indexes": false,
    "prune_unuseful_retrieval": true,
    "prefill_turn1_fastpath": true,
    "parallel_retrieval_fastpath": true,
    "backend_dedup_fastpath": true,
    "skip_wasted_coverage_rewrite": true,
    "native_plain_text_answers": true,
    "compact_tool_outputs": true,
    "fast_retrieval_rerank": true,
    "turn5_tail_fixes": true,
    "parallel_prechecks_and_tools": true,
    "streaming_tool_pipeline": true,
    "full_evidence_finalization": true,
    "tool_free_budget_answer": true,
    "use_teacher_entity_cards": true,
    "teacher_entity_prefill": true,
    "use_teacher_scenes": true,
    "use_teacher_events": true,
    "teacher_events_prefill": true,
    "use_teacher_hierarchy": true,
    "teacher_hierarchy_prefill": true
  },
  "settings": {
    "retrieval_mode": "full",
    "hyde": true,
    "expansion_count": 3,
    "name_completion": true,
    "scene_search_hits": 10,
    "scene_window": 6,
    "scene_stride": 3,
    "passage_chars": 1200,
    "min_passage_chars": 400,
    "passage_overlap": 0,
    "generation": {
      "temperature": 0.0,
      "context_length": 8192,
      "output_budgets": [
        4096,
        8192
      ]
    },
    "parallel_transformations": false,
    "scene_thinking": false
  },
  "prompts": {},
  "index": {
    "collection": null,
    "corpus_checksum": null
  },
  "models": {
    "embedding_model": {
      "name": "sentence-transformers/multi-qa-MiniLM-L6-cos-v1",
      "revision": "b207367332321f8e44f96e224ef15bc607f4dbf0"
    },
    "reranker_model": {
      "name": "cross-encoder/ms-marco-MiniLM-L-6-v2",
      "revision": "233902d25c440f23af6f7d6e94d2946bac0bee0a"
    },
    "scene_summary_model": {
      "digest": null,
      "name": "gemma4:26b",
      "revision": null
    },
    "query_transformation_model": {
      "digest": "500a1f067a9f782620b40bee6f7b0c89e17ae61f686b92c24933e4ca4b2b8b41",
      "name": "qwen3:8b",
      "revision": null
    }
  },
  "notes": "Draft combined Teacher-Generated index pipeline on qwen4:35b-a3b: enables Entity cards (tools open + prefill), Scene Summary Embeddings, Extracted Events, and Hierarchical Summaries."
}
```

## Version v2.40 — All four Teacher-Generated indexes with compact prefill-only tool schema (qwen4:35b-a3b)

```json
{
  "id": "v2.40",
  "status": "draft",
  "engine": "agent",
  "flow": [
    {
      "name": "prepare"
    },
    {
      "name": "decide"
    },
    {
      "name": "select"
    },
    {
      "name": "tools"
    },
    {
      "name": "review"
    },
    {
      "name": "budget"
    },
    {
      "name": "final"
    }
  ],
  "agent": {
    "model": "qwen4:35b-a3b",
    "tools": [
      "semantic_search",
      "keyword_search",
      "expand_query",
      "search_scenes",
      "read_scene",
      "scene_moment",
      "true_account",
      "entity_card",
      "find_connections",
      "find_names",
      "read_passage",
      "read_chapter",
      "submit_answer"
    ],
    "max_turns": 5,
    "max_tool_calls": 16,
    "min_tool_calls": 2,
    "timeout_seconds": 900.0,
    "context_length": 16384,
    "num_predict": 1600,
    "think": false,
    "snippet_chars": 300,
    "instruction_fingerprint": "e3c94a46dc5f050c334ff00da00719326acb6147738331f8fc4c54ed2fb7dac2",
    "provider": "ollama",
    "scene_candidate_count": 30,
    "initial_scene_probe": true,
    "conversation_handoff_fingerprint": "c418d9c241c3e7c049465c1de926ca911c810af96a2082e8077bce0c4b4123e6",
    "reasoning_effort": "none",
    "straightforward_min_tool_calls": 1,
    "final_turn_warning": true,
    "budget_handoff_mode": "preserve_cache",
    "verification_mode": "off",
    "preserve_kv_cache_compaction": true,
    "skip_redundant_synthesis": true,
    "smart_index_tools": true,
    "index_prefill": true,
    "compact_tool_schemas": true,
    "first_pass_citations": true,
    "skip_prefilled_abstention_synthesis": true,
    "disable_unused_indexes": true,
    "prune_unuseful_retrieval": true,
    "prefill_turn1_fastpath": true,
    "parallel_retrieval_fastpath": true,
    "backend_dedup_fastpath": true,
    "skip_wasted_coverage_rewrite": true,
    "native_plain_text_answers": true,
    "compact_tool_outputs": true,
    "fast_retrieval_rerank": true,
    "turn5_tail_fixes": true,
    "parallel_prechecks_and_tools": true,
    "streaming_tool_pipeline": true,
    "full_evidence_finalization": true,
    "tool_free_budget_answer": true,
    "use_teacher_entity_cards": true,
    "teacher_entity_prefill": true,
    "use_teacher_scenes": true,
    "use_teacher_events": true,
    "teacher_events_prefill": true,
    "use_teacher_hierarchy": true,
    "teacher_hierarchy_prefill": true
  },
  "settings": {
    "retrieval_mode": "full",
    "hyde": true,
    "expansion_count": 3,
    "name_completion": true,
    "scene_search_hits": 10,
    "scene_window": 6,
    "scene_stride": 3,
    "passage_chars": 1200,
    "min_passage_chars": 400,
    "passage_overlap": 0,
    "generation": {
      "temperature": 0.0,
      "context_length": 8192,
      "output_budgets": [
        4096,
        8192
      ]
    },
    "parallel_transformations": false,
    "scene_thinking": false
  },
  "prompts": {},
  "index": {
    "collection": null,
    "corpus_checksum": null
  },
  "models": {
    "embedding_model": {
      "name": "sentence-transformers/multi-qa-MiniLM-L6-cos-v1",
      "revision": "b207367332321f8e44f96e224ef15bc607f4dbf0"
    },
    "reranker_model": {
      "name": "cross-encoder/ms-marco-MiniLM-L-6-v2",
      "revision": "233902d25c440f23af6f7d6e94d2946bac0bee0a"
    },
    "scene_summary_model": {
      "digest": null,
      "name": "gemma4:26b",
      "revision": null
    },
    "query_transformation_model": {
      "digest": "500a1f067a9f782620b40bee6f7b0c89e17ae61f686b92c24933e4ca4b2b8b41",
      "name": "qwen3:8b",
      "revision": null
    }
  },
  "notes": "Draft speed-focused variant on qwen4:35b-a3b: enables all four Teacher-Generated indexes via Turn-1 prefill and Teacher scenes while keeping the compact 6-tool schema."
}
```

## Version v2.41 — All four Teacher-Generated indexes on qwen3:8b (Entity cards open)

```json
{
  "id": "v2.41",
  "status": "draft",
  "engine": "agent",
  "flow": [
    {
      "name": "prepare"
    },
    {
      "name": "decide"
    },
    {
      "name": "select"
    },
    {
      "name": "tools"
    },
    {
      "name": "review"
    },
    {
      "name": "budget"
    },
    {
      "name": "final"
    }
  ],
  "agent": {
    "model": "qwen3:8b",
    "tools": [
      "semantic_search",
      "keyword_search",
      "expand_query",
      "search_scenes",
      "read_scene",
      "scene_moment",
      "true_account",
      "entity_card",
      "find_connections",
      "find_names",
      "read_passage",
      "read_chapter",
      "submit_answer"
    ],
    "max_turns": 5,
    "max_tool_calls": 16,
    "min_tool_calls": 2,
    "timeout_seconds": 900.0,
    "context_length": 16384,
    "num_predict": 1600,
    "think": false,
    "snippet_chars": 300,
    "instruction_fingerprint": "e3c94a46dc5f050c334ff00da00719326acb6147738331f8fc4c54ed2fb7dac2",
    "provider": "ollama",
    "scene_candidate_count": 30,
    "initial_scene_probe": true,
    "conversation_handoff_fingerprint": "c418d9c241c3e7c049465c1de926ca911c810af96a2082e8077bce0c4b4123e6",
    "reasoning_effort": "none",
    "straightforward_min_tool_calls": 1,
    "final_turn_warning": true,
    "budget_handoff_mode": "preserve_cache",
    "verification_mode": "off",
    "preserve_kv_cache_compaction": true,
    "skip_redundant_synthesis": true,
    "smart_index_tools": true,
    "index_prefill": true,
    "compact_tool_schemas": true,
    "first_pass_citations": true,
    "skip_prefilled_abstention_synthesis": true,
    "disable_unused_indexes": false,
    "prune_unuseful_retrieval": true,
    "prefill_turn1_fastpath": true,
    "parallel_retrieval_fastpath": true,
    "backend_dedup_fastpath": true,
    "skip_wasted_coverage_rewrite": true,
    "native_plain_text_answers": true,
    "compact_tool_outputs": true,
    "fast_retrieval_rerank": true,
    "turn5_tail_fixes": true,
    "parallel_prechecks_and_tools": true,
    "streaming_tool_pipeline": true,
    "full_evidence_finalization": true,
    "tool_free_budget_answer": true,
    "use_teacher_entity_cards": true,
    "teacher_entity_prefill": true,
    "use_teacher_scenes": true,
    "use_teacher_events": true,
    "teacher_events_prefill": true,
    "use_teacher_hierarchy": true,
    "teacher_hierarchy_prefill": true
  },
  "settings": {
    "retrieval_mode": "full",
    "hyde": true,
    "expansion_count": 3,
    "name_completion": true,
    "scene_search_hits": 10,
    "scene_window": 6,
    "scene_stride": 3,
    "passage_chars": 1200,
    "min_passage_chars": 400,
    "passage_overlap": 0,
    "generation": {
      "temperature": 0.0,
      "context_length": 8192,
      "output_budgets": [
        4096,
        8192
      ]
    },
    "parallel_transformations": false,
    "scene_thinking": false
  },
  "prompts": {},
  "index": {
    "collection": null,
    "corpus_checksum": null
  },
  "models": {
    "embedding_model": {
      "name": "sentence-transformers/multi-qa-MiniLM-L6-cos-v1",
      "revision": "b207367332321f8e44f96e224ef15bc607f4dbf0"
    },
    "reranker_model": {
      "name": "cross-encoder/ms-marco-MiniLM-L-6-v2",
      "revision": "233902d25c440f23af6f7d6e94d2946bac0bee0a"
    },
    "scene_summary_model": {
      "digest": null,
      "name": "gemma4:26b",
      "revision": null
    },
    "query_transformation_model": {
      "digest": "500a1f067a9f782620b40bee6f7b0c89e17ae61f686b92c24933e4ca4b2b8b41",
      "name": "qwen3:8b",
      "revision": null
    }
  },
  "notes": "Draft smaller-model pipeline on qwen3:8b with all four audited Teacher-Generated indexes enabled and Entity cards open, targeting >0.90 correctness under 5-10s."
}
```

## Version v2.42 — All four Teacher-Generated indexes on qwen3:4b-instruct-2507-q4_K_M (Entity cards open)

```json
{
  "id": "v2.42",
  "status": "draft",
  "engine": "agent",
  "flow": [
    {
      "name": "prepare"
    },
    {
      "name": "decide"
    },
    {
      "name": "select"
    },
    {
      "name": "tools"
    },
    {
      "name": "review"
    },
    {
      "name": "budget"
    },
    {
      "name": "final"
    }
  ],
  "agent": {
    "model": "qwen3:4b-instruct-2507-q4_K_M",
    "tools": [
      "semantic_search",
      "keyword_search",
      "expand_query",
      "search_scenes",
      "read_scene",
      "scene_moment",
      "true_account",
      "entity_card",
      "find_connections",
      "find_names",
      "read_passage",
      "read_chapter",
      "submit_answer"
    ],
    "max_turns": 5,
    "max_tool_calls": 16,
    "min_tool_calls": 2,
    "timeout_seconds": 900.0,
    "context_length": 16384,
    "num_predict": 1600,
    "think": false,
    "snippet_chars": 300,
    "instruction_fingerprint": "e3c94a46dc5f050c334ff00da00719326acb6147738331f8fc4c54ed2fb7dac2",
    "provider": "ollama",
    "scene_candidate_count": 30,
    "initial_scene_probe": true,
    "conversation_handoff_fingerprint": "c418d9c241c3e7c049465c1de926ca911c810af96a2082e8077bce0c4b4123e6",
    "reasoning_effort": "none",
    "straightforward_min_tool_calls": 1,
    "final_turn_warning": true,
    "budget_handoff_mode": "preserve_cache",
    "verification_mode": "off",
    "preserve_kv_cache_compaction": true,
    "skip_redundant_synthesis": true,
    "smart_index_tools": true,
    "index_prefill": true,
    "compact_tool_schemas": true,
    "first_pass_citations": true,
    "skip_prefilled_abstention_synthesis": true,
    "disable_unused_indexes": false,
    "prune_unuseful_retrieval": true,
    "prefill_turn1_fastpath": true,
    "parallel_retrieval_fastpath": true,
    "backend_dedup_fastpath": true,
    "skip_wasted_coverage_rewrite": true,
    "native_plain_text_answers": true,
    "compact_tool_outputs": true,
    "fast_retrieval_rerank": true,
    "turn5_tail_fixes": true,
    "parallel_prechecks_and_tools": true,
    "streaming_tool_pipeline": true,
    "full_evidence_finalization": true,
    "tool_free_budget_answer": true,
    "use_teacher_entity_cards": true,
    "teacher_entity_prefill": true,
    "use_teacher_scenes": true,
    "use_teacher_events": true,
    "teacher_events_prefill": true,
    "use_teacher_hierarchy": true,
    "teacher_hierarchy_prefill": true
  },
  "settings": {
    "retrieval_mode": "full",
    "hyde": true,
    "expansion_count": 3,
    "name_completion": true,
    "scene_search_hits": 10,
    "scene_window": 6,
    "scene_stride": 3,
    "passage_chars": 1200,
    "min_passage_chars": 400,
    "passage_overlap": 0,
    "generation": {
      "temperature": 0.0,
      "context_length": 8192,
      "output_budgets": [
        4096,
        8192
      ]
    },
    "parallel_transformations": false,
    "scene_thinking": false
  },
  "prompts": {},
  "index": {
    "collection": null,
    "corpus_checksum": null
  },
  "models": {
    "embedding_model": {
      "name": "sentence-transformers/multi-qa-MiniLM-L6-cos-v1",
      "revision": "b207367332321f8e44f96e224ef15bc607f4dbf0"
    },
    "reranker_model": {
      "name": "cross-encoder/ms-marco-MiniLM-L-6-v2",
      "revision": "233902d25c440f23af6f7d6e94d2946bac0bee0a"
    },
    "scene_summary_model": {
      "digest": null,
      "name": "gemma4:26b",
      "revision": null
    },
    "query_transformation_model": {
      "digest": "500a1f067a9f782620b40bee6f7b0c89e17ae61f686b92c24933e4ca4b2b8b41",
      "name": "qwen3:8b",
      "revision": null
    }
  },
  "notes": "Draft fast small-model pipeline on qwen3:4b-instruct-2507-q4_K_M with all four audited Teacher-Generated indexes enabled and Entity cards open, targeting sub-5s latency."
}
```

## Version v2.43 — All four Teacher-Generated indexes on qwen3-4b-2507:cpt-expB-dpo-q4km (Entity cards open)

```json
{
  "id": "v2.43",
  "status": "draft",
  "engine": "agent",
  "flow": [
    {
      "name": "prepare"
    },
    {
      "name": "decide"
    },
    {
      "name": "select"
    },
    {
      "name": "tools"
    },
    {
      "name": "review"
    },
    {
      "name": "budget"
    },
    {
      "name": "final"
    }
  ],
  "agent": {
    "model": "qwen3-4b-2507:cpt-expB-dpo-q4km",
    "tools": [
      "semantic_search",
      "keyword_search",
      "expand_query",
      "search_scenes",
      "read_scene",
      "scene_moment",
      "true_account",
      "entity_card",
      "find_connections",
      "find_names",
      "read_passage",
      "read_chapter",
      "submit_answer"
    ],
    "max_turns": 5,
    "max_tool_calls": 16,
    "min_tool_calls": 2,
    "timeout_seconds": 900.0,
    "context_length": 16384,
    "num_predict": 1600,
    "think": false,
    "snippet_chars": 300,
    "instruction_fingerprint": "e3c94a46dc5f050c334ff00da00719326acb6147738331f8fc4c54ed2fb7dac2",
    "provider": "ollama",
    "scene_candidate_count": 30,
    "initial_scene_probe": true,
    "conversation_handoff_fingerprint": "c418d9c241c3e7c049465c1de926ca911c810af96a2082e8077bce0c4b4123e6",
    "reasoning_effort": "none",
    "straightforward_min_tool_calls": 1,
    "final_turn_warning": true,
    "budget_handoff_mode": "preserve_cache",
    "verification_mode": "off",
    "preserve_kv_cache_compaction": true,
    "skip_redundant_synthesis": true,
    "smart_index_tools": true,
    "index_prefill": true,
    "compact_tool_schemas": true,
    "first_pass_citations": true,
    "skip_prefilled_abstention_synthesis": true,
    "disable_unused_indexes": false,
    "prune_unuseful_retrieval": true,
    "prefill_turn1_fastpath": true,
    "parallel_retrieval_fastpath": true,
    "backend_dedup_fastpath": true,
    "skip_wasted_coverage_rewrite": true,
    "native_plain_text_answers": true,
    "compact_tool_outputs": true,
    "fast_retrieval_rerank": true,
    "turn5_tail_fixes": true,
    "parallel_prechecks_and_tools": true,
    "streaming_tool_pipeline": true,
    "full_evidence_finalization": true,
    "tool_free_budget_answer": true,
    "use_teacher_entity_cards": true,
    "teacher_entity_prefill": true,
    "use_teacher_scenes": true,
    "use_teacher_events": true,
    "teacher_events_prefill": true,
    "use_teacher_hierarchy": true,
    "teacher_hierarchy_prefill": true
  },
  "settings": {
    "retrieval_mode": "full",
    "hyde": true,
    "expansion_count": 3,
    "name_completion": true,
    "scene_search_hits": 10,
    "scene_window": 6,
    "scene_stride": 3,
    "passage_chars": 1200,
    "min_passage_chars": 400,
    "passage_overlap": 0,
    "generation": {
      "temperature": 0.0,
      "context_length": 8192,
      "output_budgets": [
        4096,
        8192
      ]
    },
    "parallel_transformations": false,
    "scene_thinking": false
  },
  "prompts": {},
  "index": {
    "collection": null,
    "corpus_checksum": null
  },
  "models": {
    "embedding_model": {
      "name": "sentence-transformers/multi-qa-MiniLM-L6-cos-v1",
      "revision": "b207367332321f8e44f96e224ef15bc607f4dbf0"
    },
    "reranker_model": {
      "name": "cross-encoder/ms-marco-MiniLM-L-6-v2",
      "revision": "233902d25c440f23af6f7d6e94d2946bac0bee0a"
    },
    "scene_summary_model": {
      "digest": null,
      "name": "gemma4:26b",
      "revision": null
    },
    "query_transformation_model": {
      "digest": "500a1f067a9f782620b40bee6f7b0c89e17ae61f686b92c24933e4ca4b2b8b41",
      "name": "qwen3:8b",
      "revision": null
    }
  },
  "notes": "Draft CPT/DPO 4B pipeline with all four audited Teacher-Generated indexes enabled and Entity cards open, targeting high correctness at sub-5s latency."
}
```

## Version v2.44 — All four Teacher-Generated indexes on qwen3:1.7b (Entity cards open)

```json
{
  "id": "v2.44",
  "status": "draft",
  "engine": "agent",
  "flow": [
    {
      "name": "prepare"
    },
    {
      "name": "decide"
    },
    {
      "name": "select"
    },
    {
      "name": "tools"
    },
    {
      "name": "review"
    },
    {
      "name": "budget"
    },
    {
      "name": "final"
    }
  ],
  "agent": {
    "model": "qwen3:1.7b",
    "tools": [
      "semantic_search",
      "keyword_search",
      "expand_query",
      "search_scenes",
      "read_scene",
      "scene_moment",
      "true_account",
      "entity_card",
      "find_connections",
      "find_names",
      "read_passage",
      "read_chapter",
      "submit_answer"
    ],
    "max_turns": 5,
    "max_tool_calls": 16,
    "min_tool_calls": 2,
    "timeout_seconds": 900.0,
    "context_length": 16384,
    "num_predict": 1600,
    "think": false,
    "snippet_chars": 300,
    "instruction_fingerprint": "e3c94a46dc5f050c334ff00da00719326acb6147738331f8fc4c54ed2fb7dac2",
    "provider": "ollama",
    "scene_candidate_count": 30,
    "initial_scene_probe": true,
    "conversation_handoff_fingerprint": "c418d9c241c3e7c049465c1de926ca911c810af96a2082e8077bce0c4b4123e6",
    "reasoning_effort": "none",
    "straightforward_min_tool_calls": 1,
    "final_turn_warning": true,
    "budget_handoff_mode": "preserve_cache",
    "verification_mode": "off",
    "preserve_kv_cache_compaction": true,
    "skip_redundant_synthesis": true,
    "smart_index_tools": true,
    "index_prefill": true,
    "compact_tool_schemas": true,
    "first_pass_citations": true,
    "skip_prefilled_abstention_synthesis": true,
    "disable_unused_indexes": false,
    "prune_unuseful_retrieval": true,
    "prefill_turn1_fastpath": true,
    "parallel_retrieval_fastpath": true,
    "backend_dedup_fastpath": true,
    "skip_wasted_coverage_rewrite": true,
    "native_plain_text_answers": true,
    "compact_tool_outputs": true,
    "fast_retrieval_rerank": true,
    "turn5_tail_fixes": true,
    "parallel_prechecks_and_tools": true,
    "streaming_tool_pipeline": true,
    "full_evidence_finalization": true,
    "tool_free_budget_answer": true,
    "use_teacher_entity_cards": true,
    "teacher_entity_prefill": true,
    "use_teacher_scenes": true,
    "use_teacher_events": true,
    "teacher_events_prefill": true,
    "use_teacher_hierarchy": true,
    "teacher_hierarchy_prefill": true
  },
  "settings": {
    "retrieval_mode": "full",
    "hyde": true,
    "expansion_count": 3,
    "name_completion": true,
    "scene_search_hits": 10,
    "scene_window": 6,
    "scene_stride": 3,
    "passage_chars": 1200,
    "min_passage_chars": 400,
    "passage_overlap": 0,
    "generation": {
      "temperature": 0.0,
      "context_length": 8192,
      "output_budgets": [
        4096,
        8192
      ]
    },
    "parallel_transformations": false,
    "scene_thinking": false
  },
  "prompts": {},
  "index": {
    "collection": null,
    "corpus_checksum": null
  },
  "models": {
    "embedding_model": {
      "name": "sentence-transformers/multi-qa-MiniLM-L6-cos-v1",
      "revision": "b207367332321f8e44f96e224ef15bc607f4dbf0"
    },
    "reranker_model": {
      "name": "cross-encoder/ms-marco-MiniLM-L-6-v2",
      "revision": "233902d25c440f23af6f7d6e94d2946bac0bee0a"
    },
    "scene_summary_model": {
      "digest": null,
      "name": "gemma4:26b",
      "revision": null
    },
    "query_transformation_model": {
      "digest": "500a1f067a9f782620b40bee6f7b0c89e17ae61f686b92c24933e4ca4b2b8b41",
      "name": "qwen3:8b",
      "revision": null
    }
  },
  "notes": "Draft ultra-fast 1.7B pipeline with all four audited Teacher-Generated indexes enabled and Entity cards open."
}
```

## Version v2.45 — All four Teacher-Generated indexes on qwen3-1.7b:cpt-expA-q4km (Entity cards open)

```json
{
  "id": "v2.45",
  "status": "draft",
  "engine": "agent",
  "flow": [
    {
      "name": "prepare"
    },
    {
      "name": "decide"
    },
    {
      "name": "select"
    },
    {
      "name": "tools"
    },
    {
      "name": "review"
    },
    {
      "name": "budget"
    },
    {
      "name": "final"
    }
  ],
  "agent": {
    "model": "qwen3-1.7b:cpt-expA-q4km",
    "tools": [
      "semantic_search",
      "keyword_search",
      "expand_query",
      "search_scenes",
      "read_scene",
      "scene_moment",
      "true_account",
      "entity_card",
      "find_connections",
      "find_names",
      "read_passage",
      "read_chapter",
      "submit_answer"
    ],
    "max_turns": 5,
    "max_tool_calls": 16,
    "min_tool_calls": 2,
    "timeout_seconds": 900.0,
    "context_length": 16384,
    "num_predict": 1600,
    "think": false,
    "snippet_chars": 300,
    "instruction_fingerprint": "e3c94a46dc5f050c334ff00da00719326acb6147738331f8fc4c54ed2fb7dac2",
    "provider": "ollama",
    "scene_candidate_count": 30,
    "initial_scene_probe": true,
    "conversation_handoff_fingerprint": "c418d9c241c3e7c049465c1de926ca911c810af96a2082e8077bce0c4b4123e6",
    "reasoning_effort": "none",
    "straightforward_min_tool_calls": 1,
    "final_turn_warning": true,
    "budget_handoff_mode": "preserve_cache",
    "verification_mode": "off",
    "preserve_kv_cache_compaction": true,
    "skip_redundant_synthesis": true,
    "smart_index_tools": true,
    "index_prefill": true,
    "compact_tool_schemas": true,
    "first_pass_citations": true,
    "skip_prefilled_abstention_synthesis": true,
    "disable_unused_indexes": false,
    "prune_unuseful_retrieval": true,
    "prefill_turn1_fastpath": true,
    "parallel_retrieval_fastpath": true,
    "backend_dedup_fastpath": true,
    "skip_wasted_coverage_rewrite": true,
    "native_plain_text_answers": true,
    "compact_tool_outputs": true,
    "fast_retrieval_rerank": true,
    "turn5_tail_fixes": true,
    "parallel_prechecks_and_tools": true,
    "streaming_tool_pipeline": true,
    "full_evidence_finalization": true,
    "tool_free_budget_answer": true,
    "use_teacher_entity_cards": true,
    "teacher_entity_prefill": true,
    "use_teacher_scenes": true,
    "use_teacher_events": true,
    "teacher_events_prefill": true,
    "use_teacher_hierarchy": true,
    "teacher_hierarchy_prefill": true
  },
  "settings": {
    "retrieval_mode": "full",
    "hyde": true,
    "expansion_count": 3,
    "name_completion": true,
    "scene_search_hits": 10,
    "scene_window": 6,
    "scene_stride": 3,
    "passage_chars": 1200,
    "min_passage_chars": 400,
    "passage_overlap": 0,
    "generation": {
      "temperature": 0.0,
      "context_length": 8192,
      "output_budgets": [
        4096,
        8192
      ]
    },
    "parallel_transformations": false,
    "scene_thinking": false
  },
  "prompts": {},
  "index": {
    "collection": null,
    "corpus_checksum": null
  },
  "models": {
    "embedding_model": {
      "name": "sentence-transformers/multi-qa-MiniLM-L6-cos-v1",
      "revision": "b207367332321f8e44f96e224ef15bc607f4dbf0"
    },
    "reranker_model": {
      "name": "cross-encoder/ms-marco-MiniLM-L-6-v2",
      "revision": "233902d25c440f23af6f7d6e94d2946bac0bee0a"
    },
    "scene_summary_model": {
      "digest": null,
      "name": "gemma4:26b",
      "revision": null
    },
    "query_transformation_model": {
      "digest": "500a1f067a9f782620b40bee6f7b0c89e17ae61f686b92c24933e4ca4b2b8b41",
      "name": "qwen3:8b",
      "revision": null
    }
  },
  "notes": "Draft ultra-fast CPT 1.7B pipeline with all four audited Teacher-Generated indexes enabled and Entity cards open."
}
```

## Version v2.46

```json
{
  "id": "v2.46",
  "status": "draft",
  "engine": "agent",
  "flow": [
    {
      "name": "prepare"
    },
    {
      "name": "decide"
    },
    {
      "name": "select"
    },
    {
      "name": "tools"
    },
    {
      "name": "review"
    },
    {
      "name": "budget"
    },
    {
      "name": "final"
    }
  ],
  "agent": {
    "model": "qwen3-4b-2507:cpt-expB-dpo-q4km",
    "tools": [
      "semantic_search",
      "keyword_search",
      "expand_query",
      "search_scenes",
      "read_scene",
      "scene_moment",
      "true_account",
      "entity_card",
      "find_connections",
      "find_names",
      "read_passage",
      "read_chapter",
      "submit_answer"
    ],
    "max_turns": 3,
    "max_tool_calls": 8,
    "min_tool_calls": 2,
    "timeout_seconds": 900.0,
    "context_length": 16384,
    "num_predict": 550,
    "think": false,
    "snippet_chars": 300,
    "instruction_fingerprint": "e3c94a46dc5f050c334ff00da00719326acb6147738331f8fc4c54ed2fb7dac2",
    "provider": "ollama",
    "scene_candidate_count": 30,
    "initial_scene_probe": false,
    "conversation_handoff_fingerprint": "c418d9c241c3e7c049465c1de926ca911c810af96a2082e8077bce0c4b4123e6",
    "reasoning_effort": "none",
    "straightforward_min_tool_calls": 1,
    "final_turn_warning": true,
    "budget_handoff_mode": "preserve_cache",
    "verification_mode": "off",
    "preserve_kv_cache_compaction": true,
    "skip_redundant_synthesis": true,
    "smart_index_tools": true,
    "index_prefill": true,
    "compact_tool_schemas": true,
    "first_pass_citations": true,
    "skip_prefilled_abstention_synthesis": true,
    "disable_unused_indexes": true,
    "prune_unuseful_retrieval": true,
    "prefill_turn1_fastpath": true,
    "parallel_retrieval_fastpath": true,
    "backend_dedup_fastpath": true,
    "skip_wasted_coverage_rewrite": true,
    "native_plain_text_answers": true,
    "compact_tool_outputs": true,
    "fast_retrieval_rerank": true,
    "turn5_tail_fixes": true,
    "parallel_prechecks_and_tools": true,
    "streaming_tool_pipeline": true,
    "full_evidence_finalization": true,
    "tool_free_budget_answer": true,
    "use_teacher_entity_cards": true,
    "teacher_entity_prefill": true,
    "use_teacher_scenes": false,
    "use_teacher_events": true,
    "teacher_events_prefill": true,
    "use_teacher_hierarchy": true,
    "teacher_hierarchy_prefill": true,
    "teacher_compact_grounding": true
  },
  "settings": {
    "retrieval_mode": "full",
    "hyde": true,
    "expansion_count": 3,
    "name_completion": true,
    "scene_search_hits": 10,
    "scene_window": 6,
    "scene_stride": 3,
    "passage_chars": 1200,
    "min_passage_chars": 400,
    "passage_overlap": 0,
    "generation": {
      "temperature": 0.0,
      "context_length": 8192,
      "output_budgets": [
        4096,
        8192
      ]
    },
    "parallel_transformations": false,
    "scene_thinking": false
  },
  "prompts": {},
  "index": {
    "collection": null,
    "corpus_checksum": null
  },
  "models": {
    "embedding_model": {
      "name": "sentence-transformers/multi-qa-MiniLM-L6-cos-v1",
      "revision": "b207367332321f8e44f96e224ef15bc607f4dbf0"
    },
    "reranker_model": {
      "name": "cross-encoder/ms-marco-MiniLM-L-6-v2",
      "revision": "233902d25c440f23af6f7d6e94d2946bac0bee0a"
    },
    "scene_summary_model": {
      "digest": null,
      "name": "gemma4:26b",
      "revision": null
    },
    "query_transformation_model": {
      "digest": "500a1f067a9f782620b40bee6f7b0c89e17ae61f686b92c24933e4ca4b2b8b41",
      "name": "qwen3:8b",
      "revision": null
    }
  },
  "notes": "Draft speed-tuned CPT/DPO 4B pipeline with audited Teacher Entity Cards, Extracted Events, and Hierarchical Summaries (Legacy scenes kept), compact 6-tool prefill-only schema, initial_scene_probe disabled, max_turns=3, num_predict=550, and passage-strict compact Turn-1 grounding."
}
```

## Version v2.47

```json
{
  "id": "v2.47",
  "status": "draft",
  "engine": "agent",
  "flow": [
    {
      "name": "prepare"
    },
    {
      "name": "decide"
    },
    {
      "name": "select"
    },
    {
      "name": "tools"
    },
    {
      "name": "review"
    },
    {
      "name": "budget"
    },
    {
      "name": "final"
    }
  ],
  "agent": {
    "model": "qwen4:35b-a3b",
    "tools": [
      "semantic_search",
      "keyword_search",
      "expand_query",
      "search_scenes",
      "read_scene",
      "scene_moment",
      "true_account",
      "entity_card",
      "find_connections",
      "find_names",
      "read_passage",
      "read_chapter",
      "submit_answer"
    ],
    "max_turns": 3,
    "max_tool_calls": 8,
    "min_tool_calls": 2,
    "timeout_seconds": 900.0,
    "context_length": 16384,
    "num_predict": 700,
    "think": false,
    "snippet_chars": 300,
    "instruction_fingerprint": "e3c94a46dc5f050c334ff00da00719326acb6147738331f8fc4c54ed2fb7dac2",
    "provider": "ollama",
    "scene_candidate_count": 30,
    "initial_scene_probe": false,
    "conversation_handoff_fingerprint": "c418d9c241c3e7c049465c1de926ca911c810af96a2082e8077bce0c4b4123e6",
    "reasoning_effort": "none",
    "straightforward_min_tool_calls": 1,
    "final_turn_warning": true,
    "budget_handoff_mode": "preserve_cache",
    "verification_mode": "off",
    "preserve_kv_cache_compaction": true,
    "skip_redundant_synthesis": true,
    "smart_index_tools": true,
    "index_prefill": true,
    "compact_tool_schemas": true,
    "first_pass_citations": true,
    "skip_prefilled_abstention_synthesis": true,
    "disable_unused_indexes": true,
    "prune_unuseful_retrieval": true,
    "prefill_turn1_fastpath": true,
    "parallel_retrieval_fastpath": true,
    "backend_dedup_fastpath": true,
    "skip_wasted_coverage_rewrite": true,
    "native_plain_text_answers": true,
    "compact_tool_outputs": true,
    "fast_retrieval_rerank": true,
    "turn5_tail_fixes": true,
    "parallel_prechecks_and_tools": true,
    "streaming_tool_pipeline": true,
    "full_evidence_finalization": true,
    "tool_free_budget_answer": true,
    "use_teacher_entity_cards": true,
    "teacher_entity_prefill": true,
    "use_teacher_scenes": false,
    "use_teacher_events": true,
    "teacher_events_prefill": true,
    "use_teacher_hierarchy": true,
    "teacher_hierarchy_prefill": true,
    "teacher_compact_grounding": true
  },
  "settings": {
    "retrieval_mode": "full",
    "hyde": true,
    "expansion_count": 3,
    "name_completion": true,
    "scene_search_hits": 10,
    "scene_window": 6,
    "scene_stride": 3,
    "passage_chars": 1200,
    "min_passage_chars": 400,
    "passage_overlap": 0,
    "generation": {
      "temperature": 0.0,
      "context_length": 8192,
      "output_budgets": [
        4096,
        8192
      ]
    },
    "parallel_transformations": false,
    "scene_thinking": false
  },
  "prompts": {},
  "index": {
    "collection": null,
    "corpus_checksum": null
  },
  "models": {
    "embedding_model": {
      "name": "sentence-transformers/multi-qa-MiniLM-L6-cos-v1",
      "revision": "b207367332321f8e44f96e224ef15bc607f4dbf0"
    },
    "reranker_model": {
      "name": "cross-encoder/ms-marco-MiniLM-L-6-v2",
      "revision": "233902d25c440f23af6f7d6e94d2946bac0bee0a"
    },
    "scene_summary_model": {
      "digest": null,
      "name": "gemma4:26b",
      "revision": null
    },
    "query_transformation_model": {
      "digest": "500a1f067a9f782620b40bee6f7b0c89e17ae61f686b92c24933e4ca4b2b8b41",
      "name": "qwen3:8b",
      "revision": null
    }
  },
  "notes": "Draft speed-tuned 35B MoE pipeline with audited Teacher Entity Cards, Extracted Events, and Hierarchical Summaries (Legacy scenes kept), compact 6-tool prefill-only schema, initial_scene_probe disabled, max_turns=3, num_predict=700, and passage-strict compact Turn-1 grounding."
}
```

## Version v2.48

```json
{
  "id": "v2.48",
  "status": "draft",
  "engine": "agent",
  "flow": [
    {
      "name": "prepare"
    },
    {
      "name": "decide"
    },
    {
      "name": "select"
    },
    {
      "name": "tools"
    },
    {
      "name": "review"
    },
    {
      "name": "budget"
    },
    {
      "name": "final"
    }
  ],
  "agent": {
    "model": "qwen3:1.7b",
    "tools": [
      "semantic_search",
      "keyword_search",
      "expand_query",
      "search_scenes",
      "read_scene",
      "scene_moment",
      "true_account",
      "entity_card",
      "find_connections",
      "find_names",
      "read_passage",
      "read_chapter",
      "submit_answer"
    ],
    "max_turns": 3,
    "max_tool_calls": 8,
    "min_tool_calls": 2,
    "timeout_seconds": 900.0,
    "context_length": 16384,
    "num_predict": 500,
    "think": false,
    "snippet_chars": 300,
    "instruction_fingerprint": "e3c94a46dc5f050c334ff00da00719326acb6147738331f8fc4c54ed2fb7dac2",
    "provider": "ollama",
    "scene_candidate_count": 30,
    "initial_scene_probe": false,
    "conversation_handoff_fingerprint": "c418d9c241c3e7c049465c1de926ca911c810af96a2082e8077bce0c4b4123e6",
    "reasoning_effort": "none",
    "straightforward_min_tool_calls": 1,
    "final_turn_warning": true,
    "budget_handoff_mode": "preserve_cache",
    "verification_mode": "off",
    "preserve_kv_cache_compaction": true,
    "skip_redundant_synthesis": true,
    "smart_index_tools": true,
    "index_prefill": true,
    "compact_tool_schemas": true,
    "first_pass_citations": true,
    "skip_prefilled_abstention_synthesis": true,
    "disable_unused_indexes": true,
    "prune_unuseful_retrieval": true,
    "prefill_turn1_fastpath": true,
    "parallel_retrieval_fastpath": true,
    "backend_dedup_fastpath": true,
    "skip_wasted_coverage_rewrite": true,
    "native_plain_text_answers": true,
    "compact_tool_outputs": true,
    "fast_retrieval_rerank": true,
    "turn5_tail_fixes": true,
    "parallel_prechecks_and_tools": true,
    "streaming_tool_pipeline": true,
    "full_evidence_finalization": true,
    "tool_free_budget_answer": true,
    "use_teacher_entity_cards": true,
    "teacher_entity_prefill": true,
    "use_teacher_scenes": false,
    "use_teacher_events": true,
    "teacher_events_prefill": true,
    "use_teacher_hierarchy": true,
    "teacher_hierarchy_prefill": true,
    "teacher_compact_grounding": true
  },
  "settings": {
    "retrieval_mode": "full",
    "hyde": true,
    "expansion_count": 3,
    "name_completion": true,
    "scene_search_hits": 10,
    "scene_window": 6,
    "scene_stride": 3,
    "passage_chars": 1200,
    "min_passage_chars": 400,
    "passage_overlap": 0,
    "generation": {
      "temperature": 0.0,
      "context_length": 8192,
      "output_budgets": [
        4096,
        8192
      ]
    },
    "parallel_transformations": false,
    "scene_thinking": false
  },
  "prompts": {},
  "index": {
    "collection": null,
    "corpus_checksum": null
  },
  "models": {
    "embedding_model": {
      "name": "sentence-transformers/multi-qa-MiniLM-L6-cos-v1",
      "revision": "b207367332321f8e44f96e224ef15bc607f4dbf0"
    },
    "reranker_model": {
      "name": "cross-encoder/ms-marco-MiniLM-L-6-v2",
      "revision": "233902d25c440f23af6f7d6e94d2946bac0bee0a"
    },
    "scene_summary_model": {
      "digest": null,
      "name": "gemma4:26b",
      "revision": null
    },
    "query_transformation_model": {
      "digest": "500a1f067a9f782620b40bee6f7b0c89e17ae61f686b92c24933e4ca4b2b8b41",
      "name": "qwen3:8b",
      "revision": null
    }
  },
  "notes": "Draft ultra-fast 1.7B pipeline with audited Teacher Entity Cards, Extracted Events, and Hierarchical Summaries (Legacy scenes kept), compact 6-tool prefill-only schema, initial_scene_probe disabled, max_turns=3, num_predict=500, and passage-strict compact Turn-1 grounding."
}
```

## Version v2.49

```json
{
  "id": "v2.49",
  "status": "draft",
  "engine": "agent",
  "flow": [
    {
      "name": "prepare"
    },
    {
      "name": "decide"
    },
    {
      "name": "select"
    },
    {
      "name": "tools"
    },
    {
      "name": "review"
    },
    {
      "name": "budget"
    },
    {
      "name": "final"
    }
  ],
  "agent": {
    "model": "qwen3-4b-2507:cpt-expB-dpo-q4km",
    "tools": [
      "semantic_search",
      "keyword_search",
      "expand_query",
      "search_scenes",
      "read_scene",
      "scene_moment",
      "true_account",
      "entity_card",
      "find_connections",
      "find_names",
      "read_passage",
      "read_chapter",
      "submit_answer"
    ],
    "max_turns": 3,
    "max_tool_calls": 8,
    "min_tool_calls": 2,
    "timeout_seconds": 900.0,
    "context_length": 16384,
    "num_predict": 550,
    "think": false,
    "snippet_chars": 300,
    "instruction_fingerprint": "e3c94a46dc5f050c334ff00da00719326acb6147738331f8fc4c54ed2fb7dac2",
    "provider": "ollama",
    "scene_candidate_count": 30,
    "initial_scene_probe": false,
    "conversation_handoff_fingerprint": "c418d9c241c3e7c049465c1de926ca911c810af96a2082e8077bce0c4b4123e6",
    "reasoning_effort": "none",
    "straightforward_min_tool_calls": 1,
    "final_turn_warning": true,
    "budget_handoff_mode": "preserve_cache",
    "verification_mode": "off",
    "preserve_kv_cache_compaction": true,
    "skip_redundant_synthesis": true,
    "smart_index_tools": true,
    "index_prefill": true,
    "compact_tool_schemas": true,
    "first_pass_citations": true,
    "skip_prefilled_abstention_synthesis": true,
    "disable_unused_indexes": true,
    "prune_unuseful_retrieval": true,
    "prefill_turn1_fastpath": true,
    "parallel_retrieval_fastpath": true,
    "backend_dedup_fastpath": true,
    "skip_wasted_coverage_rewrite": true,
    "native_plain_text_answers": true,
    "compact_tool_outputs": true,
    "fast_retrieval_rerank": true,
    "turn5_tail_fixes": true,
    "parallel_prechecks_and_tools": true,
    "streaming_tool_pipeline": true,
    "full_evidence_finalization": true,
    "tool_free_budget_answer": true,
    "use_teacher_entity_cards": true,
    "teacher_entity_prefill": true,
    "use_teacher_scenes": true,
    "use_teacher_events": true,
    "teacher_events_prefill": true,
    "use_teacher_hierarchy": true,
    "teacher_hierarchy_prefill": true,
    "teacher_compact_grounding": true
  },
  "settings": {
    "retrieval_mode": "full",
    "hyde": true,
    "expansion_count": 3,
    "name_completion": true,
    "scene_search_hits": 10,
    "scene_window": 6,
    "scene_stride": 3,
    "passage_chars": 1200,
    "min_passage_chars": 400,
    "passage_overlap": 0,
    "generation": {
      "temperature": 0.0,
      "context_length": 8192,
      "output_budgets": [
        4096,
        8192
      ]
    },
    "parallel_transformations": false,
    "scene_thinking": false
  },
  "prompts": {},
  "index": {
    "collection": null,
    "corpus_checksum": null
  },
  "models": {
    "embedding_model": {
      "name": "sentence-transformers/multi-qa-MiniLM-L6-cos-v1",
      "revision": "b207367332321f8e44f96e224ef15bc607f4dbf0"
    },
    "reranker_model": {
      "name": "cross-encoder/ms-marco-MiniLM-L-6-v2",
      "revision": "233902d25c440f23af6f7d6e94d2946bac0bee0a"
    },
    "scene_summary_model": {
      "digest": null,
      "name": "gemma4:26b",
      "revision": null
    },
    "query_transformation_model": {
      "digest": "500a1f067a9f782620b40bee6f7b0c89e17ae61f686b92c24933e4ca4b2b8b41",
      "name": "qwen3:8b",
      "revision": null
    }
  },
  "notes": "Draft speed-tuned CPT/DPO 4B All-4 control (same fast compact settings as v2.46 with Teacher Scene Summary Embeddings enabled for clean A/B comparison)."
}
```

## Version v2.50

```json
{
  "id": "v2.50",
  "status": "draft",
  "engine": "agent",
  "flow": [
    {
      "name": "prepare"
    },
    {
      "name": "decide"
    },
    {
      "name": "select"
    },
    {
      "name": "tools"
    },
    {
      "name": "review"
    },
    {
      "name": "budget"
    },
    {
      "name": "final"
    }
  ],
  "agent": {
    "model": "qwen3-4b-2507:cpt-expB-dpo-q4km",
    "tools": [
      "semantic_search",
      "keyword_search",
      "expand_query",
      "search_scenes",
      "read_scene",
      "scene_moment",
      "true_account",
      "entity_card",
      "find_connections",
      "find_names",
      "read_passage",
      "read_chapter",
      "submit_answer"
    ],
    "max_turns": 3,
    "max_tool_calls": 8,
    "min_tool_calls": 2,
    "timeout_seconds": 900.0,
    "context_length": 16384,
    "num_predict": 600,
    "think": false,
    "snippet_chars": 300,
    "instruction_fingerprint": "e3c94a46dc5f050c334ff00da00719326acb6147738331f8fc4c54ed2fb7dac2",
    "provider": "ollama",
    "scene_candidate_count": 30,
    "initial_scene_probe": true,
    "conversation_handoff_fingerprint": "c418d9c241c3e7c049465c1de926ca911c810af96a2082e8077bce0c4b4123e6",
    "reasoning_effort": "none",
    "straightforward_min_tool_calls": 1,
    "final_turn_warning": true,
    "budget_handoff_mode": "preserve_cache",
    "verification_mode": "off",
    "preserve_kv_cache_compaction": true,
    "skip_redundant_synthesis": true,
    "smart_index_tools": true,
    "index_prefill": true,
    "compact_tool_schemas": true,
    "first_pass_citations": true,
    "skip_prefilled_abstention_synthesis": true,
    "disable_unused_indexes": true,
    "prune_unuseful_retrieval": true,
    "prefill_turn1_fastpath": true,
    "parallel_retrieval_fastpath": true,
    "backend_dedup_fastpath": true,
    "skip_wasted_coverage_rewrite": true,
    "native_plain_text_answers": true,
    "compact_tool_outputs": true,
    "fast_retrieval_rerank": true,
    "turn5_tail_fixes": true,
    "parallel_prechecks_and_tools": true,
    "streaming_tool_pipeline": true,
    "full_evidence_finalization": true,
    "tool_free_budget_answer": true,
    "use_teacher_entity_cards": true,
    "teacher_entity_prefill": true,
    "use_teacher_scenes": false,
    "use_teacher_events": true,
    "teacher_events_prefill": true,
    "use_teacher_hierarchy": true,
    "teacher_hierarchy_prefill": true,
    "teacher_compact_grounding": false
  },
  "settings": {
    "retrieval_mode": "full",
    "hyde": true,
    "expansion_count": 3,
    "name_completion": true,
    "scene_search_hits": 10,
    "scene_window": 6,
    "scene_stride": 3,
    "passage_chars": 1200,
    "min_passage_chars": 400,
    "passage_overlap": 0,
    "generation": {
      "temperature": 0.0,
      "context_length": 8192,
      "output_budgets": [
        4096,
        8192
      ]
    },
    "parallel_transformations": false,
    "scene_thinking": false
  },
  "prompts": {},
  "index": {
    "collection": null,
    "corpus_checksum": null
  },
  "models": {
    "embedding_model": {
      "name": "sentence-transformers/multi-qa-MiniLM-L6-cos-v1",
      "revision": "b207367332321f8e44f96e224ef15bc607f4dbf0"
    },
    "reranker_model": {
      "name": "cross-encoder/ms-marco-MiniLM-L-6-v2",
      "revision": "233902d25c440f23af6f7d6e94d2946bac0bee0a"
    },
    "scene_summary_model": {
      "digest": null,
      "name": "gemma4:26b",
      "revision": null
    },
    "query_transformation_model": {
      "digest": "500a1f067a9f782620b40bee6f7b0c89e17ae61f686b92c24933e4ca4b2b8b41",
      "name": "qwen3:8b",
      "revision": null
    }
  },
  "notes": "Draft Probe-ON speed-tuned CPT/DPO 4B pipeline with audited Teacher Entity Cards, Extracted Events, and Hierarchical Summaries (Legacy scenes kept, initial_scene_probe=true), compact 6-tool prefill-only schema, max_turns=3, num_predict=600."
}
```

## Version v2.51

```json
{
  "id": "v2.51",
  "status": "released",
  "engine": "agent",
  "flow": [
    {
      "name": "prepare"
    },
    {
      "name": "decide"
    },
    {
      "name": "select"
    },
    {
      "name": "tools"
    },
    {
      "name": "review"
    },
    {
      "name": "budget"
    },
    {
      "name": "final"
    }
  ],
  "agent": {
    "model": "qwen4:35b-a3b",
    "tools": [
      "semantic_search",
      "keyword_search",
      "expand_query",
      "search_scenes",
      "read_scene",
      "scene_moment",
      "true_account",
      "entity_card",
      "find_connections",
      "find_names",
      "read_passage",
      "read_chapter",
      "submit_answer"
    ],
    "max_turns": 3,
    "max_tool_calls": 8,
    "min_tool_calls": 2,
    "timeout_seconds": 900.0,
    "context_length": 16384,
    "num_predict": 700,
    "think": false,
    "snippet_chars": 300,
    "instruction_fingerprint": "e3c94a46dc5f050c334ff00da00719326acb6147738331f8fc4c54ed2fb7dac2",
    "provider": "ollama",
    "scene_candidate_count": 30,
    "initial_scene_probe": true,
    "conversation_handoff_fingerprint": "c418d9c241c3e7c049465c1de926ca911c810af96a2082e8077bce0c4b4123e6",
    "reasoning_effort": "none",
    "straightforward_min_tool_calls": 1,
    "final_turn_warning": true,
    "budget_handoff_mode": "preserve_cache",
    "verification_mode": "off",
    "preserve_kv_cache_compaction": true,
    "skip_redundant_synthesis": true,
    "smart_index_tools": true,
    "index_prefill": true,
    "compact_tool_schemas": true,
    "first_pass_citations": true,
    "skip_prefilled_abstention_synthesis": true,
    "disable_unused_indexes": true,
    "prune_unuseful_retrieval": true,
    "prefill_turn1_fastpath": true,
    "parallel_retrieval_fastpath": true,
    "backend_dedup_fastpath": true,
    "skip_wasted_coverage_rewrite": true,
    "native_plain_text_answers": true,
    "compact_tool_outputs": true,
    "fast_retrieval_rerank": true,
    "turn5_tail_fixes": true,
    "parallel_prechecks_and_tools": true,
    "streaming_tool_pipeline": true,
    "full_evidence_finalization": true,
    "tool_free_budget_answer": true,
    "use_teacher_entity_cards": true,
    "teacher_entity_prefill": true,
    "use_teacher_scenes": false,
    "use_teacher_events": true,
    "teacher_events_prefill": true,
    "use_teacher_hierarchy": true,
    "teacher_hierarchy_prefill": true,
    "teacher_compact_grounding": false
  },
  "settings": {
    "retrieval_mode": "full",
    "hyde": true,
    "expansion_count": 3,
    "name_completion": true,
    "scene_search_hits": 10,
    "scene_window": 6,
    "scene_stride": 3,
    "passage_chars": 1200,
    "min_passage_chars": 400,
    "passage_overlap": 0,
    "generation": {
      "temperature": 0.0,
      "context_length": 8192,
      "output_budgets": [
        4096,
        8192
      ]
    },
    "parallel_transformations": false,
    "scene_thinking": false
  },
  "prompts": {},
  "index": {
    "collection": null,
    "corpus_checksum": null
  },
  "models": {
    "embedding_model": {
      "name": "sentence-transformers/multi-qa-MiniLM-L6-cos-v1",
      "revision": "b207367332321f8e44f96e224ef15bc607f4dbf0"
    },
    "reranker_model": {
      "name": "cross-encoder/ms-marco-MiniLM-L-6-v2",
      "revision": "233902d25c440f23af6f7d6e94d2946bac0bee0a"
    },
    "scene_summary_model": {
      "digest": null,
      "name": "gemma4:26b",
      "revision": null
    },
    "query_transformation_model": {
      "digest": "500a1f067a9f782620b40bee6f7b0c89e17ae61f686b92c24933e4ca4b2b8b41",
      "name": "qwen3:8b",
      "revision": null
    }
  },
  "notes": "Released local Ollama qwen4:35b-a3b Probe-ON speed-tuned 35B MoE pipeline with audited Teacher Entity Cards, Extracted Events, and Hierarchical Summaries (Legacy scenes kept, initial_scene_probe=true), compact 6-tool prefill-only schema, max_turns=3, num_predict=700. Adopted as default on 2026-12-26 after Full-90 validation, deep audit, and explicit user approval."
}
```

## Version v2.52

```json
{
  "id": "v2.52",
  "status": "draft",
  "engine": "agent",
  "flow": [
    {
      "name": "prepare"
    },
    {
      "name": "decide"
    },
    {
      "name": "select"
    },
    {
      "name": "tools"
    },
    {
      "name": "review"
    },
    {
      "name": "budget"
    },
    {
      "name": "final"
    }
  ],
  "agent": {
    "model": "qwen3:1.7b",
    "tools": [
      "semantic_search",
      "keyword_search",
      "expand_query",
      "search_scenes",
      "read_scene",
      "scene_moment",
      "true_account",
      "entity_card",
      "find_connections",
      "find_names",
      "read_passage",
      "read_chapter",
      "submit_answer"
    ],
    "max_turns": 3,
    "max_tool_calls": 8,
    "min_tool_calls": 2,
    "timeout_seconds": 900.0,
    "context_length": 16384,
    "num_predict": 500,
    "think": false,
    "snippet_chars": 300,
    "instruction_fingerprint": "e3c94a46dc5f050c334ff00da00719326acb6147738331f8fc4c54ed2fb7dac2",
    "provider": "ollama",
    "scene_candidate_count": 30,
    "initial_scene_probe": true,
    "conversation_handoff_fingerprint": "c418d9c241c3e7c049465c1de926ca911c810af96a2082e8077bce0c4b4123e6",
    "reasoning_effort": "none",
    "straightforward_min_tool_calls": 1,
    "final_turn_warning": true,
    "budget_handoff_mode": "preserve_cache",
    "verification_mode": "off",
    "preserve_kv_cache_compaction": true,
    "skip_redundant_synthesis": true,
    "smart_index_tools": true,
    "index_prefill": true,
    "compact_tool_schemas": true,
    "first_pass_citations": true,
    "skip_prefilled_abstention_synthesis": true,
    "disable_unused_indexes": true,
    "prune_unuseful_retrieval": true,
    "prefill_turn1_fastpath": true,
    "parallel_retrieval_fastpath": true,
    "backend_dedup_fastpath": true,
    "skip_wasted_coverage_rewrite": true,
    "native_plain_text_answers": true,
    "compact_tool_outputs": true,
    "fast_retrieval_rerank": true,
    "turn5_tail_fixes": true,
    "parallel_prechecks_and_tools": true,
    "streaming_tool_pipeline": true,
    "full_evidence_finalization": true,
    "tool_free_budget_answer": true,
    "use_teacher_entity_cards": true,
    "teacher_entity_prefill": true,
    "use_teacher_scenes": false,
    "use_teacher_events": true,
    "teacher_events_prefill": true,
    "use_teacher_hierarchy": true,
    "teacher_hierarchy_prefill": true,
    "teacher_compact_grounding": false
  },
  "settings": {
    "retrieval_mode": "full",
    "hyde": true,
    "expansion_count": 3,
    "name_completion": true,
    "scene_search_hits": 10,
    "scene_window": 6,
    "scene_stride": 3,
    "passage_chars": 1200,
    "min_passage_chars": 400,
    "passage_overlap": 0,
    "generation": {
      "temperature": 0.0,
      "context_length": 8192,
      "output_budgets": [
        4096,
        8192
      ]
    },
    "parallel_transformations": false,
    "scene_thinking": false
  },
  "prompts": {},
  "index": {
    "collection": null,
    "corpus_checksum": null
  },
  "models": {
    "embedding_model": {
      "name": "sentence-transformers/multi-qa-MiniLM-L6-cos-v1",
      "revision": "b207367332321f8e44f96e224ef15bc607f4dbf0"
    },
    "reranker_model": {
      "name": "cross-encoder/ms-marco-MiniLM-L-6-v2",
      "revision": "233902d25c440f23af6f7d6e94d2946bac0bee0a"
    },
    "scene_summary_model": {
      "digest": null,
      "name": "gemma4:26b",
      "revision": null
    },
    "query_transformation_model": {
      "digest": "500a1f067a9f782620b40bee6f7b0c89e17ae61f686b92c24933e4ca4b2b8b41",
      "name": "qwen3:8b",
      "revision": null
    }
  },
  "notes": "Draft Probe-ON speed-tuned 1.7B pipeline with audited Teacher Entity Cards, Extracted Events, and Hierarchical Summaries (Legacy scenes kept, initial_scene_probe=true), compact 6-tool prefill-only schema, max_turns=3, num_predict=500."
}
```

## Version v2.53 — CPT-4b with Wave 5 prompt-tweak settings

```json
{
  "id": "v2.53",
  "status": "draft",
  "engine": "agent",
  "flow": [
    {
      "name": "prepare"
    },
    {
      "name": "decide"
    },
    {
      "name": "select"
    },
    {
      "name": "tools"
    },
    {
      "name": "review"
    },
    {
      "name": "budget"
    },
    {
      "name": "final"
    }
  ],
  "agent": {
    "model": "qwen3-4b-2507:cpt-expB-dpo-q4km",
    "tools": [
      "semantic_search",
      "keyword_search",
      "expand_query",
      "search_scenes",
      "read_scene",
      "scene_moment",
      "true_account",
      "entity_card",
      "find_connections",
      "find_names",
      "read_passage",
      "read_chapter",
      "submit_answer"
    ],
    "max_turns": 3,
    "max_tool_calls": 8,
    "min_tool_calls": 2,
    "timeout_seconds": 900.0,
    "context_length": 16384,
    "num_predict": 550,
    "think": false,
    "snippet_chars": 300,
    "instruction_fingerprint": "e3c94a46dc5f050c334ff00da00719326acb6147738331f8fc4c54ed2fb7dac2",
    "provider": "ollama",
    "scene_candidate_count": 30,
    "initial_scene_probe": true,
    "conversation_handoff_fingerprint": "c418d9c241c3e7c049465c1de926ca911c810af96a2082e8077bce0c4b4123e6",
    "reasoning_effort": "none",
    "straightforward_min_tool_calls": 1,
    "final_turn_warning": true,
    "budget_handoff_mode": "preserve_cache",
    "verification_mode": "off",
    "preserve_kv_cache_compaction": true,
    "skip_redundant_synthesis": true,
    "smart_index_tools": true,
    "index_prefill": true,
    "compact_tool_schemas": true,
    "first_pass_citations": true,
    "skip_prefilled_abstention_synthesis": true,
    "disable_unused_indexes": true,
    "prune_unuseful_retrieval": true,
    "prefill_turn1_fastpath": true,
    "parallel_retrieval_fastpath": true,
    "backend_dedup_fastpath": true,
    "skip_wasted_coverage_rewrite": true,
    "native_plain_text_answers": true,
    "compact_tool_outputs": true,
    "fast_retrieval_rerank": true,
    "turn5_tail_fixes": true,
    "parallel_prechecks_and_tools": true,
    "streaming_tool_pipeline": true,
    "full_evidence_finalization": true,
    "tool_free_budget_answer": true,
    "use_teacher_entity_cards": true,
    "teacher_entity_prefill": true,
    "use_teacher_scenes": false,
    "use_teacher_events": true,
    "teacher_events_prefill": true,
    "use_teacher_hierarchy": true,
    "teacher_hierarchy_prefill": true,
    "teacher_compact_grounding": false,
    "prefill_gap_tool_escalation": true,
    "strict_out_of_corpus_abstention": true,
    "passage_strict_inline_citations": true
  },
  "settings": {
    "retrieval_mode": "full",
    "hyde": true,
    "expansion_count": 3,
    "name_completion": true,
    "scene_search_hits": 10,
    "scene_window": 6,
    "scene_stride": 3,
    "passage_chars": 1200,
    "min_passage_chars": 400,
    "passage_overlap": 0,
    "generation": {
      "temperature": 0.0,
      "context_length": 8192,
      "output_budgets": [
        4096,
        8192
      ]
    },
    "parallel_transformations": false,
    "scene_thinking": false
  },
  "prompts": {},
  "index": {
    "collection": null,
    "corpus_checksum": null
  },
  "models": {
    "embedding_model": {
      "name": "sentence-transformers/multi-qa-MiniLM-L6-cos-v1",
      "revision": "b207367332321f8e44f96e224ef15bc607f4dbf0"
    },
    "reranker_model": {
      "name": "cross-encoder/ms-marco-MiniLM-L-6-v2",
      "revision": "233902d25c440f23af6f7d6e94d2946bac0bee0a"
    },
    "scene_summary_model": {
      "digest": null,
      "name": "gemma4:26b",
      "revision": null
    },
    "query_transformation_model": {
      "digest": "500a1f067a9f782620b40bee6f7b0c89e17ae61f686b92c24933e4ca4b2b8b41",
      "name": "qwen3:8b",
      "revision": null
    }
  },
  "notes": "Draft CPT/DPO 4B pipeline based on v2.50 with Wave 5 prompt-tweak settings: prefill_gap_tool_escalation, strict_out_of_corpus_abstention, passage_strict_inline_citations. Targets micro-detail tool escalation, out-of-corpus abstention, and passage-literal citations."
}
```

## Version v2.54 — 35B with Wave 5 prompt-tweak settings (based on v2.51)

```json
{
  "id": "v2.54",
  "status": "draft",
  "engine": "agent",
  "flow": [
    {
      "name": "prepare"
    },
    {
      "name": "decide"
    },
    {
      "name": "select"
    },
    {
      "name": "tools"
    },
    {
      "name": "review"
    },
    {
      "name": "budget"
    },
    {
      "name": "final"
    }
  ],
  "agent": {
    "model": "qwen4:35b-a3b",
    "tools": [
      "semantic_search",
      "keyword_search",
      "expand_query",
      "search_scenes",
      "read_scene",
      "scene_moment",
      "true_account",
      "entity_card",
      "find_connections",
      "find_names",
      "read_passage",
      "read_chapter",
      "submit_answer"
    ],
    "max_turns": 3,
    "max_tool_calls": 8,
    "min_tool_calls": 2,
    "timeout_seconds": 900.0,
    "context_length": 16384,
    "num_predict": 550,
    "think": false,
    "snippet_chars": 300,
    "instruction_fingerprint": "e3c94a46dc5f050c334ff00da00719326acb6147738331f8fc4c54ed2fb7dac2",
    "provider": "ollama",
    "scene_candidate_count": 30,
    "initial_scene_probe": true,
    "conversation_handoff_fingerprint": "c418d9c241c3e7c049465c1de926ca911c810af96a2082e8077bce0c4b4123e6",
    "reasoning_effort": "none",
    "straightforward_min_tool_calls": 1,
    "final_turn_warning": true,
    "budget_handoff_mode": "preserve_cache",
    "verification_mode": "off",
    "preserve_kv_cache_compaction": true,
    "skip_redundant_synthesis": true,
    "smart_index_tools": true,
    "index_prefill": true,
    "compact_tool_schemas": true,
    "first_pass_citations": true,
    "skip_prefilled_abstention_synthesis": true,
    "disable_unused_indexes": true,
    "prune_unuseful_retrieval": true,
    "prefill_turn1_fastpath": true,
    "parallel_retrieval_fastpath": true,
    "backend_dedup_fastpath": true,
    "skip_wasted_coverage_rewrite": true,
    "native_plain_text_answers": true,
    "compact_tool_outputs": true,
    "fast_retrieval_rerank": true,
    "turn5_tail_fixes": true,
    "parallel_prechecks_and_tools": true,
    "streaming_tool_pipeline": true,
    "full_evidence_finalization": true,
    "tool_free_budget_answer": true,
    "use_teacher_entity_cards": true,
    "teacher_entity_prefill": true,
    "use_teacher_scenes": false,
    "use_teacher_events": true,
    "teacher_events_prefill": true,
    "use_teacher_hierarchy": true,
    "teacher_hierarchy_prefill": true,
    "teacher_compact_grounding": false,
    "prefill_gap_tool_escalation": true,
    "strict_out_of_corpus_abstention": true,
    "passage_strict_inline_citations": true
  },
  "settings": {
    "retrieval_mode": "full",
    "hyde": true,
    "expansion_count": 3,
    "name_completion": true,
    "scene_search_hits": 10,
    "scene_window": 6,
    "scene_stride": 3,
    "passage_chars": 1200,
    "min_passage_chars": 400,
    "passage_overlap": 0,
    "generation": {
      "temperature": 0.0,
      "context_length": 8192,
      "output_budgets": [
        4096,
        8192
      ]
    },
    "parallel_transformations": false,
    "scene_thinking": false
  },
  "prompts": {},
  "index": {
    "collection": null,
    "corpus_checksum": null
  },
  "models": {
    "embedding_model": {
      "name": "sentence-transformers/multi-qa-MiniLM-L6-cos-v1",
      "revision": "b207367332321f8e44f96e224ef15bc607f4dbf0"
    },
    "reranker_model": {
      "name": "cross-encoder/ms-marco-MiniLM-L-6-v2",
      "revision": "233902d25c440f23af6f7d6e94d2946bac0bee0a"
    },
    "scene_summary_model": {
      "digest": null,
      "name": "gemma4:26b",
      "revision": null
    },
    "query_transformation_model": {
      "digest": "500a1f067a9f782620b40bee6f7b0c89e17ae61f686b92c24933e4ca4b2b8b41",
      "name": "qwen3:8b",
      "revision": null
    }
  },
  "notes": "Draft 35B pipeline based on v2.51 (Full-90 winner: 0.9570 corr, 0.7667 cit) with Wave 5 prompt-tweak settings: prefill_gap_tool_escalation, strict_out_of_corpus_abstention, passage_strict_inline_citations. Targets further correctness gains and citation support >=0.75."
}
```
## Version v2.56 — 35B Concise & Grounded (max_turns=3)

```json
{
  "id": "v2.56",
  "status": "draft",
  "engine": "agent",
  "flow": [
    {
      "name": "prepare"
    },
    {
      "name": "decide"
    },
    {
      "name": "select"
    },
    {
      "name": "tools"
    },
    {
      "name": "review"
    },
    {
      "name": "budget"
    },
    {
      "name": "final"
    }
  ],
  "agent": {
    "model": "qwen4:35b-a3b",
    "tools": [
      "semantic_search",
      "keyword_search",
      "expand_query",
      "search_scenes",
      "read_scene",
      "scene_moment",
      "true_account",
      "entity_card",
      "find_connections",
      "find_names",
      "read_passage",
      "read_chapter",
      "submit_answer"
    ],
    "max_turns": 3,
    "max_tool_calls": 8,
    "min_tool_calls": 2,
    "timeout_seconds": 900.0,
    "context_length": 16384,
    "num_predict": 450,
    "think": false,
    "snippet_chars": 300,
    "instruction_fingerprint": "e3c94a46dc5f050c334ff00da00719326acb6147738331f8fc4c54ed2fb7dac2",
    "provider": "ollama",
    "scene_candidate_count": 30,
    "initial_scene_probe": true,
    "conversation_handoff_fingerprint": "c418d9c241c3e7c049465c1de926ca911c810af96a2082e8077bce0c4b4123e6",
    "reasoning_effort": "none",
    "straightforward_min_tool_calls": 1,
    "final_turn_warning": true,
    "budget_handoff_mode": "preserve_cache",
    "verification_mode": "off",
    "preserve_kv_cache_compaction": true,
    "skip_redundant_synthesis": true,
    "smart_index_tools": true,
    "index_prefill": true,
    "compact_tool_schemas": true,
    "first_pass_citations": true,
    "skip_prefilled_abstention_synthesis": true,
    "disable_unused_indexes": true,
    "prune_unuseful_retrieval": true,
    "prefill_turn1_fastpath": true,
    "parallel_retrieval_fastpath": true,
    "backend_dedup_fastpath": true,
    "skip_wasted_coverage_rewrite": true,
    "native_plain_text_answers": true,
    "compact_tool_outputs": true,
    "fast_retrieval_rerank": true,
    "turn5_tail_fixes": true,
    "parallel_prechecks_and_tools": true,
    "streaming_tool_pipeline": true,
    "full_evidence_finalization": true,
    "tool_free_budget_answer": true,
    "use_teacher_entity_cards": true,
    "teacher_entity_prefill": true,
    "use_teacher_scenes": false,
    "use_teacher_events": true,
    "teacher_events_prefill": true,
    "use_teacher_hierarchy": true,
    "teacher_hierarchy_prefill": true,
    "teacher_compact_grounding": false,
    "prefill_gap_tool_escalation": false,
    "strict_out_of_corpus_abstention": true,
    "passage_strict_inline_citations": true,
    "concise_grounded_answers": true
  },
  "settings": {
    "retrieval_mode": "full",
    "hyde": true,
    "expansion_count": 3,
    "name_completion": true,
    "scene_search_hits": 10,
    "scene_window": 6,
    "scene_stride": 3,
    "passage_chars": 1200,
    "min_passage_chars": 400,
    "passage_overlap": 0,
    "generation": {
      "temperature": 0.0,
      "context_length": 8192,
      "output_budgets": [
        4096,
        8192
      ]
    },
    "parallel_transformations": false,
    "scene_thinking": false
  },
  "prompts": {},
  "index": {
    "collection": null,
    "corpus_checksum": null
  },
  "models": {
    "embedding_model": {
      "name": "sentence-transformers/multi-qa-MiniLM-L6-cos-v1",
      "revision": "b207367332321f8e44f96e224ef15bc607f4dbf0"
    },
    "reranker_model": {
      "name": "cross-encoder/ms-marco-MiniLM-L-6-v2",
      "revision": "233902d25c440f23af6f7d6e94d2946bac0bee0a"
    },
    "scene_summary_model": {
      "digest": null,
      "name": "gemma4:26b",
      "revision": null
    },
    "query_transformation_model": {
      "digest": "500a1f067a9f782620b40bee6f7b0c89e17ae61f686b92c24933e4ca4b2b8b41",
      "name": "qwen3:8b",
      "revision": null
    }
  },
  "notes": "Draft 35B Concise & Grounded pipeline based on v2.51 with concise grounded answers, strict abstention, passage-literal citations, and a reduced output budget."
}
```


## Version v2.57 — 35B Concise & Fast 2-Turn (max_turns=2)

```json
{
  "id": "v2.57",
  "status": "draft",
  "engine": "agent",
  "flow": [
    {
      "name": "prepare"
    },
    {
      "name": "decide"
    },
    {
      "name": "select"
    },
    {
      "name": "tools"
    },
    {
      "name": "review"
    },
    {
      "name": "budget"
    },
    {
      "name": "final"
    }
  ],
  "agent": {
    "model": "qwen4:35b-a3b",
    "tools": [
      "semantic_search",
      "keyword_search",
      "expand_query",
      "search_scenes",
      "read_scene",
      "scene_moment",
      "true_account",
      "entity_card",
      "find_connections",
      "find_names",
      "read_passage",
      "read_chapter",
      "submit_answer"
    ],
    "max_turns": 2,
    "max_tool_calls": 8,
    "min_tool_calls": 2,
    "timeout_seconds": 900.0,
    "context_length": 16384,
    "num_predict": 450,
    "think": false,
    "snippet_chars": 300,
    "instruction_fingerprint": "e3c94a46dc5f050c334ff00da00719326acb6147738331f8fc4c54ed2fb7dac2",
    "provider": "ollama",
    "scene_candidate_count": 30,
    "initial_scene_probe": true,
    "conversation_handoff_fingerprint": "c418d9c241c3e7c049465c1de926ca911c810af96a2082e8077bce0c4b4123e6",
    "reasoning_effort": "none",
    "straightforward_min_tool_calls": 1,
    "final_turn_warning": true,
    "budget_handoff_mode": "preserve_cache",
    "verification_mode": "off",
    "preserve_kv_cache_compaction": true,
    "skip_redundant_synthesis": true,
    "smart_index_tools": true,
    "index_prefill": true,
    "compact_tool_schemas": true,
    "first_pass_citations": true,
    "skip_prefilled_abstention_synthesis": true,
    "disable_unused_indexes": true,
    "prune_unuseful_retrieval": true,
    "prefill_turn1_fastpath": true,
    "parallel_retrieval_fastpath": true,
    "backend_dedup_fastpath": true,
    "skip_wasted_coverage_rewrite": true,
    "native_plain_text_answers": true,
    "compact_tool_outputs": true,
    "fast_retrieval_rerank": true,
    "turn5_tail_fixes": true,
    "parallel_prechecks_and_tools": true,
    "streaming_tool_pipeline": true,
    "full_evidence_finalization": true,
    "tool_free_budget_answer": true,
    "use_teacher_entity_cards": true,
    "teacher_entity_prefill": true,
    "use_teacher_scenes": false,
    "use_teacher_events": true,
    "teacher_events_prefill": true,
    "use_teacher_hierarchy": true,
    "teacher_hierarchy_prefill": true,
    "teacher_compact_grounding": false,
    "prefill_gap_tool_escalation": false,
    "strict_out_of_corpus_abstention": true,
    "passage_strict_inline_citations": true,
    "concise_grounded_answers": true
  },
  "settings": {
    "retrieval_mode": "full",
    "hyde": true,
    "expansion_count": 3,
    "name_completion": true,
    "scene_search_hits": 10,
    "scene_window": 6,
    "scene_stride": 3,
    "passage_chars": 1200,
    "min_passage_chars": 400,
    "passage_overlap": 0,
    "generation": {
      "temperature": 0.0,
      "context_length": 8192,
      "output_budgets": [
        4096,
        8192
      ]
    },
    "parallel_transformations": false,
    "scene_thinking": false
  },
  "prompts": {},
  "index": {
    "collection": null,
    "corpus_checksum": null
  },
  "models": {
    "embedding_model": {
      "name": "sentence-transformers/multi-qa-MiniLM-L6-cos-v1",
      "revision": "b207367332321f8e44f96e224ef15bc607f4dbf0"
    },
    "reranker_model": {
      "name": "cross-encoder/ms-marco-MiniLM-L-6-v2",
      "revision": "233902d25c440f23af6f7d6e94d2946bac0bee0a"
    },
    "scene_summary_model": {
      "digest": null,
      "name": "gemma4:26b",
      "revision": null
    },
    "query_transformation_model": {
      "digest": "500a1f067a9f782620b40bee6f7b0c89e17ae61f686b92c24933e4ca4b2b8b41",
      "name": "qwen3:8b",
      "revision": null
    }
  },
  "notes": "Draft 35B Concise & Fast 2-Turn pipeline: exact v2.56 config except max_turns=2."
}
```


## Version v2.58 — 35B Wave 5c escalation-off trial

```json
{
  "id": "v2.58",
  "status": "draft",
  "engine": "agent",
  "flow": [
    {
      "name": "prepare"
    },
    {
      "name": "decide"
    },
    {
      "name": "select"
    },
    {
      "name": "tools"
    },
    {
      "name": "review"
    },
    {
      "name": "budget"
    },
    {
      "name": "final"
    }
  ],
  "agent": {
    "model": "qwen4:35b-a3b",
    "tools": [
      "semantic_search",
      "keyword_search",
      "expand_query",
      "search_scenes",
      "read_scene",
      "scene_moment",
      "true_account",
      "entity_card",
      "find_connections",
      "find_names",
      "read_passage",
      "read_chapter",
      "submit_answer"
    ],
    "max_turns": 3,
    "max_tool_calls": 8,
    "min_tool_calls": 2,
    "timeout_seconds": 900.0,
    "context_length": 16384,
    "num_predict": 550,
    "think": false,
    "snippet_chars": 300,
    "instruction_fingerprint": "e3c94a46dc5f050c334ff00da00719326acb6147738331f8fc4c54ed2fb7dac2",
    "provider": "ollama",
    "scene_candidate_count": 30,
    "initial_scene_probe": true,
    "conversation_handoff_fingerprint": "c418d9c241c3e7c049465c1de926ca911c810af96a2082e8077bce0c4b4123e6",
    "reasoning_effort": "none",
    "straightforward_min_tool_calls": 1,
    "final_turn_warning": true,
    "budget_handoff_mode": "preserve_cache",
    "verification_mode": "off",
    "preserve_kv_cache_compaction": true,
    "skip_redundant_synthesis": true,
    "smart_index_tools": true,
    "index_prefill": true,
    "compact_tool_schemas": true,
    "first_pass_citations": true,
    "skip_prefilled_abstention_synthesis": true,
    "disable_unused_indexes": true,
    "prune_unuseful_retrieval": true,
    "prefill_turn1_fastpath": true,
    "parallel_retrieval_fastpath": true,
    "backend_dedup_fastpath": true,
    "skip_wasted_coverage_rewrite": true,
    "native_plain_text_answers": true,
    "compact_tool_outputs": true,
    "fast_retrieval_rerank": true,
    "turn5_tail_fixes": true,
    "parallel_prechecks_and_tools": true,
    "streaming_tool_pipeline": true,
    "full_evidence_finalization": true,
    "tool_free_budget_answer": true,
    "use_teacher_entity_cards": true,
    "teacher_entity_prefill": true,
    "use_teacher_scenes": false,
    "use_teacher_events": true,
    "teacher_events_prefill": true,
    "use_teacher_hierarchy": true,
    "teacher_hierarchy_prefill": true,
    "teacher_compact_grounding": false,
    "prefill_gap_tool_escalation": false,
    "strict_out_of_corpus_abstention": true,
    "passage_strict_inline_citations": true
  },
  "settings": {
    "retrieval_mode": "full",
    "hyde": true,
    "expansion_count": 3,
    "name_completion": true,
    "scene_search_hits": 10,
    "scene_window": 6,
    "scene_stride": 3,
    "passage_chars": 1200,
    "min_passage_chars": 400,
    "passage_overlap": 0,
    "generation": {
      "temperature": 0.0,
      "context_length": 8192,
      "output_budgets": [
        4096,
        8192
      ]
    },
    "parallel_transformations": false,
    "scene_thinking": false
  },
  "prompts": {},
  "index": {
    "collection": null,
    "corpus_checksum": null
  },
  "models": {
    "embedding_model": {
      "name": "sentence-transformers/multi-qa-MiniLM-L6-cos-v1",
      "revision": "b207367332321f8e44f96e224ef15bc607f4dbf0"
    },
    "reranker_model": {
      "name": "cross-encoder/ms-marco-MiniLM-L-6-v2",
      "revision": "233902d25c440f23af6f7d6e94d2946bac0bee0a"
    },
    "scene_summary_model": {
      "digest": null,
      "name": "gemma4:26b",
      "revision": null
    },
    "query_transformation_model": {
      "digest": "500a1f067a9f782620b40bee6f7b0c89e17ae61f686b92c24933e4ca4b2b8b41",
      "name": "qwen3:8b",
      "revision": null
    }
  },
  "notes": "Draft 35B Wave 5c speed trial: exact v2.54 base with prefill_gap_tool_escalation=false; all other settings unchanged."
}
```

## Version v2.55 — CPT-4b Wave 5b fallback (v2.53 + prefill_turn1_fastpath=false)

```json
{
  "id": "v2.55",
  "status": "draft",
  "engine": "agent",
  "flow": [
    {
      "name": "prepare"
    },
    {
      "name": "decide"
    },
    {
      "name": "select"
    },
    {
      "name": "tools"
    },
    {
      "name": "review"
    },
    {
      "name": "budget"
    },
    {
      "name": "final"
    }
  ],
  "agent": {
    "model": "qwen3-4b-2507:cpt-expB-dpo-q4km",
    "tools": [
      "semantic_search",
      "keyword_search",
      "expand_query",
      "search_scenes",
      "read_scene",
      "scene_moment",
      "true_account",
      "entity_card",
      "find_connections",
      "find_names",
      "read_passage",
      "read_chapter",
      "submit_answer"
    ],
    "max_turns": 3,
    "max_tool_calls": 8,
    "min_tool_calls": 2,
    "timeout_seconds": 900.0,
    "context_length": 16384,
    "num_predict": 550,
    "think": false,
    "snippet_chars": 300,
    "instruction_fingerprint": "e3c94a46dc5f050c334ff00da00719326acb6147738331f8fc4c54ed2fb7dac2",
    "provider": "ollama",
    "scene_candidate_count": 30,
    "initial_scene_probe": true,
    "conversation_handoff_fingerprint": "c418d9c241c3e7c049465c1de926ca911c810af96a2082e8077bce0c4b4123e6",
    "reasoning_effort": "none",
    "straightforward_min_tool_calls": 1,
    "final_turn_warning": true,
    "budget_handoff_mode": "preserve_cache",
    "verification_mode": "off",
    "preserve_kv_cache_compaction": true,
    "skip_redundant_synthesis": true,
    "smart_index_tools": true,
    "index_prefill": true,
    "compact_tool_schemas": true,
    "first_pass_citations": true,
    "skip_prefilled_abstention_synthesis": true,
    "disable_unused_indexes": true,
    "prune_unuseful_retrieval": true,
    "prefill_turn1_fastpath": false,
    "parallel_retrieval_fastpath": true,
    "backend_dedup_fastpath": true,
    "skip_wasted_coverage_rewrite": true,
    "native_plain_text_answers": true,
    "compact_tool_outputs": true,
    "fast_retrieval_rerank": true,
    "turn5_tail_fixes": true,
    "parallel_prechecks_and_tools": true,
    "streaming_tool_pipeline": true,
    "full_evidence_finalization": true,
    "tool_free_budget_answer": true,
    "use_teacher_entity_cards": true,
    "teacher_entity_prefill": true,
    "use_teacher_scenes": false,
    "use_teacher_events": true,
    "teacher_events_prefill": true,
    "use_teacher_hierarchy": true,
    "teacher_hierarchy_prefill": true,
    "teacher_compact_grounding": false,
    "prefill_gap_tool_escalation": true,
    "strict_out_of_corpus_abstention": true,
    "passage_strict_inline_citations": true
  },
  "settings": {
    "retrieval_mode": "full",
    "hyde": true,
    "expansion_count": 3,
    "name_completion": true,
    "scene_search_hits": 10,
    "scene_window": 6,
    "scene_stride": 3,
    "passage_chars": 1200,
    "min_passage_chars": 400,
    "passage_overlap": 0,
    "generation": {
      "temperature": 0.0,
      "context_length": 8192,
      "output_budgets": [
        4096,
        8192
      ]
    },
    "parallel_transformations": false,
    "scene_thinking": false
  },
  "prompts": {},
  "index": {
    "collection": null,
    "corpus_checksum": null
  },
  "models": {
    "embedding_model": {
      "name": "sentence-transformers/multi-qa-MiniLM-L6-cos-v1",
      "revision": "b207367332321f8e44f96e224ef15bc607f4dbf0"
    },
    "reranker_model": {
      "name": "cross-encoder/ms-marco-MiniLM-L-6-v2",
      "revision": "233902d25c440f23af6f7d6e94d2946bac0bee0a"
    },
    "scene_summary_model": {
      "digest": null,
      "name": "gemma4:26b",
      "revision": null
    },
    "query_transformation_model": {
      "digest": "500a1f067a9f782620b40bee6f7b0c89e17ae61f686b92c24933e4ca4b2b8b41",
      "name": "qwen3:8b",
      "revision": null
    }
  },
  "notes": "Draft CPT/DPO 4B pipeline based on v2.50 with Wave 5b fallback: prefill_turn1_fastpath=false: prefill_gap_tool_escalation, strict_out_of_corpus_abstention, passage_strict_inline_citations. Targets micro-detail tool escalation, out-of-corpus abstention, and passage-literal citations."
}
```


## Version v2.59 — Released default: Broad & semantic hierarchical summary prefill

```json
{
  "id": "v2.59",
  "status": "released",
  "engine": "agent",
  "flow": [
    {
      "name": "prepare"
    },
    {
      "name": "decide"
    },
    {
      "name": "select"
    },
    {
      "name": "tools"
    },
    {
      "name": "review"
    },
    {
      "name": "budget"
    },
    {
      "name": "final"
    }
  ],
  "agent": {
    "model": "qwen4:35b-a3b",
    "tools": [
      "semantic_search",
      "keyword_search",
      "expand_query",
      "search_scenes",
      "read_scene",
      "scene_moment",
      "true_account",
      "entity_card",
      "find_connections",
      "find_names",
      "read_passage",
      "read_chapter",
      "submit_answer"
    ],
    "max_turns": 3,
    "max_tool_calls": 8,
    "min_tool_calls": 2,
    "timeout_seconds": 900.0,
    "context_length": 16384,
    "num_predict": 700,
    "think": false,
    "snippet_chars": 300,
    "instruction_fingerprint": "e3c94a46dc5f050c334ff00da00719326acb6147738331f8fc4c54ed2fb7dac2",
    "provider": "ollama",
    "scene_candidate_count": 30,
    "initial_scene_probe": true,
    "conversation_handoff_fingerprint": "c418d9c241c3e7c049465c1de926ca911c810af96a2082e8077bce0c4b4123e6",
    "reasoning_effort": "none",
    "straightforward_min_tool_calls": 1,
    "final_turn_warning": true,
    "budget_handoff_mode": "preserve_cache",
    "verification_mode": "off",
    "preserve_kv_cache_compaction": true,
    "skip_redundant_synthesis": true,
    "smart_index_tools": true,
    "index_prefill": true,
    "compact_tool_schemas": true,
    "first_pass_citations": true,
    "skip_prefilled_abstention_synthesis": true,
    "disable_unused_indexes": true,
    "prune_unuseful_retrieval": true,
    "prefill_turn1_fastpath": true,
    "parallel_retrieval_fastpath": true,
    "backend_dedup_fastpath": true,
    "skip_wasted_coverage_rewrite": true,
    "native_plain_text_answers": true,
    "compact_tool_outputs": true,
    "fast_retrieval_rerank": true,
    "turn5_tail_fixes": true,
    "parallel_prechecks_and_tools": true,
    "streaming_tool_pipeline": true,
    "full_evidence_finalization": true,
    "tool_free_budget_answer": true,
    "use_teacher_entity_cards": true,
    "teacher_entity_prefill": true,
    "use_teacher_scenes": false,
    "use_teacher_events": true,
    "teacher_events_prefill": true,
    "use_teacher_hierarchy": true,
    "teacher_hierarchy_prefill": true,
    "teacher_compact_grounding": false,
    "teacher_hierarchy_broad_prefill": true
  },
  "settings": {
    "retrieval_mode": "full",
    "hyde": true,
    "expansion_count": 3,
    "name_completion": true,
    "scene_search_hits": 10,
    "scene_window": 6,
    "scene_stride": 3,
    "passage_chars": 1200,
    "min_passage_chars": 400,
    "passage_overlap": 0,
    "generation": {
      "temperature": 0.0,
      "context_length": 8192,
      "output_budgets": [
        4096,
        8192
      ]
    },
    "parallel_transformations": false,
    "scene_thinking": false
  },
  "prompts": {},
  "index": {
    "collection": null,
    "corpus_checksum": null
  },
  "models": {
    "embedding_model": {
      "name": "sentence-transformers/multi-qa-MiniLM-L6-cos-v1",
      "revision": "b207367332321f8e44f96e224ef15bc607f4dbf0"
    },
    "reranker_model": {
      "name": "cross-encoder/ms-marco-MiniLM-L-6-v2",
      "revision": "233902d25c440f23af6f7d6e94d2946bac0bee0a"
    },
    "scene_summary_model": {
      "digest": null,
      "name": "gemma4:26b",
      "revision": null
    },
    "query_transformation_model": {
      "digest": "500a1f067a9f782620b40bee6f7b0c89e17ae61f686b92c24933e4ca4b2b8b41",
      "name": "qwen3:8b",
      "revision": null
    }
  },
  "notes": "Released local Ollama qwen4:35b-a3b pipeline extending v2.51 with corpus/document overview fallback and cached semantic matching in teacher hierarchical summary prefill (teacher_hierarchy_broad_prefill=true). Adopted as default on 2026-12-29 after controlled draft evaluation (v2.59-v2.63), Full-90 validation, and explicit user approval."
}
```

## Version v2.60 — Draft Step 2: Hierarchical summary agent tool (get_summary)

```json
{
  "id": "v2.60",
  "status": "draft",
  "engine": "agent",
  "flow": [
    {
      "name": "prepare"
    },
    {
      "name": "decide"
    },
    {
      "name": "select"
    },
    {
      "name": "tools"
    },
    {
      "name": "review"
    },
    {
      "name": "budget"
    },
    {
      "name": "final"
    }
  ],
  "agent": {
    "model": "qwen4:35b-a3b",
    "tools": [
      "semantic_search",
      "keyword_search",
      "expand_query",
      "search_scenes",
      "read_scene",
      "scene_moment",
      "true_account",
      "entity_card",
      "find_connections",
      "find_names",
      "read_passage",
      "read_chapter",
      "submit_answer"
    ],
    "max_turns": 3,
    "max_tool_calls": 8,
    "min_tool_calls": 2,
    "timeout_seconds": 900.0,
    "context_length": 16384,
    "num_predict": 700,
    "think": false,
    "snippet_chars": 300,
    "instruction_fingerprint": "e3c94a46dc5f050c334ff00da00719326acb6147738331f8fc4c54ed2fb7dac2",
    "provider": "ollama",
    "scene_candidate_count": 30,
    "initial_scene_probe": true,
    "conversation_handoff_fingerprint": "c418d9c241c3e7c049465c1de926ca911c810af96a2082e8077bce0c4b4123e6",
    "reasoning_effort": "none",
    "straightforward_min_tool_calls": 1,
    "final_turn_warning": true,
    "budget_handoff_mode": "preserve_cache",
    "verification_mode": "off",
    "preserve_kv_cache_compaction": true,
    "skip_redundant_synthesis": true,
    "smart_index_tools": true,
    "index_prefill": true,
    "compact_tool_schemas": true,
    "first_pass_citations": true,
    "skip_prefilled_abstention_synthesis": true,
    "disable_unused_indexes": true,
    "prune_unuseful_retrieval": true,
    "prefill_turn1_fastpath": true,
    "parallel_retrieval_fastpath": true,
    "backend_dedup_fastpath": true,
    "skip_wasted_coverage_rewrite": true,
    "native_plain_text_answers": true,
    "compact_tool_outputs": true,
    "fast_retrieval_rerank": true,
    "turn5_tail_fixes": true,
    "parallel_prechecks_and_tools": true,
    "streaming_tool_pipeline": true,
    "full_evidence_finalization": true,
    "tool_free_budget_answer": true,
    "use_teacher_entity_cards": true,
    "teacher_entity_prefill": true,
    "use_teacher_scenes": false,
    "use_teacher_events": true,
    "teacher_events_prefill": true,
    "use_teacher_hierarchy": true,
    "teacher_hierarchy_prefill": true,
    "teacher_compact_grounding": false,
    "teacher_hierarchy_tool": true
  },
  "settings": {
    "retrieval_mode": "full",
    "hyde": true,
    "expansion_count": 3,
    "name_completion": true,
    "scene_search_hits": 10,
    "scene_window": 6,
    "scene_stride": 3,
    "passage_chars": 1200,
    "min_passage_chars": 400,
    "passage_overlap": 0,
    "generation": {
      "temperature": 0.0,
      "context_length": 8192,
      "output_budgets": [
        4096,
        8192
      ]
    },
    "parallel_transformations": false,
    "scene_thinking": false
  },
  "prompts": {},
  "index": {
    "collection": null,
    "corpus_checksum": null
  },
  "models": {
    "embedding_model": {
      "name": "sentence-transformers/multi-qa-MiniLM-L6-cos-v1",
      "revision": "b207367332321f8e44f96e224ef15bc607f4dbf0"
    },
    "reranker_model": {
      "name": "cross-encoder/ms-marco-MiniLM-L-6-v2",
      "revision": "233902d25c440f23af6f7d6e94d2946bac0bee0a"
    },
    "scene_summary_model": {
      "digest": null,
      "name": "gemma4:26b",
      "revision": null
    },
    "query_transformation_model": {
      "digest": "500a1f067a9f782620b40bee6f7b0c89e17ae61f686b92c24933e4ca4b2b8b41",
      "name": "qwen3:8b",
      "revision": null
    }
  },
  "notes": "Controlled experiment Step 2 (isolated on top of v2.51): exposes corpus-agnostic get_summary tool over teacher hierarchical summaries with a scoped 1-line prompt hint."
}
```

## Version v2.61 — Draft Step 3: Semantic & broad-chronology timeline prefill

```json
{
  "id": "v2.61",
  "status": "draft",
  "engine": "agent",
  "flow": [
    {
      "name": "prepare"
    },
    {
      "name": "decide"
    },
    {
      "name": "select"
    },
    {
      "name": "tools"
    },
    {
      "name": "review"
    },
    {
      "name": "budget"
    },
    {
      "name": "final"
    }
  ],
  "agent": {
    "model": "qwen4:35b-a3b",
    "tools": [
      "semantic_search",
      "keyword_search",
      "expand_query",
      "search_scenes",
      "read_scene",
      "scene_moment",
      "true_account",
      "entity_card",
      "find_connections",
      "find_names",
      "read_passage",
      "read_chapter",
      "submit_answer"
    ],
    "max_turns": 3,
    "max_tool_calls": 8,
    "min_tool_calls": 2,
    "timeout_seconds": 900.0,
    "context_length": 16384,
    "num_predict": 700,
    "think": false,
    "snippet_chars": 300,
    "instruction_fingerprint": "e3c94a46dc5f050c334ff00da00719326acb6147738331f8fc4c54ed2fb7dac2",
    "provider": "ollama",
    "scene_candidate_count": 30,
    "initial_scene_probe": true,
    "conversation_handoff_fingerprint": "c418d9c241c3e7c049465c1de926ca911c810af96a2082e8077bce0c4b4123e6",
    "reasoning_effort": "none",
    "straightforward_min_tool_calls": 1,
    "final_turn_warning": true,
    "budget_handoff_mode": "preserve_cache",
    "verification_mode": "off",
    "preserve_kv_cache_compaction": true,
    "skip_redundant_synthesis": true,
    "smart_index_tools": true,
    "index_prefill": true,
    "compact_tool_schemas": true,
    "first_pass_citations": true,
    "skip_prefilled_abstention_synthesis": true,
    "disable_unused_indexes": true,
    "prune_unuseful_retrieval": true,
    "prefill_turn1_fastpath": true,
    "parallel_retrieval_fastpath": true,
    "backend_dedup_fastpath": true,
    "skip_wasted_coverage_rewrite": true,
    "native_plain_text_answers": true,
    "compact_tool_outputs": true,
    "fast_retrieval_rerank": true,
    "turn5_tail_fixes": true,
    "parallel_prechecks_and_tools": true,
    "streaming_tool_pipeline": true,
    "full_evidence_finalization": true,
    "tool_free_budget_answer": true,
    "use_teacher_entity_cards": true,
    "teacher_entity_prefill": true,
    "use_teacher_scenes": false,
    "use_teacher_events": true,
    "teacher_events_prefill": true,
    "use_teacher_hierarchy": true,
    "teacher_hierarchy_prefill": true,
    "teacher_compact_grounding": false,
    "teacher_events_broad_prefill": true
  },
  "settings": {
    "retrieval_mode": "full",
    "hyde": true,
    "expansion_count": 3,
    "name_completion": true,
    "scene_search_hits": 10,
    "scene_window": 6,
    "scene_stride": 3,
    "passage_chars": 1200,
    "min_passage_chars": 400,
    "passage_overlap": 0,
    "generation": {
      "temperature": 0.0,
      "context_length": 8192,
      "output_budgets": [
        4096,
        8192
      ]
    },
    "parallel_transformations": false,
    "scene_thinking": false
  },
  "prompts": {},
  "index": {
    "collection": null,
    "corpus_checksum": null
  },
  "models": {
    "embedding_model": {
      "name": "sentence-transformers/multi-qa-MiniLM-L6-cos-v1",
      "revision": "b207367332321f8e44f96e224ef15bc607f4dbf0"
    },
    "reranker_model": {
      "name": "cross-encoder/ms-marco-MiniLM-L-6-v2",
      "revision": "233902d25c440f23af6f7d6e94d2946bac0bee0a"
    },
    "scene_summary_model": {
      "digest": null,
      "name": "gemma4:26b",
      "revision": null
    },
    "query_transformation_model": {
      "digest": "500a1f067a9f782620b40bee6f7b0c89e17ae61f686b92c24933e4ca4b2b8b41",
      "name": "qwen3:8b",
      "revision": null
    }
  },
  "notes": "Controlled experiment Step 3 (isolated on top of v2.51): enables cached semantic matching, deeper temporal slices, and broad-chronology fallback in teacher extracted-events prefill."
}
```

## Version v2.62 — Draft Step 4: Chronological timeline agent tool (search_timeline)

```json
{
  "id": "v2.62",
  "status": "draft",
  "engine": "agent",
  "flow": [
    {
      "name": "prepare"
    },
    {
      "name": "decide"
    },
    {
      "name": "select"
    },
    {
      "name": "tools"
    },
    {
      "name": "review"
    },
    {
      "name": "budget"
    },
    {
      "name": "final"
    }
  ],
  "agent": {
    "model": "qwen4:35b-a3b",
    "tools": [
      "semantic_search",
      "keyword_search",
      "expand_query",
      "search_scenes",
      "read_scene",
      "scene_moment",
      "true_account",
      "entity_card",
      "find_connections",
      "find_names",
      "read_passage",
      "read_chapter",
      "submit_answer"
    ],
    "max_turns": 3,
    "max_tool_calls": 8,
    "min_tool_calls": 2,
    "timeout_seconds": 900.0,
    "context_length": 16384,
    "num_predict": 700,
    "think": false,
    "snippet_chars": 300,
    "instruction_fingerprint": "e3c94a46dc5f050c334ff00da00719326acb6147738331f8fc4c54ed2fb7dac2",
    "provider": "ollama",
    "scene_candidate_count": 30,
    "initial_scene_probe": true,
    "conversation_handoff_fingerprint": "c418d9c241c3e7c049465c1de926ca911c810af96a2082e8077bce0c4b4123e6",
    "reasoning_effort": "none",
    "straightforward_min_tool_calls": 1,
    "final_turn_warning": true,
    "budget_handoff_mode": "preserve_cache",
    "verification_mode": "off",
    "preserve_kv_cache_compaction": true,
    "skip_redundant_synthesis": true,
    "smart_index_tools": true,
    "index_prefill": true,
    "compact_tool_schemas": true,
    "first_pass_citations": true,
    "skip_prefilled_abstention_synthesis": true,
    "disable_unused_indexes": true,
    "prune_unuseful_retrieval": true,
    "prefill_turn1_fastpath": true,
    "parallel_retrieval_fastpath": true,
    "backend_dedup_fastpath": true,
    "skip_wasted_coverage_rewrite": true,
    "native_plain_text_answers": true,
    "compact_tool_outputs": true,
    "fast_retrieval_rerank": true,
    "turn5_tail_fixes": true,
    "parallel_prechecks_and_tools": true,
    "streaming_tool_pipeline": true,
    "full_evidence_finalization": true,
    "tool_free_budget_answer": true,
    "use_teacher_entity_cards": true,
    "teacher_entity_prefill": true,
    "use_teacher_scenes": false,
    "use_teacher_events": true,
    "teacher_events_prefill": true,
    "use_teacher_hierarchy": true,
    "teacher_hierarchy_prefill": true,
    "teacher_compact_grounding": false,
    "teacher_events_tool": true
  },
  "settings": {
    "retrieval_mode": "full",
    "hyde": true,
    "expansion_count": 3,
    "name_completion": true,
    "scene_search_hits": 10,
    "scene_window": 6,
    "scene_stride": 3,
    "passage_chars": 1200,
    "min_passage_chars": 400,
    "passage_overlap": 0,
    "generation": {
      "temperature": 0.0,
      "context_length": 8192,
      "output_budgets": [
        4096,
        8192
      ]
    },
    "parallel_transformations": false,
    "scene_thinking": false
  },
  "prompts": {},
  "index": {
    "collection": null,
    "corpus_checksum": null
  },
  "models": {
    "embedding_model": {
      "name": "sentence-transformers/multi-qa-MiniLM-L6-cos-v1",
      "revision": "b207367332321f8e44f96e224ef15bc607f4dbf0"
    },
    "reranker_model": {
      "name": "cross-encoder/ms-marco-MiniLM-L-6-v2",
      "revision": "233902d25c440f23af6f7d6e94d2946bac0bee0a"
    },
    "scene_summary_model": {
      "digest": null,
      "name": "gemma4:26b",
      "revision": null
    },
    "query_transformation_model": {
      "digest": "500a1f067a9f782620b40bee6f7b0c89e17ae61f686b92c24933e4ca4b2b8b41",
      "name": "qwen3:8b",
      "revision": null
    }
  },
  "notes": "Controlled experiment Step 4 (isolated on top of v2.51): exposes corpus-agnostic search_timeline tool over teacher extracted events with a scoped 1-line prompt hint."
}
```

## Version v2.63 — Draft Step 5: Combined hierarchical summary prefill + get_summary tool

```json
{
  "id": "v2.63",
  "status": "draft",
  "engine": "agent",
  "flow": [
    {
      "name": "prepare"
    },
    {
      "name": "decide"
    },
    {
      "name": "select"
    },
    {
      "name": "tools"
    },
    {
      "name": "review"
    },
    {
      "name": "budget"
    },
    {
      "name": "final"
    }
  ],
  "agent": {
    "model": "qwen4:35b-a3b",
    "tools": [
      "semantic_search",
      "keyword_search",
      "expand_query",
      "search_scenes",
      "read_scene",
      "scene_moment",
      "true_account",
      "entity_card",
      "find_connections",
      "find_names",
      "read_passage",
      "read_chapter",
      "submit_answer"
    ],
    "max_turns": 3,
    "max_tool_calls": 8,
    "min_tool_calls": 2,
    "timeout_seconds": 900.0,
    "context_length": 16384,
    "num_predict": 700,
    "think": false,
    "snippet_chars": 300,
    "instruction_fingerprint": "e3c94a46dc5f050c334ff00da00719326acb6147738331f8fc4c54ed2fb7dac2",
    "provider": "ollama",
    "scene_candidate_count": 30,
    "initial_scene_probe": true,
    "conversation_handoff_fingerprint": "c418d9c241c3e7c049465c1de926ca911c810af96a2082e8077bce0c4b4123e6",
    "reasoning_effort": "none",
    "straightforward_min_tool_calls": 1,
    "final_turn_warning": true,
    "budget_handoff_mode": "preserve_cache",
    "verification_mode": "off",
    "preserve_kv_cache_compaction": true,
    "skip_redundant_synthesis": true,
    "smart_index_tools": true,
    "index_prefill": true,
    "compact_tool_schemas": true,
    "first_pass_citations": true,
    "skip_prefilled_abstention_synthesis": true,
    "disable_unused_indexes": true,
    "prune_unuseful_retrieval": true,
    "prefill_turn1_fastpath": true,
    "parallel_retrieval_fastpath": true,
    "backend_dedup_fastpath": true,
    "skip_wasted_coverage_rewrite": true,
    "native_plain_text_answers": true,
    "compact_tool_outputs": true,
    "fast_retrieval_rerank": true,
    "turn5_tail_fixes": true,
    "parallel_prechecks_and_tools": true,
    "streaming_tool_pipeline": true,
    "full_evidence_finalization": true,
    "tool_free_budget_answer": true,
    "use_teacher_entity_cards": true,
    "teacher_entity_prefill": true,
    "use_teacher_scenes": false,
    "use_teacher_events": true,
    "teacher_events_prefill": true,
    "use_teacher_hierarchy": true,
    "teacher_hierarchy_prefill": true,
    "teacher_compact_grounding": false,
    "teacher_hierarchy_broad_prefill": true,
    "teacher_hierarchy_tool": true
  },
  "settings": {
    "retrieval_mode": "full",
    "hyde": true,
    "expansion_count": 3,
    "name_completion": true,
    "scene_search_hits": 10,
    "scene_window": 6,
    "scene_stride": 3,
    "passage_chars": 1200,
    "min_passage_chars": 400,
    "passage_overlap": 0,
    "generation": {
      "temperature": 0.0,
      "context_length": 8192,
      "output_budgets": [
        4096,
        8192
      ]
    },
    "parallel_transformations": false,
    "scene_thinking": false
  },
  "prompts": {},
  "index": {
    "collection": null,
    "corpus_checksum": null
  },
  "models": {
    "embedding_model": {
      "name": "sentence-transformers/multi-qa-MiniLM-L6-cos-v1",
      "revision": "b207367332321f8e44f96e224ef15bc607f4dbf0"
    },
    "reranker_model": {
      "name": "cross-encoder/ms-marco-MiniLM-L-6-v2",
      "revision": "233902d25c440f23af6f7d6e94d2946bac0bee0a"
    },
    "scene_summary_model": {
      "digest": null,
      "name": "gemma4:26b",
      "revision": null
    },
    "query_transformation_model": {
      "digest": "500a1f067a9f782620b40bee6f7b0c89e17ae61f686b92c24933e4ca4b2b8b41",
      "name": "qwen3:8b",
      "revision": null
    }
  },
  "notes": "Controlled experiment Step 5 (combination of summary-access candidates on top of v2.51): enables teacher_hierarchy_broad_prefill + teacher_hierarchy_tool."
}
```

## Version v2.64 — Released default: Clean uncited review and abstention handling

```json
{
  "id": "v2.64",
  "status": "released",
  "engine": "agent",
  "flow": [
    {
      "name": "prepare"
    },
    {
      "name": "decide"
    },
    {
      "name": "select"
    },
    {
      "name": "tools"
    },
    {
      "name": "review"
    },
    {
      "name": "budget"
    },
    {
      "name": "final"
    }
  ],
  "agent": {
    "model": "qwen4:35b-a3b",
    "tools": [
      "semantic_search",
      "keyword_search",
      "expand_query",
      "search_scenes",
      "read_scene",
      "scene_moment",
      "true_account",
      "entity_card",
      "find_connections",
      "find_names",
      "read_passage",
      "read_chapter",
      "submit_answer"
    ],
    "max_turns": 3,
    "max_tool_calls": 8,
    "min_tool_calls": 2,
    "timeout_seconds": 900.0,
    "context_length": 16384,
    "num_predict": 700,
    "think": false,
    "snippet_chars": 300,
    "instruction_fingerprint": "e3c94a46dc5f050c334ff00da00719326acb6147738331f8fc4c54ed2fb7dac2",
    "provider": "ollama",
    "scene_candidate_count": 30,
    "initial_scene_probe": true,
    "conversation_handoff_fingerprint": "c418d9c241c3e7c049465c1de926ca911c810af96a2082e8077bce0c4b4123e6",
    "reasoning_effort": "none",
    "straightforward_min_tool_calls": 1,
    "final_turn_warning": true,
    "budget_handoff_mode": "preserve_cache",
    "verification_mode": "off",
    "preserve_kv_cache_compaction": true,
    "skip_redundant_synthesis": true,
    "smart_index_tools": true,
    "index_prefill": true,
    "compact_tool_schemas": true,
    "first_pass_citations": true,
    "skip_prefilled_abstention_synthesis": true,
    "disable_unused_indexes": true,
    "prune_unuseful_retrieval": true,
    "prefill_turn1_fastpath": true,
    "parallel_retrieval_fastpath": true,
    "backend_dedup_fastpath": true,
    "skip_wasted_coverage_rewrite": true,
    "native_plain_text_answers": true,
    "compact_tool_outputs": true,
    "fast_retrieval_rerank": true,
    "turn5_tail_fixes": true,
    "parallel_prechecks_and_tools": true,
    "streaming_tool_pipeline": true,
    "full_evidence_finalization": true,
    "tool_free_budget_answer": true,
    "use_teacher_entity_cards": true,
    "teacher_entity_prefill": true,
    "use_teacher_scenes": false,
    "use_teacher_events": true,
    "teacher_events_prefill": true,
    "use_teacher_hierarchy": true,
    "teacher_hierarchy_prefill": true,
    "teacher_compact_grounding": false,
    "teacher_hierarchy_broad_prefill": true,
    "clean_uncited_review": true
  },
  "settings": {
    "retrieval_mode": "full",
    "hyde": true,
    "expansion_count": 3,
    "name_completion": true,
    "scene_search_hits": 10,
    "scene_window": 6,
    "scene_stride": 3,
    "passage_chars": 1200,
    "min_passage_chars": 400,
    "passage_overlap": 0,
    "generation": {
      "temperature": 0.0,
      "context_length": 8192,
      "output_budgets": [
        4096,
        8192
      ]
    },
    "parallel_transformations": false,
    "scene_thinking": false
  },
  "prompts": {},
  "index": {
    "collection": null,
    "corpus_checksum": null
  },
  "models": {
    "embedding_model": {
      "name": "sentence-transformers/multi-qa-MiniLM-L6-cos-v1",
      "revision": "b207367332321f8e44f96e224ef15bc607f4dbf0"
    },
    "reranker_model": {
      "name": "cross-encoder/ms-marco-MiniLM-L-6-v2",
      "revision": "233902d25c440f23af6f7d6e94d2946bac0bee0a"
    },
    "scene_summary_model": {
      "digest": null,
      "name": "gemma4:26b",
      "revision": null
    },
    "query_transformation_model": {
      "digest": "500a1f067a9f782620b40bee6f7b0c89e17ae61f686b92c24933e4ca4b2b8b41",
      "name": "qwen3:8b",
      "revision": null
    }
  },
  "notes": "Released local Ollama qwen4:35b-a3b pipeline extending v2.59 with clean_uncited_review=true (corpus-agnostic meta/clarification bypass, natural contraction abstentions, and stopword-clean evidence term matching before abstention synthesis). Adopted as default on 2026-12-29 after controlled isolation screening, Full-90 validation (0.9490 corr, 0.8000 cit, 0/90 false positives), and explicit user approval."
}
```

## Version v2.65 — Released default: Location metadata prefill and preceding-neighbour tail reading

```json
{
  "id": "v2.65",
  "status": "released",
  "engine": "agent",
  "flow": [
    {
      "name": "prepare"
    },
    {
      "name": "decide"
    },
    {
      "name": "select"
    },
    {
      "name": "tools"
    },
    {
      "name": "review"
    },
    {
      "name": "budget"
    },
    {
      "name": "final"
    }
  ],
  "agent": {
    "model": "qwen4:35b-a3b",
    "tools": [
      "semantic_search",
      "keyword_search",
      "expand_query",
      "search_scenes",
      "read_scene",
      "scene_moment",
      "true_account",
      "entity_card",
      "find_connections",
      "find_names",
      "read_passage",
      "read_chapter",
      "submit_answer"
    ],
    "max_turns": 3,
    "max_tool_calls": 8,
    "min_tool_calls": 2,
    "timeout_seconds": 900.0,
    "context_length": 16384,
    "num_predict": 700,
    "think": false,
    "snippet_chars": 300,
    "instruction_fingerprint": "e3c94a46dc5f050c334ff00da00719326acb6147738331f8fc4c54ed2fb7dac2",
    "provider": "ollama",
    "scene_candidate_count": 30,
    "initial_scene_probe": true,
    "conversation_handoff_fingerprint": "c418d9c241c3e7c049465c1de926ca911c810af96a2082e8077bce0c4b4123e6",
    "reasoning_effort": "none",
    "straightforward_min_tool_calls": 1,
    "final_turn_warning": true,
    "budget_handoff_mode": "preserve_cache",
    "verification_mode": "off",
    "preserve_kv_cache_compaction": true,
    "skip_redundant_synthesis": true,
    "smart_index_tools": true,
    "index_prefill": true,
    "compact_tool_schemas": true,
    "first_pass_citations": true,
    "skip_prefilled_abstention_synthesis": true,
    "disable_unused_indexes": true,
    "prune_unuseful_retrieval": true,
    "prefill_turn1_fastpath": true,
    "parallel_retrieval_fastpath": true,
    "backend_dedup_fastpath": true,
    "skip_wasted_coverage_rewrite": true,
    "native_plain_text_answers": true,
    "compact_tool_outputs": true,
    "fast_retrieval_rerank": true,
    "turn5_tail_fixes": true,
    "parallel_prechecks_and_tools": true,
    "streaming_tool_pipeline": true,
    "full_evidence_finalization": true,
    "tool_free_budget_answer": true,
    "use_teacher_entity_cards": true,
    "teacher_entity_prefill": true,
    "use_teacher_scenes": false,
    "use_teacher_events": true,
    "teacher_events_prefill": true,
    "use_teacher_hierarchy": true,
    "teacher_hierarchy_prefill": true,
    "teacher_compact_grounding": false,
    "teacher_hierarchy_broad_prefill": true,
    "clean_uncited_review": true,
    "location_metadata_prefill": true,
    "neighbour_tail_reading": true
  },
  "settings": {
    "retrieval_mode": "full",
    "hyde": true,
    "expansion_count": 3,
    "name_completion": true,
    "scene_search_hits": 10,
    "scene_window": 6,
    "scene_stride": 3,
    "passage_chars": 1200,
    "min_passage_chars": 400,
    "passage_overlap": 0,
    "generation": {
      "temperature": 0.0,
      "context_length": 8192,
      "output_budgets": [
        4096,
        8192
      ]
    },
    "parallel_transformations": false,
    "scene_thinking": false
  },
  "prompts": {},
  "index": {
    "collection": null,
    "corpus_checksum": null
  },
  "models": {
    "embedding_model": {
      "name": "sentence-transformers/multi-qa-MiniLM-L6-cos-v1",
      "revision": "b207367332321f8e44f96e224ef15bc607f4dbf0"
    },
    "reranker_model": {
      "name": "cross-encoder/ms-marco-MiniLM-L-6-v2",
      "revision": "233902d25c440f23af6f7d6e94d2946bac0bee0a"
    },
    "scene_summary_model": {
      "digest": null,
      "name": "gemma4:26b",
      "revision": null
    },
    "query_transformation_model": {
      "digest": "500a1f067a9f782620b40bee6f7b0c89e17ae61f686b92c24933e4ca4b2b8b41",
      "name": "qwen3:8b",
      "revision": null
    }
  },
  "notes": "Released local Ollama qwen4:35b-a3b pipeline extending v2.64 with location_metadata_prefill=true (corpus-agnostic chapter/section + paragraph metadata prefill with preserved paragraph breaks and exact entity-card canonical name resolution) and neighbour_tail_reading=true (preserve tail of immediately preceding neighbour in read_passage plus entity resolution for unnamed target passages). Adopted as default on 2026-12-29 after controlled screening (1.0000 vs 0.7500 corr, 4.19s vs 7.37s mean lat), Full-90 validation (0.7889 vs 0.7611 cit, 6.86s vs 6.99s TTFT, 0/90 false triggers), and explicit user approval."
}
```
