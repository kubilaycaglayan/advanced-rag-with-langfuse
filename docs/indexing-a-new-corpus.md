# Indexing a new corpus

This document is the procedure for registering a new corpus and building the indexes that released pipeline `v2.51` needs. Follow it in order. Replace `<id>` with the corpus id. Use `thealienist` and `millennium` only as existing examples of a finished layout.

`v2.51` answers from four corpus-scoped artifacts:

| Artifact | Location |
|---|---|
| Passage vectors | Qdrant collection `<id>_books_<fingerprint[:20]>` |
| Legacy scene summaries | Qdrant collection `<passage-collection>_scenes_<12 hex>` |
| Teacher entity cards | `data/<id>/entity-card-artifacts/builds/<build_id>/` |
| Teacher events and hierarchy | `data/<id>/teacher-indexes/` |

`v2.51` keeps legacy scenes (`use_teacher_scenes=false`). Publish teacher entity cards, events, and hierarchy.

## Isolation

Work from the repository root. Keep the live Compose stack on its current corpus unless the user asked to serve the new corpus. One-off containers leave that live app untouched.

Write new artifacts only under `data/<id>/` and a new `docs/experiments/<date>-<id>-index/` directory. Leave every other corpus's Qdrant collections, `data/<other>/teacher-kv/`, `data/<other>/teacher-indexes/`, `compose.yaml`, live `.env`, and the Index Visualization service on port 8765 unchanged.

The GPU pool is fixed at 48 GiB. llama-server on `127.0.0.1:11437` and Ollama on `127.0.0.1:11434` must not hold models at the same time. Unload Ollama before starting llama-server. Stop llama-server and confirm GPU GTT is idle before loading an Ollama model.

Host Qdrant is `http://127.0.0.1:6334`. The live app health endpoint is `http://127.0.0.1:8001/health`. Langfuse is `http://127.0.0.1:28420`. GPU GTT usage is `/sys/class/drm/card1/device/mem_info_gtt_used`.

`/data/`, `/corpora/*/books/`, and `**/.env.*` are gitignored. Do not commit books, generated indexes, KV slots, ledgers, or secrets. Do not commit unless the user asks.

## Runtime commands

Compose interpolates the host `CORPUS_ID` into the corpus mount and `CORPUS_ROOT`. Export it in the host shell before every Compose command. Passing `-e CORPUS_ID=<id>` alone leaves the mount on the default corpus.

The app image has no `git`. Experiment and resolve commands need the git binary mount and `safe.directory`.

Use this one-off app container for repository Python that reads or writes corpus data:

```bash
export CORPUS_ID=<id>
docker compose run --no-deps --rm -T \
  -v "$PWD:/workspace" \
  -v "$(command -v git):/usr/local/bin/git:ro" \
  -w /workspace \
  -e GIT_CONFIG_COUNT=1 \
  -e GIT_CONFIG_KEY_0=safe.directory \
  -e GIT_CONFIG_VALUE_0=/workspace \
  -e CORPUS_ID=<id> \
  --env-from-file .env.<id> \
  app python -m app.experiments --help
```

Replace the command after `app` as needed. `--env-from-file` is the Compose flag; `--env-file` is rejected. Put the new corpus's Langfuse keys in `.env.<id>`. Do not edit live `.env` to switch the running stack.

`data/<id>/` may be root-owned after a container write. Run Pass 3 grounding, gates, artifact rebuilds, inventory export, and publish from the one-off container. Host Python is fine for the KV freeze and for teacher extraction against llama-server.

Inside the container, `QDRANT_URL` is `http://127.0.0.1:6334`, `EXPERIMENT_DATA_DIR` is `/data`, and the corpus books path is `/corpora/<id>/books`. Teacher artifact `--root` is `/data/<id>`. On the host, set `QDRANT_URL=http://127.0.0.1:6334` and `CORPUS_ID=<id>` before any command that resolves a pipeline or reads Qdrant.

## 1. Register the corpus

Create `corpora/<id>/corpus.yaml`. The file `id` must match the directory name and `CORPUS_ID`. `books` and every question-set `path` must stay inside `corpora/<id>/`.

```yaml
id: <id>
title: <human title>
language: en
profile: <id>
books: books
question_sets:
  <dataset-name>:
    path: <dataset-name>.csv
    langfuse_dataset: <dataset-name>
langfuse:
  enabled: true
  tracing_required: true
  project: <id>
  default_dataset: <dataset-name>
  evaluator_prefix: <id>
  evaluators:
    - answer_correctness_v2
    - citation_support_v1
```

