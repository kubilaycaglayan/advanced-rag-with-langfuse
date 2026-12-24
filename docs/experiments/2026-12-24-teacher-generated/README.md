# Teacher-Generated Global Indexes Plan (Full-Context `qwen4:35b-a3b` -> Small-Model RAG)

**Date:** 2026-12-24  
**Status:** Plan outline with verified baseline & machine benchmarks  
**Methodology:** Corpus-agnostic, step-by-step, Langfuse-tracked per [EXPERIMENTING.md](../../../EXPERIMENTING.md)

---

## 1. Objective & Core Thesis

> **HARD INVARIANT — ZERO IMPACT ON LEGACY FLOWS & INDEXES**  
> All existing pipelines, prompts, Qdrant collections, legacy entity/event/scene snapshots, live Docker containers (`compose.yaml`), and default Index Visualization views MUST remain **100% untouched (read-only)**.
> - **Indexes & Artifacts:** Every teacher-generated index is written to a new, separate path, immutable `entity-claims-v2` artifact ID, or new versioned Qdrant collection—never overwriting or mutating existing files or collections.
> - **Pipelines & Evaluations:** Existing answering flows and baseline configs stay unchanged; experiments run opt-in via one-off containers (`docker compose run --no-deps --rm`) with explicit settings/artifact overrides for clean A/B comparison.
> - **Index Visualization Review:** Use the same Index Visualization web app (`frontends/index-visualization/`) with an opt-in top version tab on the main page (`Legacy` default vs `Teacher-Generated`, showing only links to available indexes with no placeholders per `AGENTS.md`) so all legacy indexes, routes, and defaults remain untouched while new artifacts plug in automatically as each stage completes.

Use `qwen4:35b-a3b` loaded once with the full corpus in long context (~747k tokens cached in GPU KV) as an **offline global index builder** to generate high-accuracy, quote-grounded RAG indexes (canonical entity cards & aliases, chronological timelines/plots, global relationship graphs, and hierarchical summaries) consumed at query time by **`qwen3:4b-instruct-2507-q4_K_M`** (primary target, `2.5 GB`) with full inline `[E#]` citation support, keeping **`qwen3:8b`** (`5.2 GB`) as the accuracy fallback/control.

### Target Student Model Selection

| Model | Size | Expected RAG Latency (vs `v2.34` `qwen4` `14.53 s`) | Role |
|---|---:|---|---|
| **`qwen3:4b-instruct-2507-q4_K_M`** | 2.5 GB | **~3–6 s** (~2–4× faster than `v2.34` `qwen4`, ~6–10× faster than full-ctx `34.11 s`) | **Primary target** — natively non-thinking, proven surgical tool-calling & abstention in `step4_7`, distinct from `qwen3:8b` judge. |
| **`qwen3:8b`** | 5.2 GB | ~6–10 s | **Accuracy fallback / control** — stronger untuned multi-hop synthesis if `4b` drops on hard synthesis (note: shares weights with `v2` judge). |
| **`qwen3:1.7b`** | 1.4 GB | ~2–4 s | **Deferred** — too weak untuned for reliable multi-tool citation synthesis. |

Why this path wins over full-corpus closed-book fine-tuning:
- **Quality ceiling proven:** Full-context `qwen4:35b-a3b` achieved **99.0% weighted accuracy** across all 90 evaluation items with zero retrieval.
- **Orders of magnitude faster:** ~1–3 hours of offline indexing after a single 24-minute prefill vs. days–weeks of LoRA/DPO training at measured local rates.
- **100% corpus-agnostic & verifiable:** Every extracted claim/relationship is anchored to a verbatim quote deterministically matched back to an indexed `passage_id`, preserving `citation_support_v1` and avoiding parametric memorization limits.

---

## 2. Verified Baseline Data & Hardware Measurements

### 2.1 Full-Corpus Teacher Upper Bound (`--long-context-without-rag`)

