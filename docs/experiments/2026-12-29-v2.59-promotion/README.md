# v2.59 promotion and deployment

Promoted the audited local Ollama `qwen4:35b-a3b` `v2.59` pipeline (`v2.51` + `teacher_hierarchy_broad_prefill: true`) to the catalog, Langfuse, and Oracle UI default on 2026-12-29 after controlled draft evaluation (`v2.59`–`v2.63`), Full-90 four-dataset validation (`0.9422` vs `0.9213` correctness; `11.07s` vs `11.48s` mean latency; `7.04s` vs `7.55s` mean TTFT), and explicit user approval.

## Release

- Release commit: `93d32f0e4f28f0b515cb42dc03077742aaf5112c`.
- Release seal (`pipelines.sha256`): `3c483e345d533a4836f7e3901e6dbd5bc8c13d0e25489d6fa361ec61f314d669`; all earlier seals unchanged.
- Released Millennium default identity: `pipeline-v2.59-6453aea9` (`pipeline_derived=false`, `status=released`).
- Oracle Express proxy (`frontends/millennium/server/questions.js`) pins `v2.59` for `/api/ask`, `/api/ask/stream`, and `/api/warm`.
- Langfuse `/experiments/run`, CLI, and `/ask` endpoints resolve `v2.59` automatically via `catalog.default`.

## Verification

- Generated settings (`docs/langgraph-pipeline-settings.md`) and execution-graph (`docs/langgraph-execution-graph.md`, signature `v2.59 released default`) pass `--check`.
- Python verification suite: 104/104 tests passed (`test_agent_graph`, `test_current_contract`, `test_graph_integration`, `test_latency_optimizations`, `test_pipeline_drafts`, `test_pipelines`, `test_teacher_rag_wiring`, `test_settings_definitions`, `test_keep_alive`).
- Frontend: 16/16 server tests and 24/24 UI Vitest tests passed.

## Deployment verification

- `app` image: `sha256:ae466b266623bb5c6ddfc4de388393cfe76cd940835fe82734f9f6d404fd6183`.
- `frontend` image: `sha256:e2844192930b262f4b03274f3c7b2b0564113bdec5d5b1732aa3cb2c760f0b49`.
- Running `millenium-app-1` `GIT_REVISION`: `93d32f0e4f28f0b515cb42dc03077742aaf5112c`.
- Local `/health`: HTTP 200 (`status=ok`, `qdrant=ok`, `corpus_id=millennium`).
- Local Oracle (`http://127.0.0.1:43179/`) and public production (`https://millennium.blaqc.space/`): HTTP 200.
- Direct `/ask` (`cache_mode=bypass`, `"What is this about?"`): HTTP 200, `v2.59` released (`pipeline-v2.59-6453aea9`), `5.13s`, trace `4d39a6e77dcc97651d9ad739c67a7afe`.
- Local Oracle JSON + NDJSON stream (`230` events) and public production JSON: all HTTP 200 on `pipeline-v2.59-6453aea9` (stream trace `38ab6cba4c248ea264d3746b3ff3c16a`).
