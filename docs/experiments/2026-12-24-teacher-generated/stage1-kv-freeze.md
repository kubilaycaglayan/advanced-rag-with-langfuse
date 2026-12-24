# Stage 1 — `qwen4:35b-a3b` corpus KV freeze

The full repaired corpus was prefilled once on Ollama’s `llama-server` with thinking disabled and MTP speculative decoding enabled. Slot 0 was saved to disk. After an erase, the same slot restored in 5.93 s. A 128-token follow-up reused 747,893 of 747,924 prompt tokens, produced no reasoning tokens, and decoded at 17.78 tok/s.

| Item | Value |
|---|---|
| Server | `/usr/local/lib/ollama/llama-server` on `127.0.0.1:11437` |
| Model | `qwen4:35b-a3b` Q4_K_M, `--no-mmproj` |
| Context / KV | `900096`, `q8_0` |
| Decode flags | `--spec-type draft-mtp --spec-draft-n-max 4 --spec-draft-backend-sampling --load-mode dio -b 512 -ub 512` |
| Thinking | `chat_template_kwargs.enable_thinking = false` |
| Corpus prompt SHA-256 | `1e4408568f9f76c2011d62475b7bc04d99df61250424dfa7eba525376f6eeade` |
| Prefill | 747,910 tokens in 1,457.6 s (513.2 tok/s) |
| Slot file | `data/millennium/teacher-kv/qwen4-35b-a3b-corpus-slot0-nothink.bin` (12,461,004,100 bytes) |
| Save / restore | 24.27 s / 5.93 s |
| Cached follow-up | 8.054 s, 747,893 cached tokens, 128 completion tokens |
| Follow-up decode | **17.78 tok/s**, MTP 64/246 accepted, mean draft length 2.03 |
| Reasoning | empty `reasoning_content`; answer in `content` |

`GGML_BACKEND_PATH` was set to `/usr/local/lib/ollama/rocm_v7_2/libggml-hip.so` so the server could see ROCm0. The saved slot includes 3 context checkpoints (214.567 MiB) and MTP draft state (1,860.220 MiB). Full measurements are in `stage1-kv-freeze.json`. Speed findings are in `stage1-kv-speed-investigation.md`. The server was left running with the restored no-thinking slot.