Place the EPUB files in `corpora/<id>/books/`. The passage indexer reads `*.epub` only. Place each question CSV beside `corpus.yaml`. The importer requires exactly the columns `question` and `answer`, case-insensitive, with no blank values and no duplicate normalized questions.

Add `corpora/<id>/quality-evaluators.json` if quality measurement will run. Indexing and `v2.51` experiments do not read that file. Retrieval qrels and answer-facts files are optional and stay inside the corpus directory.

Create the behavior profile:

```
app/corpus_profiles/<id>/__init__.py
app/corpus_profiles/<id>/profile.py
app/corpus_profiles/<id>/agent-system.txt
```

`__init__.py` can be a one-line package marker. `profile.py` must export `PROFILE`, a `CorpusProfile` whose `id` equals the profile id in `corpus.yaml`. Set `name_pattern` and `name_word_pattern` for the corpus language. Put corpus-specific answering, synthesis, and tool wording in the profile and in `agent-system.txt`. Keep pipeline prompts, teacher prompts, and tests corpus-agnostic. Use `app/corpus_profiles/thealienist/` as a finished profile layout.

Confirm registration before indexing:

```bash
export CORPUS_ID=<id>
CORPUS_ID=<id> python3 -c "from app.corpus_config import corpus_config; from app.corpus_profiles import load_profile, agent_prompt; c=corpus_config(); p=load_profile(); print(c.id, c.books, p.id, len(agent_prompt()))"
```

The books path must exist and contain the EPUBs. `load_profile()` fails if the profile module is missing or `PROFILE.id` does not match.

## 2. Prepare Langfuse

Create a Langfuse project whose name equals `langfuse.project` in `corpus.yaml`. Create project-scoped API keys and store them only in `.env.<id>` with `LANGFUSE_PUBLIC_KEY`, `LANGFUSE_SECRET_KEY`, `LANGFUSE_ENABLED=true`, `CORPUS_ID=<id>`, and `DATASET_NAME=<dataset-name>`.

Bootstrap missing prompts and evaluators, then seed the dataset, both in the one-off container:

```bash
# after the one-off prefix above
app python -m app.prompt_assets --create-missing
app python -m app.prompt_assets
app python -m app.seed_dataset
app python -m app.seed_dataset --check-only
```

`--check-only` must report the configured project name, a dataset id, and the expected item count. Evaluator names are `<evaluator_prefix>-answer_correctness_v2` and `<evaluator_prefix>-citation_support_v1`. Reconciliation reports mismatches; it does not replace existing versions unless `--create-new-versions` is passed.

## 3. Build passage and scene indexes

Inspect each EPUB before the first build. The passage indexer starts collecting only after a heading matching `PROLOGUE` or `CHAPTER 1`. A book whose narrative never uses those headings can produce an empty or truncated collection. After the build, require a non-zero passage count and sample passages from the opening, middle, and end of the narrative.

Scene summaries use Ollama `gemma4:26b`. Passage embeddings use `sentence-transformers/multi-qa-MiniLM-L6-cos-v1` on CPU. Unload any other GPU model first. Confirm `http://127.0.0.1:11434/api/ps` lists only `gemma4:26b` while scenes are built, and that llama-server on port 11437 is down.

`build_index` and `POST /index` write passages, then scenes, then call `build_entity_cards`. That last call is read-only and raises `legacy entity snapshots are read-only` when no legacy snapshot exists. A new corpus has no such snapshot. Do not invent one. Build passages and scenes directly, then stop:

```bash
# one-off container, CORPUS_ID=<id>, Ollama holding gemma4:26b
app python - <<'PY'
import os
from qdrant_client import QdrantClient
from sentence_transformers import SentenceTransformer
from app.pipelines.resolver import resolve
from app.indexing.passages import _build_passage_index
from app.indexing.scenes import build_scene_index, scene_collection

run = resolve("v2.51")
qdrant = QdrantClient(url=os.getenv("QDRANT_URL", "http://127.0.0.1:6334"), timeout=30)
passages = _build_passage_index(run.config, qdrant)
encoder = SentenceTransformer(
    run.config.embedding_model.name,
    device="cpu",
    revision=run.config.embedding_model.revision,
)
scenes = build_scene_index(passages["collection"], run.config, qdrant, encoder)
print({
    "collection": passages["collection"],
    "passages_indexed": passages["passages_indexed"],
    "scene_collection": scene_collection(passages["collection"], run.config),
    "scenes": scenes,
})
PY
```