- **Execution ID:** `b1399a3f-38e3-4d85-bb52-7ceabcce2983` (`status: completed`, `90/90` scored, `0` answer failures, `0` judge failures, all Langfuse traces & observations verified)
- **Runner & Config:** `app/experiments/full_corpus_baseline.py`, `docs/experiments/full-corpus-qwen4-baseline.json`, `tests/test_full_corpus_baseline.py`
- **Model & Serving Settings:** `qwen4:35b-a3b` (`Q4_K_M`, max train context `1,048,576`) on dedicated Ollama (`127.0.0.1:11436`), `num_ctx=900096`, `OLLAMA_KV_CACHE_TYPE=q8_0`, `OLLAMA_FLASH_ATTENTION=1`, `OLLAMA_NUM_PARALLEL=1`, `OLLAMA_KEEP_ALIVE=-1`, `think="low"`, `temperature=1` (model default: `top_p=0.95`, `top_k=20`)
- **Evaluator:** `answer_correctness_v2` (`qwen3:8b` on system Ollama `127.0.0.1:11434`, `num_ctx=8192`)
- **Corpus Size (Millennium 3-book EPUB spine text):** `3` documents, `561,639` words, `3,185,038` chars, **`747,492` tokens** (`system_prompt_sha256: 9eb90aaa2adea007...`)
- **Hardware Footprint (AMD Strix Halo `Radeon 8060S`, `48 GiB` GPU GTT cap, `122 GiB` unified RAM):**
  - `qwen4:35b-a3b` alone at 900k (`q8_0` KV): **39.0 GiB / 48.0 GiB VRAM** (`39,928 MiB`) + ~15–18 GiB CPU RAM (mmap PLE embeddings + bounded context checkpoints `≤ 32 × 71.5 MiB`)
  - Co-resident with `qwen3:8b` judge (`6.3 GiB`): **45.3 GiB / 48.0 GiB peak VRAM** (`46,353 MiB`)
  - One-time corpus prefill: **24m 00s** (`1,440.5 s`, ~550–1,000 tok/s)
  - Cached follow-up queries: **~1.6–2.0 s** prompt eval + **~21–23 tok/s** decode (11.3 s short answer; ~33–40 s mean across benchmark)

| Dataset | Items Scored | Mean `answer_correctness_v2` | Mean Latency | Langfuse Dataset Run |
|---|---:|---:|---:|---|
| `QA.csv` | 36 / 36 | **0.9806** | 32.55 s | `http://127.0.0.1:28420/project/millenium/datasets/cmv7zo6nw0007pa7t55mno068/runs/6e8d9b765dcec6dd` |
| `Additional Questions` | 11 / 11 | **1.0000** | 39.63 s | `http://127.0.0.1:28420/project/millenium/datasets/cmv892lbn0005mj7u0q074bua/runs/8a7cb1d26a9777a5` |
| `set3` | 15 / 15 | **0.9933** | 35.81 s | `http://127.0.0.1:28420/project/millenium/datasets/cmvcgm11i0003mj7tbjygxtlr/runs/f2417c924a31a247` |
| `right-set-3` | 28 / 28 | **0.9964** | 32.99 s | `http://127.0.0.1:28420/project/millenium/datasets/cmvcgsorw0005mj7tu0turtdo/runs/12170692135f3cc8` |
| **Weighted Total** | **90 / 90** | **0.9900** | **34.11 s** | All 4 tagged `--long-context-without-rag` |

### 2.2 Reference Comparison: Measured Local Fine-Tuning & Quantization Rates (`cpt-cited-rag`)

