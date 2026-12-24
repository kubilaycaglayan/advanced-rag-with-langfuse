# Stage 2 — Pass 1 Operational Limits & Risk Checklist

Evaluate this checklist immediately after Stage 2 Pass 1 (`2.2`) finishes and before committing to full Stage 3 extraction. Update the **Post-Pass 1 Finding** column and evaluation checkboxes with observed Pass 1 telemetry to decide whether any runtime, prompt, or KV-freeze adjustments are required before scaling up.

## Full Limits & Risks

| Limit / Risk | Likelihood | Current Value / Cause | Impact | Mitigation | Post-Pass 1 Finding |
| --- | --- | --- | --- | --- | --- |
| Slowness / over-thinking | Very High | Frozen KV prefix runs with `think=high` at `~6.2 tok/s`; scaled across hundreds of entities in Stage 3 | Multi-hour wall-clock runtime and high latency per entity call | Measure Pass 1 reasoning vs. output token ratio; if excessive, evaluate re-freezing the corpus KV cache with `think=low` or `think=off` before Stage 3 | **RESOLVED** — MTP + `enable_thinking=false` lifted 748k decode from `6.4` to `22.0–23.6 tok/s` (~3.6x); bounded caps cut Pass 1 from >30m timeout to 10.8m total. Projected Stage 2 pilot (8 entities): ~5–9 min; full Stage 3 (111 entities @ ~800–1,500 tok/card): ~1–2 hrs. |
| All-or-nothing JSON validation | High | `MAX_ATTEMPTS=3` with strict `validate_pass1_payload`; raw model reply is discarded before rejection | Wasted compute on minor formatting drift and no diagnostic artifact to inspect failed attempts | Log/persist raw replies alongside validation errors on every attempt before retrying; relax or repair non-structural JSON issues if observed | **OBSERVED (1/8 calls)** — `object` attempt 1 hit `invalid JSON in llama-server SSE stream` and cleanly succeeded on attempt 2; raw reply archival (`raw/`) is active. |
| Greedy thinking/output loop | High | Deterministic decoding (`temperature=0`, `repeat_penalty=1.0`) combined with `think=high`, hidden until completion while `stream=false` | Silent hangs or runaway generation consuming budget without early visibility | Enable streaming (`stream=true`) with progress/repetition monitoring and raw reply capture; apply a small `repeat_penalty` or bounded token cap if looping occurs | **NOT OBSERVED** — 0 loops across all 7 classes with thinking off and streaming live peek (`temperature=0`); `person` slightly exceeded the soft 40 cap (43 returned) but stayed tight and clean. |
| Quote grounding gate | Medium–High | Pass 2→3 grounder enforces `8–25` words exact/typographic verbatim match with a `>=90%` pilot pass gate | Pilot fails gate or Stage 3 drops valid claims due to paraphrase, truncation, or quote-length violations | Inspect Pass 2 pilot mismatches early; tighten quote-length/verbatim prompt instructions or review typographic normalization rules before full Stage 3 | **PENDING PASS 2** — primary remaining risk to test in the 8-entity Stage 2 pilot (`>=90%` gate). Live streaming also caught an ISO-8859-1 SSE decoding bug on non-ASCII UTF-8 characters (fixed permanently in commit `344278f` before Pass 2, where exact UTF-8 quote matching is critical). |
| Context headroom | Low–Medium | `n_ctx=900,096` minus `~748,128` frozen corpus prompt leaves `~152k` tokens for per-call instructions, thinking, and JSON output | Truncated JSON or context overflow on dense entity classes with long reasoning traces | Track peak prompt + completion tokens per Pass 1 class; cap thinking/output or split oversized classes if headroom narrows | **HEALTHY** — peak single-call output was 4,762 tokens (~3% of 152k headroom). |
| 48 GiB GPU VRAM cap | Operational invariant | `qwen4` server occupies `~35–39 GiB` VRAM while resident, leaving insufficient headroom for concurrent 4b/8b evaluation models | OOM crashes or severe CPU offload slowdown if evaluation models start while `llama-server` is running | Always stop `llama-server` cleanly and verify VRAM is released before launching 4b/8b evaluation runs | **HEALTHY** — 37.5 GiB GTT with MTP at 900k context; still must stop `llama-server` before Stage 3 4b/8b evals. |
| Docker file ownership | Low | Container processes write artifacts into `stage2/run/` as `root:root` | Host user cannot easily edit, clean, or reorganize generated run files without elevated permissions | Run one-off containers with host UID/GID mapping or normalize ownership of `stage2/run/` after runs | **RESOLVED** — Pass 1 ran with host UID cleanly (`ubuntu:ubuntu`). |