A matching ready passage manifest is reused. An incomplete manifest requires an explicit rebuild; do not delete another corpus's collections to recover.

[We should talk about this topic and sort it out before the next indexing, so bring it up when the indexing required, do not start indexing before sorting this out, and use 6 emojis when referencing this topic] After `build_scene_index` finishes, audit the generated scene summaries before moving on. Because `build_scene_index` summarizes fixed 6-passage windows without preceding context, windows opening with pronouns or mixing first names and surnames can misgender characters, split one character into two, or leave speakers unnamed (`"a woman tells a man"`, `"the woman threatens the woman"`). Scan the scene collection for self-referential generic speaker phrases, split first/surname pairings, and unnamed-speaker summaries; repair any broken summaries in both `data/<id>/scene-summaries.jsonl` and Qdrant (re-embedding with the configured `embedding_model`), evict any stale retrieval-cache entries if updating an existing corpus, and log applied repairs under `corpora/<id>/` (see `corpora/millennium/scene-summary-repairs.md` for the detailed Millennium repair log and before/after examples).

`v2.51` resolve loads `data/<id>/teacher-indexes/manifest.json` when that file exists. If the teacher `entity_index` is already published, experiment execution calls `validate_index` and does not rebuild. `validate_index` then requires a ready passage collection, the legacy scene collection, and the teacher artifact. Build passages and scenes before publishing teacher indexes. If teacher indexes are missing, resolve leaves `entity_index` unset and a later experiment calls `build_index`, which fails at the legacy entity-card step.

Export the read-only passage inventory after the passage collection is ready:

```bash
app python -m app.entity_cards inventory --pipeline v2.51 --output /workspace/docs/experiments/<date>-<id>-index/passages-v2.51.json
```

`live_inventory` requires that ready collection. The inventory JSON must contain `corpus=<id>`, the passage `collection`, `corpus_checksum`, and every passage source row. Teacher grounding, timeline, summaries, and audit all read this file.

## 4. Freeze the teacher KV slot

Teacher extraction reuses one frozen `qwen4:35b-a3b` prefix of the full corpus. Build that slot under `data/<id>/teacher-kv/`. Do not reuse `docs/experiments/2026-12-24-teacher-generated/freeze_qwen4_kv.py` or the Stage 2/4 Millennium wrappers; those paths are Millennium-specific. `docs/experiments/2026-12-26-alienist-v2.51/freeze_alienist_kv.py` is a working freeze script whose corpus paths must be rewritten for `<id>`.

Before the freeze:

1. Confirm `data/millennium/teacher-kv/qwen4-35b-a3b-corpus-slot0-nothink.bin` still exists and record its byte size. Leave that file untouched.
2. Unload every Ollama model. Confirm `/api/ps` is empty.
3. Confirm port 11437 is down.

Load the corpus prompt with `app.experiments.full_corpus_baseline.load_corpus_prompt` on `corpora/<id>/books`. Write the prompt with `Path.write_bytes`. A later `Path.read_text` can change newlines and miss the frozen prefix.

Start `/usr/local/lib/ollama/llama-server` with:

| Setting | Value |
|---|---|
| Model blob | `/usr/share/ollama/.ollama/models/blobs/sha256-daea797ee6a0390bb39e5326cc8655400d2adaff038a9ef663991723546af1f5` |
| Bind | `127.0.0.1:11437` |
| Alias | `qwen4:35b-a3b` |
| Context | `900096` |
| KV cache | `q8_0` / `q8_0` |
| Slot save path | `data/<id>/teacher-kv` |
| Decode | `--spec-type draft-mtp --spec-draft-n-max 4 --spec-draft-backend-sampling --load-mode dio -b 512 -ub 512` |
| GPU libraries | `LD_LIBRARY_PATH=/usr/local/lib/ollama/rocm_v7_2:/usr/local/lib/ollama` and `GGML_BACKEND_PATH=/usr/local/lib/ollama/rocm_v7_2/libggml-hip.so` |

Also pass `--no-mmproj -ngl 999 -fa on -np 1 --jinja --no-context-shift`. `GGML_BACKEND_PATH` must be that plugin file. A directory path leaves the server on CPU.

Tokenize the system prompt on the running server. Stop if the token count is 0 or does not fit in `900096` with 2048 tokens of headroom.