From `/home/ubuntu/dev/train-llms/cpt-cited-rag` (`step3`–`step4_7`) on this exact `Radeon 8060S`:
- **Chapter 1 scope alone:** `52 KB` (`~1/60th` of the 3-book corpus), `~547–605` rows/stage (`16.3 MB` total JSONL).
- **Measured data generation (`qwen4:35b-a3b`):** Exp A `17.6 min` (`1.74 s/row`), Exp B `46.4 min` (`4.15 s/row`), rollouts `7.9 min` (`1.06 s/traj`) = `1.20 hrs` for Ch. 1.
- **Measured LoRA training rates:**
  - `Qwen3-1.7B`: `0.89 s/ex-ep` (`max_len=2048` SFT), `1.67 s/ex-ep` (`max_len=5120` SFT), `4.9 s/pair-ep` (`max_len=3584` DPO) -> **4.67 hrs** for Ch. 1.
  - `Qwen3-4B-Instruct-2507`: `1.28 s/ex-ep` (`max_len=2048` SFT), `3.59 s/ex-ep` (`max_len=5120` SFT), `9.79 s/pair-ep` (`max_len=3584` DPO) -> **7.26 hrs** for Ch. 1 (closed-book audited score `0.5901`, with-retrieval `0.7763`).
- **Measured `llama-quantize` (`F16 -> Q4_K_M`):** `Qwen3-1.7B` = **6.1 s** (`1.03 GiB`); `Qwen3-4B` = **15.6 s** (`2.32 GiB`).

| Full 3-Book Fine-Tuning Scenario | Data Gen + Rollouts | Training (`1.7B` / `4B`) | Quantize + Eval | Total (`1.7B` / `4B`) |
|---|---:|---:|---:|---:|
| Lean QA SFT + light DPO (`10k` SFT 2 ep + `2k` DPO 1 ep) | ~6–13 hrs | 8 hrs / 13 hrs | ~0.5 hrs | **~15–22 hrs / ~20–27 hrs** |
| Pragmatic Cited-RAG (`10k` A + `10k` B + `5k` DPO, 2 ep) | ~19–40 hrs | 28 hrs / 54 hrs | ~0.8 hrs | **~2–3 days / ~3–4 days** |
| Ch. 1 density × 60 (`~35k`/stage, 3 ep) | ~72–180 hrs | ~10 days / ~18 days | ~0.8 hrs | **~13–18 days / ~21–26 days** |

---

## 3. Target Teacher-Generated Indexes, Qdrant Impact & Visualizer Review

All 4 artifacts are strictly **additive and opt-in**—existing Qdrant collections, legacy snapshots, and active pipelines are never modified.

| Global Index Artifact | Est. Build Time (cached `qwen4`) | Legacy / Qdrant Impact | Review in Existing Index Visualizer (`Teacher-Generated` top tab) | Value for Small RAG Model |
|---|---:|---|---|---|
| **1. Canonical Entity Cards & Aliases** (`entity-claims-v2`) | ~30–60 min | **None** (new immutable artifact ID; read-only link to existing `passage_id`s) | `/entity-cards` via `--teacher-entity-index <id>` (keeps legacy `current` untouched) | Resolves cross-document aliases, merges scattered entity facts, anchors claims via `quote-spans-v6`. |
| **2. Chronological Plot & Event Timeline** | ~20–40 min | **None** (new separate JSON file; read-only link to existing `passage_id`s) | `/extracted-events` via `--teacher-events <new_file.json>` | Answers sequence, causality, and multi-hop plot questions without multi-turn chunk scanning. |
| **3. Global Relationship Graph** | ~20–40 min | **None** (embedded inside the new `entity-claims-v2` artifact) | `/entity-cards` (relationship links & passages inside each card) | Captures cross-document relationships missed by 6-passage extraction windows. |
| **4. Hierarchical Summaries, Narrative Arcs & Reversals** | ~30–50 min | **New versioned Qdrant collection + optional hierarchy JSON** (existing passage & scene collections untouched) | Scene embeddings in `/scene-summary-embeddings` via `--teacher-scenes <new_collection>` **+** full Corpus/Document Main Plotlines, Subplots, False Premises/Reversals, and Document → Chapter → Scene tree in `/hierarchical-summaries` via `--teacher-hierarchy <new_file.json>` | Improves top-level routing, macro-plot/subplot & misconception/reversal questions, and contextual passage retrieval while keeping current collections intact for A/B comparison. |

---

## 4. Extraction Architecture (Example: Entity Cards)