## Post-Pass 1 Evaluation & Stage 3 Extrapolation

### Serving Setup

- **Server & decoding:** `llama-server` on `:11437` with MTP speculative decoding (`--spec-type draft-mtp --spec-draft-n-max 4 --spec-draft-backend-sampling --load-mode dio -b 512 -ub 512`).
- **KV cache freeze:** `enable_thinking=false` no-thinking freeze (`qwen4-35b-a3b-corpus-slot0-nothink.bin`), 5.93s restore, 747,893 cached tokens.
- **Client transport:** SSE streaming ON, unlimited read timeout, raw reply archival (`raw/`) enabled.

### Measured Pass 1 Telemetry (All 7 Classes, ~10.8 min Wall-Clock)

| Class | Entities | Accepted Output Tokens | Duration (s) | Decode Speed (tok/s) | Attempts / Notes |
| --- | ---: | ---: | ---: | ---: | --- |
| `person` | 43 | 4,762 | 203.7 | 23.55 | Attempt 1 (slightly over soft 40 cap; clean) |
| `organization` | 15 | 2,238 | 101.9 | 22.22 | Attempt 1 |
| `place` | 15 | 1,692 | 74.5 | 23.06 | Attempt 1 |
| `object` | 10 | 1,799 | 77.9 | 23.16 | Attempt 2 (attempt 1 hit `invalid JSON in llama-server SSE stream`; auto-retried cleanly) |
| `event` | 15 | 2,099 | 93.5 | 22.72 | Attempt 1 |
| `publication` | 8 | 1,173 | 54.4 | 22.01 | Attempt 1 |
| `unknown` | 5 | 885 | 40.5 | 22.45 | Attempt 1 |
| **Total / Mean** | **111** | **14,648** | **646.4 (~10.8 min)** | **~22.8** | **237 aliases; 0 thinking tokens; 3.6x faster than pre-MTP 6.4 tok/s** |

### Stage 2 Pilot & Stage 3 Extrapolation

- **Stage 2 pilot (8 entities):** Projected **~5–9 min** wall-clock at `~22.8 tok/s` with `enable_thinking=false`; primary gate to validate is verbatim quote grounding (`>=90%`) with the UTF-8 SSE decoding fix (`344278f`) active.
- **Full Stage 3 (111 canonical entities):** At `~800–1,500` output tokens per entity card and `~22.8 tok/s` mean decode, projected **~1–2 hrs** total wall-clock (well within acceptable runtime with ~152k context headroom and 37.5 GiB GTT footprint).
- **Operational guardrails before Stage 3 evaluation:** Keep `enable_thinking=false`, MTP speculative decoding, SSE streaming, and `raw/` archival enabled; stop `llama-server` cleanly before launching 4b/8b evaluation models.

## Post-Pass 1 Evaluation Questions

- [x] **Tokens & duration per class:** Recorded above — all 7 classes completed in ~10.8 min wall-clock with 14,648 accepted output tokens, 0 thinking tokens, and 22.01–23.55 tok/s (~22.8 tok/s mean) on top of 747,893 cached tokens.
- [x] **JSON retries & rejections:** 1/8 calls retried (`object` attempt 1 failed with `invalid JSON in llama-server SSE stream`, succeeded cleanly on attempt 2); 0 full rejections; raw reply archival (`raw/`) verified active.
- [x] **Repetition & over-thinking:** 0 repetition loops and 0 thinking-token overhead across all 7 classes under `enable_thinking=false` with streaming live peek.
- [x] **Entity count & Stage 3 projection:** 111 canonical entities (237 aliases) extracted; projects ~5–9 min for the 8-entity Stage 2 pilot and ~1–2 hrs for full Stage 3 (~800–1,500 tok/card).
- [x] **Pre-Stage 3 changes decision:** Keep SSE streaming + raw reply capture + `enable_thinking=false` no-thinking MTP KV freeze as the Stage 2/3 baseline; UTF-8 SSE decoding fix (`344278f`) already landed before Pass 2.
