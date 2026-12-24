# Millennium Index Visualization

Start the Compose service from the repository root with the local Millennium data files and source EPUBs available.

```sh
docker compose up -d --build app index-visualization
```

Compose starts Qdrant as a dependency. The visualization uses the host network to reach Qdrant on port 6334 and binds to IPv4 loopback on port 8765. After the first start, Docker restarts the service if it exits or Docker restarts, unless the service was explicitly stopped. View startup and request logs with `docker compose logs index-visualization`.

For a standalone run with Qdrant already running, use Python 3.9 or newer.

```sh
python frontends/index-visualization/server.py
```

Open [Index Visualization](http://127.0.0.1:8765). The home page links to [Entity cards](http://127.0.0.1:8765/entity-cards), [Passage Embeddings](http://127.0.0.1:8765/passage-embeddings), and [Model Chat](http://127.0.0.1:8765/model-chat). The entity-card explorer uses the card file and Qdrant collection verified against Millennium v2.20. It loads the catalog at startup and reads from Qdrant without changing the index. Model Chat additionally needs the question-answering backend and Ollama models.

## Model Chat

Model Chat compares configured Ollama models through the normal answering API. Each selected model receives the same question through the selected pipeline (v2.33 by default), with retrieval, tools, citations, and Langfuse tracing enabled. Results bypass the answer cache so model comparisons are independent. The page links runs with a comparison ID in Langfuse metadata.

The default model registry contains the trained Q4 and Q8 models. Register additional models without changing the page:

```sh
python frontends/index-visualization/server.py \
  --chat-model q4=Q4=qwen3-8b:v2.33-distill-zeroprose-q4km \
  --chat-model q8=Q8=qwen3-8b:v2.33-distill-zeroprose-q8 \
  --chat-model candidate=Candidate=ollama-tag
```

Use `--chat-pipeline v2.33` to select a released pipeline for the comparison. The answering app must be running at the address given by `--app-url`.

Run the real service smoke test from the repository root after starting the services:

```sh
docker compose run --no-deps --rm -T \
  -v "$PWD:/workspace" \
  -v "$(command -v git):/usr/local/bin/git:ro" \
  -w /workspace \
  -e GIT_CONFIG_COUNT=1 \
  -e GIT_CONFIG_KEY_0=safe.directory \
  -e GIT_CONFIG_VALUE_0=/workspace \
  app python scripts/smoke_model_chat.py
```

The smoke test runs every configured model through Model Chat, requires a streamed answer and trace ID for each run, and polls Langfuse until each `rag ask` observation contains the shared comparison ID.

- Search by name or alias and filter by entity type.
- Choose Current index or a registered build from the Index selector. The selection is part of the URL, and card, passage, and relationship links keep it.
- Open a card to see extracted claims, relationship evidence, and passages grouped by book.
- Use Graph to browse the current entity’s immediate neighbors.
- Open source passages, read adjacent passages in EPUB reading order, and follow links back to cards.
- Bookmark card and passage URLs. Existing bookmarks on the home URL open in the Entity cards explorer. Use the Data source panel to see the exact snapshot and collection.

The default Qdrant address is `http://127.0.0.1:6334`. Use `--qdrant URL` if the address differs and `--port PORT` if 8765 is occupied. To switch snapshots, pass `--cards PATH` and, if needed, the matching extraction cache with `--cache PATH`. Use `--books DIRECTORY` if the source EPUBs are stored outside the corpus directory. The server derives the collection from the card filename and checks that all referenced passages exist. Source windows are shown when the extraction cache provides matching evidence.

To compare the current card file with a registered v2 artifact in the same page, pass `--compare-entity-index ARTIFACT_ID`; the Index selector then offers both, and the default stays the current card file. `--entity-index ARTIFACT_ID` still serves a single artifact instead of the card file. Compose starts the comparison server with the qwen4 build and the teacher roster preview (`--teacher-entity-index`), so the home page shows the `Legacy` and `Teacher-Generated` tabs. Remove the `command` from the `index-visualization` service to serve only the current snapshot. Both catalogs are read-only and load at startup.

## Passage Embeddings

- **Semantic Search** runs the v2.20 agent's passage retrieval for one query. It shows Qdrant's cosine-ranked candidates and the cross-encoder's top results with their scores. A running app API with the v2.20 passage snapshot is required. The app URL defaults to `http://127.0.0.1:8001` and can be overridden with `--app-url`.
- **Passage Neighbors** uses the selected passage's stored vector. Choose a passage by book and chapter, or open the tab from the source reader. Search all books or filter to one book. This tab talks directly to Qdrant and is available in a standalone run.
- Copy the current URL to share the active tab and its query or selected passage.

## Scene Summary Embeddings

- **Browse & Neighbors** lists scene windows in EPUB reading order. Open their source passages in the reader and compare cosine-ranked neighbors. Shared passage counts identify overlapping windows, which are included by default.
- **Semantic Search** embeds the query with the v2.20 encoder and ranks the scene summaries by cosine similarity. It requires the app API.
- **Embedding Map** projects the stored scene vectors onto their first two principal components. Filter by book, click a point to select a scene, and see the current scene and search results highlighted. The map and neighbor view work directly with Qdrant.

The default scene collection belongs to the v2.20 passage snapshot. For a different passage snapshot, set `--scenes COLLECTION` to its matching scene collection. A standalone installation needs NumPy for the map (`python -m pip install numpy`). Tab and scene selections are shareable by URL.

## Keyword & Name Lookup

Open [Keyword & Name Lookup](http://127.0.0.1:8765/keyword-name-lookup) with the app API running against the v2.20 passage snapshot.

- **BM25 vs. Semantic Search** runs both rankings for the same query. BM25 shows normalized terms, passage frequencies, and matched terms. Semantic Search shows the cross-encoder scores and the original cosine ranks. Each result links to the source reader, and shared hits are marked in both columns.
- **Name Lookup** shows the agent's fuzzy spelling suggestions, their most frequent two-word pairings, and their occurrence counts. These suggestions come from capitalized words in the passages.
- **Question normalization** previews the changes the agent's v2.20 name precheck makes to a full question, with counts for the original and suggested spellings.

The URL preserves the active view, submitted queries, and result limit.

## Contextual Passage Embeddings

Open [Contextual Passage Embeddings](http://127.0.0.1:8765/contextual-passage-embeddings) with the app API running. The comparison uses the experimental Millennium `a7eb…` passage snapshot and its paired `_context2` collection. The Data source panel identifies both collections and the v2.20 retrieval models.

- **Cosine similarity** searches both collections with the same query vector.
- **Cross-encoder** reranks each collection's top cosine candidates. The plain side scores passage text and the contextual side scores the stored scene context followed by passage text. The view retains the cosine rank and score for each result.
- Shared passages show how far they moved between rankings. Expand **Stored scene context** on either side or follow the source link to the passage reader. The URL preserves the query, result limit, and ranking mode.

### Extracted Events

Open `/extracted-events` to browse experimental entity-graph statements in trilogy reading order, 20 per page. Filter by book, statement text, or a name or alias from the picker. The chapter overview counts events across all filtered pages and jumps to each chapter's first match. Events show the original extracted names and link to their full source passage windows.

The default snapshot is `data/millennium/entity-cards/millennium_books_a7ebc5a988df037cd2ee_events_a81e895eff71.json`. The explorer resolves its passage IDs against the active passage catalog and uses the entity cards to expand names. To pair a different event snapshot with a custom passage catalog, pass `--events PATH` when starting the server directly.

## Index Version Tabs

Optional teacher-generated indexes can be exposed alongside legacy indexes without changing legacy defaults or routes:

- `--teacher-entity-index ARTIFACT_ID` — registered `entity-claims-v2` artifact for `/entity-cards?version=teacher`
- `--teacher-events PATH` — event snapshot JSON for `/extracted-events?version=teacher`
- `--teacher-scenes COLLECTION` — scene summary Qdrant collection for `/scene-summary-embeddings?version=teacher`
- `--teacher-hierarchy PATH` — hierarchical summary, narrative arcs, and epistemic reversals JSON (corpus/document main plotlines, subplots, false premises/reversals, and Document → Chapter/Section → Scene tree) for `/hierarchical-summaries?version=teacher`

When none of these flags are passed, the home page omits the version tab bar and serves legacy views unchanged. When at least one is configured, `/api/versions` reports the available versions and the home page shows a top `Legacy` / `Teacher-Generated` tab switcher listing only links to available visualizations.

### Hierarchical Summaries

Open `/hierarchical-summaries?version=teacher` (available when `--teacher-hierarchy PATH` is configured) to browse corpus- and document-level narrative arcs, epistemic reversals, and structural summaries backed by `/api/hierarchy`:

- **Overarching & per-document arcs:** `corpus_main_plotline`, `corpus_subplots`, and per-document `main_plotline` and `subplots`.
- **False premises & epistemic reversals:** optional `corpus_reversals` and per-document `reversals` (`false_premise_disproven` and `dismissed_truth_confirmed`) with `premise`, `held_by`, `reality`, and grounded premise/resolution passage previews.
- **Summary tree & previews:** Document → Chapter/Section → Scene hierarchy with live text/document filtering and an inline passage preview pane grounded via `members`/`passage_id`.
