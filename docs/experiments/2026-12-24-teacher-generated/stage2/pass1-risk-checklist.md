# Stage 2 — Pass 1 Operational Limits & Risk Checklist

Evaluate this checklist immediately after Stage 2 Pass 1 (`2.2`) finishes and before committing to full Stage 3 extraction. Update the **Post-Pass 1 Finding** column and evaluation checkboxes with observed Pass 1 telemetry to decide whether any runtime, prompt, or KV-freeze adjustments are required before scaling up.

## Full Limits & Risks

| Limit / Risk | Likelihood | Current Value / Cause | Impact | Mitigation | Post-Pass 1 Finding |
| --- | --- | --- | --- | --- | --- |
| Slowness / over-thinking | Very High | Frozen KV prefix runs with `think=high` at `~6.2 tok/s`; scaled across hundreds of entities in Stage 3 | Multi-hour wall-clock runtime and high latency per entity call | Measure Pass 1 reasoning vs. output token ratio; if excessive, evaluate re-freezing the corpus KV cache with `think=low` or `think=off` before Stage 3 | Pending Pass 1 |
| All-or-nothing JSON validation | High | `MAX_ATTEMPTS=3` with strict `validate_pass1_payload`; raw model reply is discarded before rejection | Wasted compute on minor formatting drift and no diagnostic artifact to inspect failed attempts | Log/persist raw replies alongside validation errors on every attempt before retrying; relax or repair non-structural JSON issues if observed | Pending Pass 1 |
| Greedy thinking/output loop | High | Deterministic decoding (`temperature=0`, `repeat_penalty=1.0`) combined with `think=high`, hidden until completion while `stream=false` | Silent hangs or runaway generation consuming budget without early visibility | Enable streaming (`stream=true`) with progress/repetition monitoring and raw reply capture; apply a small `repeat_penalty` or bounded token cap if looping occurs | Pending Pass 1 |
| Quote grounding gate | Medium–High | Pass 2→3 grounder enforces `8–25` words exact/typographic verbatim match with a `>=90%` pilot pass gate | Pilot fails gate or Stage 3 drops valid claims due to paraphrase, truncation, or quote-length violations | Inspect Pass 2 pilot mismatches early; tighten quote-length/verbatim prompt instructions or review typographic normalization rules before full Stage 3 | Pending Pass 1 |
| Context headroom | Low–Medium | `n_ctx=900,096` minus `~748,128` frozen corpus prompt leaves `~152k` tokens for per-call instructions, thinking, and JSON output | Truncated JSON or context overflow on dense entity classes with long reasoning traces | Track peak prompt + completion tokens per Pass 1 class; cap thinking/output or split oversized classes if headroom narrows | Pending Pass 1 |
| 48 GiB GPU VRAM cap | Operational invariant | `qwen4` server occupies `~35–39 GiB` VRAM while resident, leaving insufficient headroom for concurrent 4b/8b evaluation models | OOM crashes or severe CPU offload slowdown if evaluation models start while `llama-server` is running | Always stop `llama-server` cleanly and verify VRAM is released before launching 4b/8b evaluation runs | Pending Pass 1 |
| Docker file ownership | Low | Container processes write artifacts into `stage2/run/` as `root:root` | Host user cannot easily edit, clean, or reorganize generated run files without elevated permissions | Run one-off containers with host UID/GID mapping or normalize ownership of `stage2/run/` after runs | Pending Pass 1 |

## Post-Pass 1 Evaluation Questions

- [ ] **Tokens & duration per class:** What were prompt tokens, reasoning/completion tokens, tok/s, and wall-clock duration for each Pass 1 class?
- [ ] **JSON retries & rejections:** Did any class trigger `validate_pass1_payload` failures, retries (`MAX_ATTEMPTS=3`), or full rejections?
- [ ] **Repetition & over-thinking:** Were there any signs of degenerate repetition loops or disproportionate thinking-token overhead per output token?
- [ ] **Entity count & Stage 3 projection:** What is the total extracted entity count across classes, and what wall-clock time does that project for full Stage 3 at observed throughput?
- [ ] **Pre-Stage 3 changes decision:** Should we enable streaming + raw reply capture on all attempts, and should we re-freeze the KV cache with `think=low` or `think=off` before committing to full Stage 3?