Prefill slot 0 with the exact prompt bytes, user text `Reply with the single word OK.`, `max_tokens=1`, `temperature=0`, `cache_prompt=true`, `id_slot=0`, and `chat_template_kwargs={"enable_thinking": false}`. Save slot 0 as `qwen4-35b-a3b-corpus-slot0-nothink.bin`. Erase the live slot, restore the saved file, then send a short cached follow-up with the same thinking flag. Accept the freeze only when restore is fast, the follow-up reuses the prefix, `reasoning_content` is empty, and the Millennium slot size is unchanged.

The slot filename `qwen4-35b-a3b-corpus-slot0-nothink.bin` is shared across corpora. Isolation comes from llama-server `--slot-save-path data/<id>/teacher-kv`. Keep that server, with that slot-save path, running for every later restore. A server started on another corpus's slot directory restores the wrong prefix.

Record prompt SHA-256, token count, prefill time, restore time, and slot bytes in the experiment directory.

If the first prefill dies with a ROCm illegal memory access, stop the server, confirm GTT is idle, and retry the freeze once from a clean load. Keep the failed attempt's logs.

## 5. Extract, ground, and gate teacher indexes

Every live teacher call needs `--confirm-inference`. Pass 1, Pass 2, timeline, and summaries use the frozen full-corpus prefix: `--think off`, `--restore-slot`, `--slot-filename qwen4-35b-a3b-corpus-slot0-nothink.bin`, llama-server `http://127.0.0.1:11437`, model `qwen4:35b-a3b`. Omit `--per-document`, `--document`, and `--document-index` so the call reuses that prefix. `--per-document` switches to a single-document prefix and misses the frozen slot.

Keep `--max-attempts` high enough to resume a target that already exhausted the default of 3. Ledgers skip a target that already has a successful row for the same prompt hash. Judge completion by unique successful target keys.

Use a fresh ledger directory per stage under `docs/experiments/<date>-<id>-index/teacher-build/`.

### Entity cards

```bash
python3 -u -m app.entity_cards.teacher_extract \
  --corpus-dir corpora/<id>/books \
  --ledger-dir docs/experiments/<date>-<id>-index/teacher-build/cards \
  --pass 1 --restore-slot --confirm-inference

python3 -u -m app.entity_cards.teacher_extract \
  --corpus-dir corpora/<id>/books \
  --ledger-dir docs/experiments/<date>-<id>-index/teacher-build/cards \
  --roster docs/experiments/<date>-<id>-index/teacher-build/cards/roster.json \
  --pass 2 --restore-slot --confirm-inference
```

Pass 1 writes `roster.json`. Pass 2 writes `cards.json`. Full Pass 2 must omit `--pilot-count`.

Ground and gate in the one-off container. `--root` is the corpus data directory. Pass `--passages` so grounding does not depend on the `teacher_ground` default pipeline `v2.34`.

```bash
app python -m app.entity_cards.teacher_ground \
  --cards /workspace/docs/experiments/<date>-<id>-index/teacher-build/cards/cards.json \
  --passages /workspace/docs/experiments/<date>-<id>-index/passages-v2.51.json \
  --roster /workspace/docs/experiments/<date>-<id>-index/teacher-build/cards/roster.json \
  --root /data/<id> \
  --report /workspace/docs/experiments/<date>-<id>-index/teacher-build/cards/pass3-grounding.json

app python -m app.entity_cards.teacher_gate \
  --cards /workspace/docs/experiments/<date>-<id>-index/teacher-build/cards/cards.json \
  --passages /workspace/docs/experiments/<date>-<id>-index/passages-v2.51.json \
  --artifact-id <ec2_id printed by teacher_ground> \
  --root /data/<id> \
  --output /workspace/docs/experiments/<date>-<id>-index/teacher-build/cards/full-gate.json
```

Pass 3 writes an immutable `ec2_<64 hex>` artifact under `data/<id>/entity-card-artifacts/builds/`. The quote-match gate for cards, events, and hierarchy is `matched_quotes / total_quotes >= 0.90`. Count every returned quote. Keep unmatched quotes in the denominator. Schema or artifact errors fail the card gate even when the rate passes.

### Timeline

```bash
python3 -u -m app.indexing.teacher_timeline \
  --corpus-dir corpora/<id>/books \
  --ledger-dir docs/experiments/<date>-<id>-index/teacher-build/timeline \
  --output-dir docs/experiments/<date>-<id>-index/teacher-build/timeline \
  --passages docs/experiments/<date>-<id>-index/passages-v2.51.json \
  --restore-slot --confirm-inference
```