Keep the full corpus inside a **byte-identical, cached `system` message** so all extraction calls reuse the prefilled GPU KV cache:

1. **Pass 1 — Global Entity Roster (~7 calls, 1 per `entity-claims-v2` class, bounded high-value roster):**
   Extract canonical names, classes (`person`, `organization`, `place`, `object`, `event`, `publication`, `unknown`), cross-document aliases, and disambiguation notes.
   - **Bounded selection strategy (~80–105 entities typical, 108 hard max across all 7 classes):** Instead of listing every one-off background mention (which bloats Pass 1/Pass 2 to thousands of cards while existing keyword + vector passage search already handles one-off lookups cleanly), bound Pass 1 per class to the most central/recurring entities **plus** any entity that carries an alias/nickname/alternate identity or shares a colliding name with another entity:
     - `person`: up to **40** (top recurring figures + any person with aliases/nicknames/cover identities or colliding surnames/names)
     - `organization`: up to **15** (major groups, agencies, companies, and covert/informal factions including official vs informal names)
     - `place`: up to **15** (major recurring locations/addresses with plot relevance or alternate names)
     - `event`: up to **15** (major plot-driving incidents, investigations, trials, or reversals)
     - `object`: up to **10** (plot-critical recurring items/artifacts only; omit mundane one-off items)
     - `publication`: up to **8** (central named publications, reports, or manuscripts)
     - `unknown`: up to **5** (only notable ambiguous named referents; may be empty)
   - **Fallback & audit gate:** Stage 3 Langfuse evaluation will explicitly verify that minor/unindexed one-off entities fall back cleanly to existing keyword/passage search with zero regression; per-class caps can be widened later only if evaluation audits show missed entities.
2. **Pass 2 — Per-Entity Deep Card (1 JSON call per entity, fast & deterministic with `enable_thinking=false` on the frozen KV prefix):**
   Extract topic-grouped claims (`Identity`, `Skills`, `Work`, `Relationships`, `Places`, `Possessions`, `Events`, `Other`), relationships, and an **exact 8–25 word verbatim quote** proving every claim/alias/relationship.
3. **Pass 3 — Deterministic Local Grounding (0 LLM calls):**
   Match each verbatim quote against the indexed Qdrant passages to attach exact `support_passage_ids` (`quote-spans-v6`), drop/log ungrounded claims, and register an immutable `entity-claims-v2` artifact compatible with `ArtifactCatalog` and `citation_support_v1`.

### Corpus-Agnostic Pass-2 User Prompt Template

```text
Extract a complete, grounded entity card for the target entity below using ONLY the provided corpus.
Return valid JSON matching this schema and nothing else:
{
  "canonical_name": "string",
  "entity_class": "person|organization|place|object|event|publication|unknown",
  "aliases": [{"name": "string", "context": "string", "quote": "exact short verbatim quote"}],
  "claims": [
    {"topic": "Identity|Skills|Work|Relationships|Places|Possessions|Events|Other",
     "fact": "concise factual statement",
     "epistemic_status": "verified_fact|false_premise_disproven|dismissed_truth_confirmed|alleged_unverified",
     "held_by": "who believed/claimed it if not ground truth (empty string if verified_fact)",
     "resolution": "what proved it false or confirmed it true (empty string if none)",
     "document": "document title",
     "quote": "exact 8-25 word verbatim quote from the corpus",
     "resolution_quote": "optional exact 8-25 word verbatim quote establishing the reversal"}
  ],
  "relationships": [
    {"target": "canonical name of other entity",
     "relation": "short relation label",
     "qualification": "brief context/timeframe",
     "document": "document title",
     "quote": "exact 8-25 word verbatim quote from the corpus"}
  ]
}
Rules:
- Include facts and aliases across ALL documents in the corpus, resolving nicknames, titles, and alternate identities to this entity.
- Distinguish established ground truth from in-universe false premises, cover stories, or dismissed truths that are later reversed; label `epistemic_status` accurately so small downstream models never confuse an early false belief with final ground truth.
- Every quote MUST appear verbatim in the corpus so it can be matched to a passage ID.
- Do not infer or invent unsupported facts; omit uncertain claims.

Target entity: {canonical_name} ({entity_class})
Known aliases from roster: {aliases}
```

