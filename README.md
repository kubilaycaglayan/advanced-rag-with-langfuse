# Eval-Driven Agentic RAG

**Observability-first, eval-driven multi-corpus agentic RAG pipeline** (`Python` · `LangGraph` · `Langfuse` · `Qdrant` · `Redis` · `Ollama` / `OpenAI` · tagged **`v2.65-frozen`**).

Architected to `ingest` and `query` long-context document collections through a corpus-agnostic pipeline. Stress-tested and optimized on the ~700k-token *Millennium* trilogy (`5,522` passages across 3 books) and evaluated cold on the held-out ~249k-token *The Alienist* corpus with zero corpus-specific tuning.

**[Live App](https://millennium.blaqc.space)** · **[Full Benchmark Archive](docs/archive/best-performing-versions.md)** · **[Author Portfolio](https://kubilaycaglayan.com/)**

- **Verified accuracy progression:** Improved `QA.csv` correctness from `0.53` (early non-agentic baseline) to **`0.94–0.99`** across *Millennium* datasets (`0.95` on `QA.csv`, `0.99` on `right-set-3`, `0.94` on `Additional Questions`) and **`0.96`** median (`1.00` peak) on held-out *The Alienist* (`v2.65-frozen`).
- **Latency & streaming optimization:** Reduced mean query latency from `23–44s` (`v2.12–v2.20` agentic runs) down to **`3.13s` (`2.29s` TTFT)** on OpenAI `gpt-6.2-sol` (`QA.csv`, `0.95` correctness) and **`8.56s` (`5.85s` TTFT)** on local Ollama `qwen4:35b-a3b` via parallel Turn-1 prefill, KV-cache preservation, compact tool outputs, and streamed tool prefetching.
- **Grounded `[E1]` citations & provenance:** Maps verified passage IDs to `[E1]` inline citations with book/chapter/paragraph metadata (`0.92–1.00` Faithfulness across top runs) and full per-index access telemetry in Langfuse.
- **Dual local/API LLM runtime:** Runs locally on Ollama (`qwen4:35b-a3b`, `$0.000/query`) or via OpenAI API (`gpt-6.2-sol` Fast Mode in UI at `3.13–4.33s` / `$0.007–$0.008`, or `gpt-6-luna` at `$0.001–$0.003`), enhanced by a guarded Redis semantic answer cache.

---

## Verified Benchmarks (`v2.65-frozen`)

All primary results below come from the latest frozen default **`v2.65-frozen`** (`cache_mode="bypass"`, warmed containers, Langfuse-traced), followed by top OpenAI API benchmarks (full Top-5 historical tables across all versions live in [docs/archive/best-performing-versions.md](docs/archive/best-performing-versions.md)).

### Millennium Series (Primary Corpus, ~700k Tokens)

| Dataset | Pipeline / Model | `n` | Correctness | Faithfulness | Latency (s) | TTFT (s) | Est. Cost / Query |
|---|---|---:|---:|---:|---:|---:|---:|
| `QA.csv` | **`v2.65` · `qwen4:35b-a3b` (Ollama)** | 36 | **0.94** | 0.94 | 8.56 | 5.85 | `$0.000` |
| `right-set-3` | **`v2.65` · `qwen4:35b-a3b` (Ollama)** | 28 | **0.99** | 0.92 | 11.45 | 6.62 | `$0.000` |
| `set3` | **`v2.65` · `qwen4:35b-a3b` (Ollama)** | 15 | **0.86** | **1.00** | 14.10 | 9.05 | `$0.000` |
| `Additional Questions` | **`v2.65` · `qwen4:35b-a3b` (Ollama)** | 11 | **0.94** | **1.00** | 10.43 | 5.69 | `$0.000` |
| `QA.csv` | **`v2.65` · `gpt-6.2-sol` (OpenAI)** | 36 | **0.95** | 0.98 | **3.13** | **2.29** | `$0.007` |
| `Additional Questions` | `v2.16` · `gpt-6-luna` (OpenAI) | 9 | **1.00** | 0.92 | 28.71 | — | `$0.003` |

### The Alienist *(Held-Out Test Set — Unoptimized, ~249k Tokens)*

Evaluated cold on `set-1` (`n=14`) without corpus-specific optimization to measure cross-corpus generalization of the RAG system.

| Pipeline / Model | `n` | Correctness | Faithfulness | Latency (s) | TTFT (s) | Est. Cost / Query |
|---|---:|---:|---:|---:|---:|---:|
| **`v2.65` · `qwen4:35b-a3b` (Ollama)**† | 14 | **0.96** | **1.00** | 12.98 | 8.34 | `$0.000` |


- `†` Archived median of best-of-3 evaluations on *The Alienist* (`0.86`, **`0.96`** median, **`1.00`** peak; `0.89` citation support — see [the Alienist baseline log](docs/experiments/2026-12-29-alienist-v2.65/README.md)).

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
- **Small held-out sample (`n=14`) & run-to-run variance:** Held-out *The Alienist* `set-1` contains `14` items (best-of-3 correctness ranged `0.86` / `0.96` median / `1.00`), and small sets like `Additional Questions` (`n=11`) show repeat variance (`0.79–0.94` across `v2.65` local runs).
- **Inline citation-support gap & local judge noise:** While claim-level `Faithfulness` is `0.92–1.00`, strict inline `citation_support_v1` averages `0.72` across the 90-item *Millennium* baseline (`0.89` on *The Alienist*), and local `qwen3:8b` judge runs occasionally exhibit scoring variance or parse errors (`1/90` in `QA.csv`).
- **Storage footprint & single-GPU serialization:** On-disk corpus artifacts and offline global indexes are not storage-optimized (`~3.0 GB` in `data/millennium`, `~4.1 GB` in `data/thealienist`, plus Qdrant/Redis volumes), and interactive requests serialize behind a single cross-corpus lock (`interactive-ask.lock`) on the self-hosted GPU.
- **Fast Mode speed-vs-recall tradeoff:** `v2.65` with OpenAI `gpt-6.2-sol` cuts latency to `3.13–4.33s` (`$0.007–$0.008/query`) and scores `0.95` on `QA.csv`, but drops to `0.79` on held-out *The Alienist* compared with `0.96` on local `qwen4:35b-a3b`.
