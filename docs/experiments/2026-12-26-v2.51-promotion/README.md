# v2.51 promotion and deployment

Promoted the audited local Ollama `qwen4:35b-a3b` `v2.51` pipeline to the catalog default on 2026-12-26 after the Full-90 validation, deep audit, and explicit user approval.

## Release

- Release commit: `8e511437bcdbdea9a66dc58bebd98bb75250bb37` (pushed to `origin/main`).
- Release seal: `94f77986536187192b912ef7fc95357ebf9b913b68ebf8cc88929e91a35e65f2`; earlier seals are unchanged.
- Released default identity: `pipeline-v2.51-595eb1ad` (`pipeline_derived=false`).
- Teacher event and hierarchy files now use content hashes in pipeline and answer-cache identity, so host and container paths do not change the identity. Runtime paths remain unchanged.
- Oracle's Express proxy pins `v2.51` for ordinary and streaming requests.

## Verification

- Generated settings and execution-graph references pass their `--check` commands.
- 461 applicable Python unittest tests passed. The unrestricted run also contains unrelated pre-existing/environment failures: missing `peft`/`pytest` in the app image, a stale answer-facts fixture digest, and legacy entity-card fixture/fingerprint failures.
- Frontend: 15 server tests and 22 UI tests passed.
- Host and one-off app container produced the same released pipeline ID and cache key.

## Deployment verification

- `app` image: `sha256:b64a5ed2ebec9963e5ebb0a086c85a3bbcf3de403b05edce53767b272ce05f8b`.
- `frontend` image: `sha256:08174943ea29c6f1949fa31c4bab2af3350870db1797a39f76bf48f2035091df`.
- Running app `GIT_REVISION`: `8e511437bcdbdea9a66dc58bebd98bb75250bb37`.
- Local `/health`: HTTP 200, `status=ok`, `qdrant=ok`.
- Local Oracle and public `https://millennium.blaqc.space/`: HTTP 200.
- Direct `/ask` with cache bypass: HTTP 200, released `v2.51`, trace `91d14eb5302ec167deb8691c2c34a5e2`.
- Local Oracle JSON and NDJSON, and public Oracle JSON and NDJSON: all returned `pipeline-v2.51-595eb1ad` with non-empty answers and no error events.
- Recent app/frontend logs show successful startup and HTTP 200 requests; recent cloudflared logs contain no new errors.

Machine-readable results are in `deployment.json`.