The run writes `timeline-grounded.json`, `timeline-gate.json`, and `events.json`. `timeline-grounded.json` keeps `document`, quote, and span on each event. `events.json` is the published catalog: `fact`, `people`, and `members`, and only events that received a passage member. Require the quote-match gate on `timeline-gate.json`.

### Hierarchy

```bash
python3 -u -m app.indexing.teacher_summaries \
  --corpus-dir corpora/<id>/books \
  --ledger-dir docs/experiments/<date>-<id>-index/teacher-build/summaries \
  --output-dir docs/experiments/<date>-<id>-index/teacher-build/summaries \
  --passages docs/experiments/<date>-<id>-index/passages-v2.51.json \
  --restore-slot --confirm-inference
```

The run writes `hierarchy.json`, `summaries-gate.json`, and `scenes.jsonl`. Summary grounding attaches source document text before matching; a missing corpus directory yields no document text and drops the match rate. Require the quote-match gate on `summaries-gate.json` and at least one grounded scene record.

If a stage fails, keep the ledger and raw replies, fix the cause, and resume the same command. Do not start a second ledger for the same successful prefix.

## 6. Audit and repair

The local full-book audit uses llama-server and a single-document prefix. Restore of the corpus slot is unnecessary. Keep Ollama empty. Audit one document at a time, in corpus order. For document 2 and later, pass the previous document's repaired hierarchy and timeline.

`--timeline` must be `timeline-grounded.json` or the repaired grounded object. Catalog `events.json` rows have no `document`, so the auditor skips them.

The CLI default is `--think low`. The Alienist publish used `--think off --temperature 0.2`. Use that same pair unless the user asks for another setting.

```bash
python3 -u -m app.indexing.teacher_fullbook_audit \
  --corpus-dir corpora/<id>/books \
  --document-index 1 \
  --passages docs/experiments/<date>-<id>-index/passages-v2.51.json \
  --hierarchy docs/experiments/<date>-<id>-index/teacher-build/summaries/hierarchy.json \
  --timeline docs/experiments/<date>-<id>-index/teacher-build/timeline/timeline-grounded.json \
  --cards docs/experiments/<date>-<id>-index/teacher-build/cards/cards.json \
  --ledger-dir docs/experiments/<date>-<id>-index/teacher-build/audit/doc1 \
  --output-dir docs/experiments/<date>-<id>-index/teacher-build/audit/doc1 \
  --think off --temperature 0.2 --apply --confirm-inference
```

For each later document, point `--hierarchy`, `--timeline`, and `--cards` at the previous document's repaired outputs, and write that document into its own `audit/docN` directory.

`--apply` writes `hierarchy-repaired.json`, `timeline-repaired.json`, `cards-repaired.json`, `scenes-repaired.jsonl`, `fullbook-audit-report.json`, and `applied-changes.json`. Only quote-verified findings are applied.

After repair, rebuild the published forms.

Re-ground repaired cards into a new artifact. Leave the pre-audit `ec2_` build in place:

```bash
app python -m app.entity_cards.teacher_ground \
  --cards /workspace/docs/experiments/<date>-<id>-index/teacher-build/audit/cards-repaired.json \
  --passages /workspace/docs/experiments/<date>-<id>-index/passages-v2.51.json \
  --roster /workspace/docs/experiments/<date>-<id>-index/teacher-build/cards/roster.json \
  --root /data/<id> \
  --report /workspace/docs/experiments/<date>-<id>-index/teacher-build/audit/pass3-repaired-grounding.json
```

Gate that new artifact with `teacher_gate` and require the quote-match gate again.

Rebuild the event catalog from `timeline-repaired.json`: keep `fact`, `people`, and `members` for every repaired event whose `members` list is non-empty. Write that list as the publish candidate. If the audit changed no timeline facts, the original `events.json` remains valid.

Re-ground the repaired hierarchy in the one-off container. Attach document texts first. Ground corpus-level quotes from the assembled keys `corpus_main_plotline`, `corpus_subplots`, and `corpus_reversals`, then ground each document summary. Write the grounded hierarchy and require the quote-match gate. Feed `collect_corpus_quotes` the assembled hierarchy payload. Remapped quote keys miss the corpus-level quotes and under-count the gate.

