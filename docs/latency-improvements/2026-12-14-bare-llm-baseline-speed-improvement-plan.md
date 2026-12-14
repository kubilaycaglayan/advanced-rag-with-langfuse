# Bare LLM baseline speed improvement plan

Date: 2026-12-14

## Goal and working understanding

Reduce the RAG pipeline's average answer latency toward the **2.90-second bare LLM theoretical speed limit**, while preserving the quality and grounding of the selected RAG baseline.

The bare LLM experiment sends only a prompt and question to the model, without retrieval, tools, or the agent pipeline. It measures the model server's baseline response speed. It is not a candidate production answering approach, and its correctness is not our quality target.

The selected RAG experiment is our starting point for further speed improvements. Its stored answers average **18.07 seconds**, leaving **15.17 seconds** above the theoretical speed limit. The comparison UI was observed by the user at approximately 18.1–18.2 seconds.

We use 2.90 seconds as the theoretical speed limit for this effort. It is an empirical reference from this model and workload, not a guarantee that an answer with retrieved context and citations can reach the same latency.

## Fixed experiment references

[Langfuse comparison](http://localhost:28420/project/millenium/experiments/results?baseline=16eb9d150074b27d&c=950344a03eab176d)

| Property | Bare LLM reference | RAG improvement baseline |
| --- | --- | --- |
| Langfuse run ID | `16eb9d150074b27d` | `950344a03eab176d` |
| Execution ID | `76e763ef-b75c-4827-9fca-c087f33174d1` | `2843bf60-1b22-4f7c-8604-b3e996825329` |
| Model | `qwen4:35b-a3b` | `qwen4:35b-a3b` |
| Dataset | `QA.csv`, 36 questions | Same 36 questions |
| Dataset version | `2026-12-09T20:35:17.048000+00:00` | Same version |
| Pipeline | No RAG or tools | `v2.27`, variant `v2.27-compact-on` |
| Average answer latency | 2.8985s | 18.0656s |
| Mean `answer_correctness_v2` | 0.4111 | 0.9567 |
| Average model calls | 1 | 3.5 |
| Average generated tokens across calls | 99.67 | 471.31 |

The RAG execution used `cache_mode="refresh"` and no settings overrides. Baseline identity must remain tied to this exact run, even if the default pipeline changes.

## Evidence inspected

The initial review was read-only. It inspected matching local experiment records and code; no new experiments were run.

- Bare LLM results: `data/millennium/direct-baseline/76e763ef-b75c-4827-9fca-c087f33174d1/QA.csv.json`.
- Bare LLM manifest: `data/millennium/direct-baseline/76e763ef-b75c-4827-9fca-c087f33174d1/manifest.json`.
- RAG results: the matching execution in `data/millennium/experiments.sqlite3`, opened read-only.
- Direct-call implementation: `app/experiments/direct_baseline.py`.
- Pipeline execution and finalization: `app/agent/execution.py`, `app/agent/submission.py`.
- Latency helpers and provider calls: `app/agent/latency.py`, `app/models/agent.py`.
- Pipeline settings: `pipelines.md`.
- Previous improvements: `docs/latency-improvements/preliminary-report.md` and `docs/latency-improvements/experiment-log.md`.

## Initial latency breakdown

Aggregated from the RAG run's per-call Ollama telemetry and stored answer latencies:

| Component | Average seconds per question |
| --- | ---: |
| Prompt processing (`prompt_eval_ms`) | 6.65 |
| Token generation (`eval_ms`) | 9.92 |
| Other time within model-server calls | 0.16 |
| Time outside recorded model-server calls | 1.34 |
| **Total answer latency** | **18.07** |

Model-server calls account for approximately **92.6%** of answer latency. The remaining 1.34 seconds is a residual that includes retrieval and application overhead; it should not be described as retrieval time alone. Evaluation/judge latency is separate from the answer-latency metric used here.

Most of the opportunity is therefore in reducing the LLM work induced by the pipeline: repeated calls, prompt processing, and generated tokens. Removing RAG would discard the capability we are trying to accelerate.

### Calls and synthesis

- 126 model calls across 36 questions: 114 `tool selection and answer` calls and 12 `answer synthesis` calls.
- Synthesis consumed 75.88 seconds in total, equivalent to **2.11 seconds per question** across the dataset. This is observed cost, not a promise that all of it can safely be removed.
- No `forced answer` or `submission verification` calls appeared in this run's recorded call details.
- Finalization can still synthesize when an answer lacks inline citations, appears to abstain, or fails sequence-coverage checks. Earlier synthesis-skipping optimizations do not eliminate all such calls.

Average end-to-end answer latency grouped by total model calls, including synthesis calls, in the RAG baseline:

| Model calls per question | Questions | Average answer latency |
| ---: | ---: | ---: |
| 2 | 8 | 9.12s |
| 3 | 13 | 16.09s |
| 4 | 5 | 19.35s |
| 5 | 9 | 26.37s |
| 6 | 1 | 34.14s |

These groups contain different questions; their latency differences do not isolate the cost of one additional call.

### Slow questions to inspect

| Question | Latency | Model calls |
| --- | ---: | ---: |
| Who tried to shoot Mikael? | 34.25s | 5 |
| According to Cecilia, what event changed Harriet greatly? | 34.14s | 6 |
| Does Mikael have savior complex? | 33.29s | 5 |
| For what crime is Blomkvist tried and convicted? | 27.58s | 5 |
| How does Lisbeth Salander acquire her massive personal fortune? | 27.55s | 5 |

These are diagnostic examples, not permission to add question-specific rules or answer hints.

## Investigation plan

### 1. Complete the baseline audit

Verify the exact prompts, model settings, answer lengths, cache conditions, and timing boundaries for both runs. Reconcile the small UI versus stored-answer latency difference before making precise UI-based comparisons. Preserve the bare reference and RAG baseline as separate concepts.

### 2. Attribute the extra model work

Inspect per-question traces and group time by initial prompt processing, later prompt growth, tool-selection generation, final-answer generation, and synthesis. Compare fast and slow questions. Determine which extra turns acquire necessary evidence and which repeat work or repair formatting.

For each synthesis call, identify its trigger and whether it changes facts, grounding, citations, or only presentation. Do not assume every repair call is redundant.

### 3. Form generalizable candidate improvements

Prioritize candidates by measured cost and quality risk:

1. Prevent avoidable finalization/synthesis calls by producing a valid, grounded answer on the first attempt.
2. Reduce unnecessary investigation turns while retaining enough evidence to answer reliably.
3. Reduce prompt and tool-result volume without hiding supporting evidence or disrupting useful KV-cache reuse.
4. Reduce unnecessary generated tokens in tool arguments and answers while preserving completeness.
5. Inspect retrieval and prefill overhead after accounting for the dominant model costs.

These are investigation directions, not selected implementations. All prompt changes must use corpus-agnostic wording. No answers, corpus-specific names, or question-specific hints may be inserted into pipeline prompts.

### 4. Validate candidates when experimentation is authorized

Compare candidates against `950344a03eab176d`, using the same questions and controlled model/server conditions. Separate model work from evaluator work and avoid concurrent workloads that distort latency measurements.

Start with targeted questions and regression checks, then evaluate the full 36-question set and broader datasets as appropriate. Report mean, median, tail latency, model-call counts, prompt-processing time, generation time, correctness, and citation/grounding changes.

The existing preliminary report allows at most 0.1 correctness regression per individual question and 0.05 on its five-question expanded set. Retain those as existing guardrails; the objective remains preserving the selected RAG baseline's strong quality, rather than spending that regression allowance for speed. Inspect individual failures even when aggregate correctness improves.

### 5. Measure progress toward the theoretical limit

For candidate mean latency `L`:

- Remaining gap: `L - 2.8985` seconds.
- Gap removed: `(18.0656 - L) / (18.0656 - 2.8985)`.

Report these alongside absolute latency and quality. Do not infer that all 15.17 seconds are removable overhead: some of that work supplies the evidence and grounded answers absent from the bare LLM reference.

## Current authorization and status

The current phase is understanding and planning. The user authorized writing this document after the read-only review. No pipeline changes, new experiments, deployments, or configuration changes have been made as part of this effort. Implementation and experimental execution are future work, outside the current read-only investigation scope.