### Citation Support Note
- **RAG mode (primary target):** Pass 3 binds every extracted claim/event to real Qdrant `passage_id`s; retrieved evidence receives standard `[E1]`, `[E2]` labels so small RAG models pass `citation_support_v1` with zero retrieval-contract changes.
- **Direct full-context teacher mode (optional):** Either embed compact passage tags into the prefilled corpus (+~5% tokens, fits comfortably in 900k) or emit verbatim quotes mapped deterministically to passage IDs.

---

## 5. Fail-Safe & Resumability Requirements

| Stage | Fail-Safe Mechanism | Max Rework on Crash |
|---|---|---|
| **KV Prefill** (~24 min) | Persist `llama-server` slot state to disk once prefilled (`/slots/0?action=save`); reloads take seconds after any crash/reboot. | Mid-prefill only (0 once saved) |
| **Pass 1 / Pass 2 Extraction** | Append-only JSONL ledger keyed by `(entity_key, prompt_sha256)`; skip completed keys on restart; atomic JSON writes. | ≤ 1 entity (~15 s) |
| **Pass 3 Grounding & Artifact Build** | Pure deterministic Python; re-runnable in seconds from Pass-2 JSONL. | Seconds |
| **4-Dataset Langfuse Eval** | Per-item local JSONL checkpointing; reuse a single `run_name` per dataset when resuming. | ≤ 1 question |

---

## 6. Healthy 5-Stage Execution Roadmap

| Stage | Scope | Success Gate (Langfuse + Local Audit) |
|---|---|---|
| **Stage 1: Baseline & Freeze KV** | Record `qwen3:4b-instruct-2507-q4_K_M` RAG baseline on `v2.34` across all 4 datasets (`answer_correctness_v2`, `citation_support_v1`, latency; compare vs `v2.34` `qwen4` `14.53 s`); prefill & freeze `qwen4` KV state on disk with thinking disabled (`enable_thinking=false`) after the speed investigation so downstream extraction stays fast and deterministic. | Pinned baseline Langfuse runs + verified instant slot restore on the no-thinking KV freeze. |
| **Parallel Track: Index Visualization Version Tabs** *(runs alongside Stages 1–2)* | Extend `frontends/index-visualization/` with a top version tab switcher on the home page (`Legacy` default vs `Teacher-Generated`) backed by optional read-only CLI flags (`--teacher-entity-index`, `--teacher-events`, `--teacher-scenes`, `--teacher-hierarchy`), versioned API routing (`?version=teacher`), and a corpus-agnostic `/hierarchical-summaries` viewer covering Corpus/Document Main Plotlines, Subplots, and Document → Chapter/Section → Scene summaries, ready before new indexes land. | Legacy routes/UI 100% unchanged when no teacher flags are passed; `Teacher-Generated` tab shows only available index links (zero headings/descriptions/placeholders per `AGENTS.md`); all 4 target indexes (including corpus/document plotlines & subplots) have full UI coverage; unit + browser verification passing. |
| **Stage 2: Entity-Card Pilot** | Run bounded Pass 1 roster (~80–105 entities typical, 108 max across 7 classes) + Pass 2 on 5–10 representative entities + Pass 3 quote grounding against the no-thinking (`enable_thinking=false`) teacher KV freeze. | `≥ 90%` exact verbatim-quote match rate to Qdrant `passage_id`s; zero schema violations. |
| **Stage 3: Full Entity Cards + Eval** | Extract full bounded entity-card artifact (resumable JSONL), register under `entity-claims-v2`, evaluate `qwen3:4b-instruct-2507-q4_K_M` (and `qwen3:8b` fallback if needed) on all 4 datasets without changing prompts; explicitly verify that minor/unindexed entities fall back cleanly to keyword/passage search with zero regression (widen caps later only if audit shows missed entities). | Measurable correctness/retrieval lift over Stage 1 baseline with faster latency (~3–6 s target) and no citation or minor-entity regression. |
| **Stage 4: Timeline & Summaries** | Build & evaluate Chronological Event Timeline first, then Hierarchical Chapter/Scene Summaries (in a new versioned Qdrant collection), one change at a time. | Each added index independently holds or improves correctness, citation support, and latency. |
| **Stage 5: Optional Targeted Student Tuning** | Only if retrieval + global indexes still leave tool-use, citation, or abstention errors on the small model—run small, focused SFT/DPO targeting those failures. | Closes remaining behavioral gaps without multi-week closed-book memorization. |

