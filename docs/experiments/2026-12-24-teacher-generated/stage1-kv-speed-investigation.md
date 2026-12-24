# Stage 1 — KV decode speed investigation

The earlier full-context Ollama baseline decoded at about 21–23 tok/s. The Stage 1 `llama-server` freeze decoded at 6.37 tok/s on the restored 747,909-token slot. The gap comes from missing MTP speculative decoding plus the long filled context. Layer offload, ROCm backend, quantized KV, thread count, and the Flash Attention warning are shared with the fast Ollama runner.

## Live 748k confirmation

The think-high slot was restored and given one cached 128-token request.

| Metric | Value |
|---|---|
| Cached prompt tokens | 747,893 / 747,923 |
| Prompt eval | 441 ms |
| Decode | **6.37 tok/s** (128 tokens, 19.93 s) |
| GPU busy | 95% mean while active, 99% peak |
| Process CPU | ~199% mean, 220% peak |
| GTT | 37,521,825,792 bytes (~34.9 GiB) |
| Thinking | all 128 tokens in `reasoning_content` |

The GPU was busy, so the slowdown was not idle offload or a stalled device. GTT stayed inside the 48 GiB cap.

## What the two runners actually launched

Ollama 0.40.25 served the 900,096-token baseline with:

```text
--spec-type draft-mtp --spec-draft-n-max 4 --spec-draft-backend-sampling
--load-mode dio --cache-type-k q8_0 --cache-type-v q8_0 --flash-attn on
-b 512 -ub 512 --mmproj … -c 900096 -np 1
```

The Stage 1 freeze used the same `/usr/local/lib/ollama/llama-server` binary and `libggml-hip.so`, but omitted MTP, used default mmap/batch, and passed `--no-mmproj`. Both runs logged `n_threads = 16`, ROCm0, q8_0 KV, and:

```text
Flash Attention over K/V rows not supported, set to disabled
```

Ollama still reported `flash_attn = enabled`. The warning is not the 6.4 vs 21 tok/s cause. The freeze log also ignored `blk.40.nextn.*` tensors because MTP was off. Host Ollama keeps `OLLAMA_VULKAN=0`. The older b7146 `llama-server` cannot load this architecture.

## Micro-benchmarks

Synthetic 32k prompts made MTP look slower because draft acceptance was poor. Natural prefixes showed the real curve. All natural runs used q8_0, `-fa on`, `--jinja`, `--no-mmproj`, thinking off, 128 generated tokens, and slot save/restore.

| Filled context | No MTP | MTP + dio + `-b 512 -ub 512` | MTP speedup |
|---|---:|---:|---:|
| 49,152 | 37.72 tok/s | 38.57 tok/s | 1.02× |
| 98,304 | 28.59 tok/s | 41.34 tok/s | 1.45× |
| 196,608 | 19.72 tok/s | 34.61 tok/s | 1.76× |
| 747,910 live freeze slot | 6.37 tok/s (think-high, no MTP) | **17.78 tok/s** (no-thinking re-freeze) | 2.79× |

MTP slot save/restore succeeded at 49k, 98k, and 197k, with cached follow-up hits after restore. A 900,096-context MTP load used 40,217,800,704 bytes GTT (37.46 GiB), inside the 48 GiB cap.

Ollama’s own 900k cached follow-ups decoded at about 19.2–21.4 tok/s with MTP mean acceptance length about 2.3. That matches the long-context MTP regime, not the 32k synthetic result.

## Ruled out

| Candidate | Finding |
|---|---|
| CPU layer spill | `-ngl 999`, ROCm0, GPU busy 95–99% during the 6.37 tok/s run |
| Vulkan vs ROCm | Host and both runners used ROCm; `OLLAMA_VULKAN=0` |
| q8_0 vs f16 KV | Both the 21 tok/s baseline and the 6.37 tok/s freeze used q8_0 |
| Context allocation 900096 | Same `n_ctx` on both runners |
| Threads | Both used 16 generation threads |
| Flash Attention warning | Present on the fast Ollama 900k runner too |
| mmap / dio and batch alone | 32k synthetic decode stayed near 36–41 tok/s; not the 3.5× gap |
| `--no-mmproj` | Text-only path; 900k MTP load still fit at 37.46 GiB |

## Chosen re-freeze flags

Keep the freeze server on ROCm, q8_0, context 900096, slot save/restore, and `--jinja`, and add the Ollama 900k decode flags that recovered long-context speed:

```text
--spec-type draft-mtp --spec-draft-n-max 4 --spec-draft-backend-sampling
--load-mode dio -b 512 -ub 512 --no-mmproj --jinja
```

Also send `"chat_template_kwargs": {"enable_thinking": false}` so the cached prefix uses reasoning effort off.

## Full 748k re-freeze measurement

After the no-thinking MTP re-freeze, slot 0 restored in 5.93 s. The 128-token cached follow-up reused 747,893 of 747,924 prompt tokens, returned empty `reasoning_content`, and decoded at **17.78 tok/s**. MTP accepted 64 of 246 draft tokens (mean length 2.03). GTT stayed at 40,707,031,040 bytes (~37.9 GiB), inside the 48 GiB cap. That recovers most of the 6.37 tok/s gap. The remaining difference versus the Ollama 21–23 tok/s baseline tracks lower draft acceptance on this follow-up than Ollama’s ~2.3 mean acceptance length.
