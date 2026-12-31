# Advanced RAG with Langfuse

**Observability-first, eval-driven multi-corpus agentic RAG pipeline** (`Python` · `LangGraph` · `Langfuse` · `Qdrant` · `Redis` · `Ollama` / `OpenAI` · tagged **`v2.65-frozen`**).

Architected to ingest and query arbitrary long-context document collections through a single corpus-agnostic pipeline. Stress-tested and optimized on the ~700k-token *Millennium* trilogy (`5,522` passages across 3 books) and evaluated cold on the held-out ~249k-token *The Alienist* corpus with zero corpus-specific tuning.

**[Live App](https://millennium.blaqc.space)** · **[Full Benchmark Archive](docs/archive/best-performing-versions.md)** · **[Author Portfolio](https://kubilaycaglayan.com/)**

- **Verified accuracy progression:** Improved `QA.csv` correctness from `0.53` (early non-agentic baseline) to **`0.94` (`QA.csv`)**, **`0.99` (`right-set-3`)**, **`0.92` across all 90 *Millennium* items**, and **`0.96` on held-out *The Alienist*** (`v2.65-frozen`, local `qwen4:35b-a3b`).
- **Latency & streaming optimization:** Reduced mean query latency from `23–44s` (`v2.12–v2.20` agentic runs) to **`8.56s` (`QA.csv`, `5.85s` TTFT)** and **`12.98s` (*The Alienist*, `8.34s` TTFT)** via parallel Turn-1 prefill, KV-cache preservation, compact tool outputs, and streamed tool prefetching.
- **Grounded `[E1]` citations & provenance:** Maps verified 8-character passage IDs to `[E1]` inline citations with book/chapter/paragraph metadata (`0.92–1.00` Faithfulness across archived `v2.65` runs) and full per-index access telemetry in Langfuse.
- **Dual local/API LLM runtime:** Runs locally on Ollama (`qwen4:35b-a3b`, `$0.000/query`) or via OpenAI API (`gpt-6-luna`, `$0.001–$0.003/query`; Fast Mode configurable with `gpt-6.2-sol`), fronted by a guarded Redis semantic answer cache.

---

## Verified Benchmarks (`v2.65-frozen`)

Values for archived runs are pulled directly from [docs/archive/best-performing-versions.md](docs/archive/best-performing-versions.md) (`cache_mode="bypass"`, warmed containers, Langfuse-traced). *The Alienist* (`set-1`, `n=14`) was held out without corpus-specific optimization to measure cross-corpus generalization.

| Pipeline / Model | Corpus / Dataset | `n` | Correctness | Faithfulness (`Cit. Support`) | Latency (s) | TTFT (s) | Est. Cost / Query |
|---|---|---:|---:|---:|---:|---:|---:|
| **`v2.65` · `qwen4:35b-a3b` (Ollama)** | *Millennium* — `QA.csv` | 36 | **0.94** | 0.94 (`0.71`*) | **8.56** | **5.85** | `$0.000` |
| **`v2.65` · `qwen4:35b-a3b` (Ollama)** | *Millennium* — `right-set-3` | 28 | **0.99** | 0.92 (`0.77`) | 11.45 | 6.62 | `$0.000` |
| **`v2.65` · `qwen4:35b-a3b` (Ollama)** | *Millennium* — `set3` | 15 | **0.86** | 1.00 (`0.67`) | 14.10 | 9.05 | `$0.000` |
| **`v2.65` · `qwen4:35b-a3b` (Ollama)** | *Millennium* — `Additional Questions`† | 11 | **0.79** | — (`0.73`) | 13.13 | 8.30 | `$0.000` |
| **`v2.65` · `qwen4:35b-a3b` (Ollama)** | ***The Alienist* (held-out) — `set-1`**‡ | 14 | **0.96** | **1.00** (`0.89`) | 12.98 | 8.34 | `$0.000` |
| `v2.20` · `gpt-6-luna` (OpenAI API) | *Millennium* — `QA.csv` | 36 | 0.92 | 0.90 (—) | 10.39 | — | `$0.001` |
| `v2.16` · `gpt-6-luna` (OpenAI API) | *Millennium* — `set3` | 15 | 0.90 | 0.97 (—) | 29.97 | — | `$0.003` |
| `v2.12` · `gpt-6-luna` (OpenAI API) | *The Alienist* (held-out) — `set-1` | 14 | 0.82 | 0.95 (—) | 33.67 | — | `$0.003` |

- **Metric note:** `Faithfulness` (`Faith` in the archive) is the share of answer claims supported by retrieved context on scored items (`19/36`, `22/28`, `12/15`, `13/14`); `Cit. Support` (`citation_support_v1`) checks strict inline citation accuracy across full runs (`*` `35/36` scored on `QA.csv` due to 1 evaluator parse error). `—` denotes runs recorded before TTFT or that metric was instrumented.
- **Full-90 *Millennium* aggregate (`v2.65-frozen`):** `0.92` (`0.9237`) mean correctness, `0.72` (`0.7247`, `89/90`) citation support, `10.94s` mean latency, `6.92s` mean TTFT (`†` `Additional Questions` fell outside the archive Top-5 table and is reported from [the frozen baseline log](docs/experiments/2026-12-29-v2.65-qwen4-four-datasets/README.md) for full transparency). Compared with released `v2.64` (`0.94` Full-90 correctness, `0.76` citation support, `10.97s`), `v2.65` added `location_metadata_prefill` and `neighbour_tail_reading`, lifting located/pronoun-bridge screening from `0.75 → 1.00` (`4.19s` vs `7.37s`) with `0/90` location false triggers.
- **Held-out reproducibility (`‡`):** *The Alienist* `set-1` (`n=14`) ran best-of-3 warmed evaluations (`0.9643`, `0.8571`, `1.0000` correctness); the median run (`0.96`, Rank #1) is archived in [the Alienist baseline log](docs/experiments/2026-12-29-alienist-v2.65/README.md).

---

## Architecture & Retrieval Design (`v2.65-frozen`)

The pipeline compiles as a deterministic 7-node LangGraph `StateGraph` (`app/agent/graph.py`, [docs/langgraph-execution-graph.md](docs/langgraph-execution-graph.md)) with bounded turn/tool budgets and no hidden sub-agents. Every released configuration is sealed in [pipelines.md](pipelines.md) and verified against `pipelines.sha256`.

```mermaid
flowchart TD
    start["User Query"] --> cache{"Redis Semantic Cache (guarded hit?)"}
    cache -->|hit| out["Streamed Answer with [E1] Citations"]
    cache -->|miss| prepare

    subgraph signature["v2.65 released default"]
        prepare["prepare: name recovery, prechecks, parallel scene probe + Turn-1 index prefill"]
        decide{"decide: turns <= 3 and within timeout?"}
        select["select: LLM turn (Ollama qwen4:35b-a3b or OpenAI) + streamed tool prefetch"]
        tools["tools: 6 compact tools (max 8 calls) — BM25, Qdrant + INT8 rerank, scenes, read"]
        review["review: inline citation, coverage, and clean uncited abstention checks"]
        budget["budget: KV-cache-preserving tool-free answer handoff"]
        final["final: conditional synthesis fallback and [E1] citation mapping"]

        prepare --> decide
        decide -->|select| select
        decide -->|budget| budget
        select -->|tools| tools
        select -->|review| review
        tools -->|decide| decide
        tools -->|budget| budget
        tools -->|final| final
        review -->|decide| decide
        review -->|final| final
        budget --> final
    end

    final -->|done| out
```

### Active Execution Stages (`v2.65`)

1. **Question Preparation & Parallel Turn-1 Prefill (`prepare`):**
   - Runs zero-overhead misspelled proper-noun recovery plus conditional corpus-agnostic prechecks (`initial_scene_probe` gated at cross-encoder score `>= -3.0`, `connection_precheck` via audited entity cards, `true_account_precheck`, `sequence_precheck`, pronoun-safe `moment_precheck`, and false-premise death `premise_probe` with Turn-1 direct survival resolution).
   - Concurrently (`parallel_retrieval_fastpath`, shared query vector) runs Turn-1 `index_prefill`: BM25 exact-term hits, dense Qdrant semantic hits (pruned at `< 0.0`), explicit chapter/section + paragraph lookup (`location_metadata_prefill`), and provenance-backed leads from audited Teacher-Generated Entity Cards, Extracted Timeline Events, and Hierarchical Summaries (including broad overview fallback).
2. **Bounded Agent Loop & Streaming Retrieval (`decide` → `select` → `tools`):**
   - Enforces strict runtime bounds (`max_turns=3`, `max_tool_calls=8`, `min_tool_calls=2` or `1` for straightforward/prefilled Turn-1 answers, `context_length=16384`, `num_predict=700`, `think=false`).
   - Exposes **6 compact tools** (`compact_tool_schemas`): `keyword_search` (BM25), `semantic_search` (Qdrant `multi-qa-MiniLM-L6-cos-v1` + INT8 quantized CPU cross-encoder `ms-marco-MiniLM-L-6-v2`), `read_passage` (with `neighbour_tail_reading` preserving preceding paragraph tails, enclosing scene summaries, and unnamed-target entity resolution), `search_scenes`, `read_scene` (auto-resolves passage IDs), and `true_account`.
   - Overlaps read-only search/scene execution with live LLM token streaming (`streaming_tool_pipeline`), formats compact deduplicated tool outputs (`compact_tool_outputs`), and bounds tool payloads at append time (`preserve_kv_cache_compaction`) so earlier turns never bust Ollama's KV cache.
3. **Review, Budget Handoff & Grounded Finalization (`review` / `budget` / `final`):**
   - Accepts native plain-text answers with inline `[8-hex]` passage citations (`native_plain_text_answers`, `first_pass_citations`), clean out-of-corpus abstentions, and meta/clarification replies (`clean_uncited_review`) without a `submit_answer` wrapper.
   - On turn/tool/timeout exhaustion, triggers a KV-cache-preserving tool-free answer handoff (`budget_handoff_mode="preserve_cache"`, `tool_free_budget_answer=true`).
   - Skips redundant synthesis on well-cited or clean abstention drafts (`skip_redundant_synthesis`, `skip_wasted_coverage_rewrite`), running full-evidence query-aware reranked synthesis only as a recovery path, then rewrites verified passage IDs to `[E1]`, `[E2]` citations.
   - *Removed from the `v2.65` hot path for latency:* `expand_query` (HyDE/alternative rewrites), `submit_answer`, legacy entity/name tool schemas, and the always-on LLM `submission_verification` call (`verification_mode="off"`, which previously added `6.6s/call` while passing `19/20` drafts). Full settings are documented in [docs/langgraph-pipeline-settings.md](docs/langgraph-pipeline-settings.md).

### Active Index Stack

- **Passage Vector Index (Qdrant):** Non-overlapping paragraph-merged chunks (`400–1200` chars) embedded with `sentence-transformers/multi-qa-MiniLM-L6-cos-v1`.
- **BM25 Keyword Index:** In-memory exact-term frequencies over passages for names, quotes, and rare nouns.
- **Scene Summary Index (Qdrant):** 6-passage sliding-window summaries (stride 3, generated offline with `gemma4:26b`) embedded for scene-level recall.
- **Audited Global Indexes (Teacher-Generated):** Corpus-agnostic `entity-claims-v2` Entity Cards, Extracted Timeline Events, and Hierarchical Summaries built offline with quote-grounding provenance and surfaced during Turn-1 prefill.

<details>
<summary>Inspect sample index entries (Passage, BM25 Keyword, Scene, Entity Card)</summary>

**Passage index (excerpt):**
```text
ID: 910a9f44-c857-5cc3-906c-6895da8c4b32
Book: The Girl Who Played with Fire · Paragraph: 19 · Page: 56
Text: "When he had got home the morning after the attack on Lundagatan,
      he opened the shoulder bag and spread the contents on the kitchen table."
```

**BM25 keyword index (excerpt for the passage above):**
```text
bag: 2 | wallet: 1 | kronor: 1 | mace: 1
```

**Scene summary index (excerpt):**
```text
Summary: Faste tells Modig to stay away from an interview, accusing her
         of sabotage. Modig slaps Faste after he makes a comment about her
         interest in the interviewee. After Faste walks away, Modig returns
         to Miriam Wu. […]
Passages: 682589de, 705ac181, 752e6a3e, 5f344cd2
```

**Entity card (excerpt):**
```text
Key: mikael blomkvist
Text: Mikael (person, nickname). first name of Blomkvist; another name for
      Blomkvist. Mikael Blomkvist is the brother of Annika Giannini. […]
```

</details>

### Cited Output Format

![Example questions with cited passages](docs/archive/example-questions.svg)
*Archived UI output format (`v2.16` trace) illustrating sentence-level `[E1]`/`[E2]` citations linked to source book, chapter, and paragraph; `v2.65-frozen` preserves the same grounded citation structure at `8.6–13.0s` latency.*

---

## Evaluation Rigor & Real Engineering Lessons

### Eval-Leakage Audit Postmortem (Dec 10–11, 2026)

- **Detection:** A targeted cheating and leakage audit (`ae7fa9c`, [item-72d2d675-cheating-research.md](docs/cheating/item-72d2d675-cheating-research.md), [qwen4-cheating-and-prompt-injections.md](docs/cheating/qwen4-cheating-and-prompt-injections.md)) ran counterfactual passage-alteration and zero-evidence abstention tests. While it confirmed zero harness, cache, or dataset leakage (`0/82` correct `qwen4` answers skipped retrieval), it caught subtle **prompt leakage**: benchmark-aligned examples in `SYSTEM_PROMPT`, tool schemas, and regex cues (e.g., `"Harriet drowned her father"`, `"the Section for Special Analysis"`, `"a factory can be a brickworks"`, `"kitchen bench"` / `"loosened the gun"`, `"nailed his feet to the floor"`, and character surname examples) overlapped `3–6` benchmark items per dataset, alongside occasional `qwen3:8b` judge rubric leniency.
- **Remediation:** Across five tracked releases (`v2.22`–`v2.27`, commits `f59452a` → `de901c1`), every corpus-specific prompt example, schema hint, and retrieval cue was stripped and replaced with corpus-agnostic instructions; the underlying recall gaps (entity aliases, chronological timelines, multi-level summaries) were solved architecturally via audited global indexes instead of prompt hints.
- **Outcome:** Post-cleanup generalization was verified cold on held-out *The Alienist* (`set-1`), reaching **`0.96` correctness** and **`1.00` faithfulness** in `v2.65-frozen` with zero corpus-specific prompt edits.

### Regression Discipline & Trace-Backed Iteration

- **TDD Semantic Cache Guard Fix (`50535e8` → `738ed71`):** Before tagging `v2.65-frozen`, a strict two-commit TDD fix (`tests/test_semantic_cache.py` → `app/cache/similarity.py`) reproduced and eliminated four semantic cache false-positive classes — swapped two-entity subject/object order, passive `"who was/is ... by"` vs. active `"who"` voice, one-sided kinship/relation roles on non-WHO intents, and standalone ordinals outside hardcoded nouns — while preserving compatibility with existing serialized Redis signatures.
- **Langfuse Experiment Rigor:** Every iteration across **65+ pipeline versions** (`51` sealed catalog definitions `v2.16`–`v2.65` in [pipelines.md](pipelines.md) plus earlier `v1.x`–`v2.15` rounds) is tracked with Langfuse traces, per-index access telemetry, warmed one-off containers (`cache_mode="bypass"`), immutable `pipelines.sha256` release seals, and automated verification (`215` Python + `18` frontend unit tests on `v2.65`).

---

## Deployment, FinOps & Honest Limitations

### 24/7 Self-Hosted FinOps

- [millennium.blaqc.space](https://millennium.blaqc.space) runs 24/7 with uptime monitoring on self-hosted Linux Docker Compose infrastructure ([compose.yaml](compose.yaml): dual FastAPI corpus backends `app` / `app-thealienist`, Express/React UI, Qdrant, Redis, and Ollama), kept strictly on loopback behind a Cloudflare Tunnel (`cloudflared`) with SQLite-backed per-IP rolling quotas and a shared cross-corpus ask lock.
- Default local Ollama inference (`qwen4:35b-a3b`) keeps marginal inference spend at **`$0.000/query`** with zero idle cloud GPU burn and visitor-presence model keep-alive (`/warm`, `3m` TTL), while retaining drop-in OpenAI API support (`gpt-6-luna` / Fast Mode `gpt-6.2-sol`) when lower latency is requested.

### Honest Limitations

- **Single-turn Q&A only:** Each request is stateless; multi-turn conversational follow-ups are not supported.
- **Small held-out sample (`n=14`) & tail variance:** Held-out *The Alienist* `set-1` contains `14` items (best-of-3 correctness ranged `0.86` / `0.96` median / `1.00`), and *Millennium* `Additional Questions` (`n=11`) scored `0.79` in the frozen baseline.
- **Inline citation-support gap & local judge noise:** While claim-level `Faithfulness` is `0.92–1.00`, strict inline `citation_support_v1` averages `0.72` across all 90 *Millennium* items (`0.89` on *The Alienist*), and local `qwen3:8b` judge runs occasionally exhibit scoring variance or parse errors (`1/90` in `QA.csv`).
- **Storage footprint & single-GPU serialization:** On-disk corpus artifacts and offline global indexes are not storage-optimized (`~3.0 GB` in `data/millennium`, `~4.1 GB` in `data/thealienist`, plus Qdrant/Redis volumes), and interactive requests serialize behind a single cross-corpus lock (`interactive-ask.lock`) on the self-hosted GPU.
- **API benchmark parity:** Archived OpenAI API runs in [docs/archive/best-performing-versions.md](docs/archive/best-performing-versions.md) reflect `v2.12–v2.20` (`gpt-6-luna`, `$0.001–$0.003/query`); `v2.65-frozen` itself is benchmarked on local `qwen4:35b-a3b`.