### Parallel Track Spec: Index Visualization Version Tabs (`frontends/index-visualization/`)

- **Zero legacy regressions:** Existing CLI flags (`--cards`, `--cache`, `--events`, `--scenes`, `--entity-index`, `--compare-entity-index`), API endpoints, default home page links, and live `compose.yaml` service behavior remain completely unchanged.
- **Additive teacher flags in `server.py`:** Add optional `--teacher-entity-index <artifact_id>`, `--teacher-events <path>`, `--teacher-scenes <collection>`, and `--teacher-hierarchy <path>` (and expose an `/api/versions` metadata endpoint reporting which tabs and visualization links are available).
- **Home page (`index.html` + `home.js`):** Follow `AGENTS.md` strictly—show **only** navigation links to available visualizations, with **no** headings, descriptions, or placeholders for unbuilt indexes. When at least one teacher-generated index is configured, render a clean top tab bar (`Legacy` active by default, `Teacher-Generated` second) that switches the visible link list to only the visualizations available in that version (preserving `?version=teacher` / `#version=teacher` on links and back-navigation).
- **Per-page version routing & full 4-index coverage:**
  - `/entity-cards` routes to the teacher `ArtifactCatalog` when `version=teacher` (while preserving legacy `index` switching under `Legacy`), covering Index #1 (Entity Cards & Aliases) and Index #3 (Global Relationship Graph).
  - `/extracted-events` routes to the teacher `EventCatalog` when `version=teacher` (via `?version=teacher` on `/api/events` and `/api/events/catalog`), covering Index #2 (Chronological Plot & Event Timeline).
  - `/scene-summary-embeddings` routes to the teacher scene collection when `version=teacher` (via `?version=teacher` on `/api/scenes`, `/api/scene-map`, `/api/scene-neighbors/*`, and scene search if applicable).
  - `/hierarchical-summaries` (backed by `/api/hierarchy?version=teacher`, shown in the `Teacher-Generated` tab only when `--teacher-hierarchy <path>` is configured) renders a corpus-agnostic view covering:
    - **Corpus-level arcs:** one single overarching **Corpus Main Plotline** (`corpus_main_plotline`) plus **Corpus Subplots / Side Stories** (`corpus_subplots`) spanning across documents.
    - **Per-document arcs:** one single **Document Main Plotline** (`main_plotline`) plus **Document Subplots / Side Stories** (`subplots`) for each document.
    - **False Premises & Epistemic Reversals:** corpus-level (`corpus_reversals`) and per-document (`reversals`) records tracking both things widely believed true that turned out false (`false_premise_disproven`) and truths initially dismissed/hidden that were later confirmed (`dismissed_truth_confirmed`), each with `premise`, `held_by`, `reality`, and grounded passage previews for both premise and resolution.
    - **Structural hierarchy:** **Document → Chapter/Section → Scene** summary tree with search/filtering and clickable linked passage previews (`members` grounded to Qdrant `passage_id`s), completing full UI coverage of Index #4.
- **Corpus-agnostic & verified:** Keep all code and UI labels corpus-agnostic, add automated tests covering both legacy-only mode (no teacher tab shown) and multi-version mode (switching between `Legacy` and `Teacher-Generated` with mock/fixture artifacts), and verify visually in a headless browser without mutating live `compose.yaml` or legacy data.