```bash
app python - <<'PY'
import json
from pathlib import Path
from app.entity_cards.teacher_ground import load_passages_file
from app.indexing.teacher_summaries import (
    _attach_members, attach_document_texts, collect_corpus_quotes,
    ground_document_summary, ground_quote_list,
)

root = Path("/workspace/docs/experiments/<date>-<id>-index")
hierarchy = json.loads((root / "teacher-build/audit/doc1/hierarchy-repaired.json").read_text())
inventory = load_passages_file(root / "passages-v2.51.json")
sources = inventory["sources"]
attach_document_texts(sources, Path("/corpora/<id>/books"))
corpus_payload = {key: hierarchy[key] for key in ("corpus_main_plotline", "corpus_subplots", "corpus_reversals") if key in hierarchy}
total = matched = 0
grounded_corpus = corpus_payload
if corpus_payload:
    report = ground_quote_list(collect_corpus_quotes(corpus_payload), sources)
    grounded_corpus = _attach_members(corpus_payload, report["quotes"])
    total += report["total_quotes"]
    matched += report["matched_quotes"]
grounded_docs = []
for document in hierarchy["documents"]:
    grounded = ground_document_summary(document, sources)
    grounded_docs.append(grounded["document"])
    total += grounded["total_quotes"]
    matched += grounded["matched_quotes"]
rate = (matched / total) if total else 0.0
out = root / "teacher-build/audit/hierarchy-grounded.json"
out.write_text(json.dumps({"documents": grounded_docs, **grounded_corpus}, ensure_ascii=False, indent=2) + "\n")
print({"matched_quotes": matched, "total_quotes": total, "quote_match_rate": rate, "passed": rate >= 0.90})
raise SystemExit(0 if rate >= 0.90 else 1)
PY
```

Use the last document's `hierarchy-repaired.json` as the input when the corpus has more than one book.

## 7. Publish

Create `data/<id>/teacher-indexes/` and write:

| File | Source |
|---|---|
| `timeline-events.json` | Final event catalog |
| `hierarchy.json` | Final grounded hierarchy |
| `manifest.json` | Pointers below |

```json
{
  "entity_index": "ec2_<published build id>",
  "events_file": "timeline-events.json",
  "hierarchy_file": "hierarchy.json"
}
```

`v2.51` reads `entity_index`, `events_file`, and `hierarchy_file` from this manifest. The events and hierarchy paths are resolved relative to `data/<id>/teacher-indexes/`.

Stop llama-server. Confirm port 11437 is down, Ollama `/api/ps` is empty, and GPU GTT has returned to idle. Confirm the Millennium KV slot size is unchanged.

## 8. Acceptance checks

Resolve `v2.51` for the new corpus in the one-off container:

```bash
app python -c "from app.pipelines.resolver import resolve; r=resolve('v2.51'); print(r.index.get('entity_index')); print(r.config.teacher_events_path); print(r.config.teacher_hierarchy_path); print(r.index.get('collection'))"
```

Require all of the following:

| Check | Pass condition |
|---|---|
| Corpus identity | Resolve and inventory `corpus` equal `<id>` |
| Passages | Ready collection `<id>_books_…` with matching manifest counts |
| Scenes | Legacy scene collection for that passage collection exists |
| Entity cards | `entity_index` is the published `ec2_` id and `validate_index` loads it |
| Events | `teacher_events_path` ends with `data/<id>/teacher-indexes/timeline-events.json` |
| Hierarchy | `teacher_hierarchy_path` ends with `data/<id>/teacher-indexes/hierarchy.json` |
| Gates | Cards, events, and hierarchy each pass the quote-match gate |
| Live stack | `http://127.0.0.1:8001/health` still reports the previous `corpus_id` unless the user asked to switch |

Then stop. A warmup question and a dataset experiment are separate work. They need llama-server stopped, Ollama `qwen4:35b-a3b` for answering, and `qwen3:8b` for judges.

## Failure stops

Stop and report, without publishing, when any of these happen:

- Registration files are missing, or `corpus.yaml` `id` does not match `CORPUS_ID`.
- The one-off container cannot see `/corpora/<id>/corpus.yaml`.
- Passage count is 0 or the narrative is missing from the inventory.
- The corpus prompt does not fit the freeze context.
- Any quote-match gate fails.
- `v2.51` resolve returns an empty `entity_index`, `teacher_events_path`, or `teacher_hierarchy_path`.
- A command would write into another corpus's data directory, Qdrant collection, or KV slot.
